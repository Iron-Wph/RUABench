"""Read-only loopback previews. Browser actions always use the original HTTP routes."""

import base64

from ..preview import GOP, VIEWS, packet


class Frames:
    """Only retain the latest still pair or one decodable video group."""

    def __init__(self):
        self.parts = ()
        self.group = []

    def replace(self, revision, codec, parts, keyframe):
        self.parts = parts
        if codec != "h264" or keyframe:
            self.group.clear()
        if codec == "h264":
            if not parts or (not keyframe and not self.group) or len(self.group) >= GOP:
                raise RuntimeError("H.264 stream did not provide a timely keyframe.")
            self.group.append((revision, parts[0]))

    def json_images(self, images, codec):
        # Old /state consumers still get JPEG data in the JPEG modes.
        if self.group or not self.parts:
            return images
        field = "png" if codec == "png" else "jpg"
        return {
            key: {**images[key], field: base64.b64encode(data).decode("ascii")}
            for key, data in zip(VIEWS, self.parts)
            if key in images
        }

    def encode(self, state, seen):
        if "images" not in state:
            return packet(state)
        if not self.group:
            return packet(state, self.parts)
        # Late joins and missed frames must decode from the preceding IDR.
        start = next((i + 1 for i, (rev, _) in enumerate(self.group) if rev == seen), 0)
        return packet(dict(state, restart=start == 0), [b for _, b in self.group[start:]])


def socket_preview(handler):
    """The client acknowledges its displayed revision before requesting another pair."""
    if handler.headers.get("Origin") != "http://" + handler.server.authority:
        return handler.reply({"error": "Use the local console."}, 403)
    if handler.headers.get("Upgrade", "").lower() != "websocket":
        return handler.reply({"error": "WebSocket upgrade required."}, 426)
    try:
        from wsproto import ConnectionType, WSConnection
        from wsproto.events import (
            AcceptConnection,
            BytesMessage,
            CloseConnection,
            Ping,
            Request,
            TextMessage,
        )
        from wsproto.utilities import ProtocolError
    except ImportError:
        return handler.reply({"error": "Use the HTTP preview."}, 426)
    handler.close_connection = True
    ws = WSConnection(ConnectionType.SERVER)
    try:
        ws.initiate_upgrade_connection(list(handler.headers.items()), handler.path)
        while True:
            for event in ws.events():
                if isinstance(event, Request):
                    reply = AcceptConnection()
                elif isinstance(event, Ping):
                    reply = event.response()
                elif isinstance(event, CloseConnection):
                    handler.wfile.write(ws.send(event.response()))
                    return
                elif (
                    isinstance(event, TextMessage)
                    and event.message_finished
                    and len(event.data) <= 80
                ):
                    reply = BytesMessage(data=handler.server.console.preview_packet(event.data))
                else:
                    handler.wfile.write(ws.send(CloseConnection(code=1008)))
                    return
                handler.wfile.write(ws.send(reply))
            data = handler.rfile.read1(4096)
            if not data:
                return
            ws.receive_data(data)
    except (OSError, ProtocolError, ValueError):
        return
