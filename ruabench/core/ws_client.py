"""Stdlib-only RFC 6455 WebSocket framing and client handshake helpers."""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct

from ruabench.core.policy_endpoint import PolicyEndpoint

_WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_WS_MAX_HANDSHAKE_BYTES = 16 * 1024
_WS_IDLE_POLL_S = 0.05
_WS_IO_TIMEOUT_S = 30.0
_WS_OP_CONT = 0x0
_XOR_CHUNK_BYTES = 16 * 1024

WS_OP_TEXT = 0x1
WS_OP_BINARY = 0x2
WS_OP_CLOSE = 0x8
WS_OP_PING = 0x9
WS_OP_PONG = 0xA


class WsProtocolError(ValueError):
    """Raised when a WebSocket peer violates RFC 6455 framing, handshake, or size limits."""


class WsHandshakeError(RuntimeError):
    """Raised when a WebSocket server responds with a non-101 HTTP status during upgrade."""

    def __init__(self, status_code: int, reason: str, headers: dict[str, str], body: bytes = b""):
        self.status_code, self.reason, self.headers, self.body = status_code, reason, headers, body
        super().__init__(f"HTTP {status_code}: {reason or 'upgrade rejected'}")


def _resolve_limit(max_bytes) -> int:
    return max_bytes() if callable(max_bytes) else max_bytes


def _xor_mask_inplace(buf: bytearray, start: int, length: int, mask: bytes) -> None:
    if length <= 0:
        return
    mv = memoryview(buf)[start : start + length]
    pos = 0
    if length >= _XOR_CHUNK_BYTES:
        mask_int = int.from_bytes(mask * (_XOR_CHUNK_BYTES // 4), "little")
        while pos + _XOR_CHUNK_BYTES <= length:
            sub = mv[pos : pos + _XOR_CHUNK_BYTES]
            sub[:] = (int.from_bytes(sub, "little") ^ mask_int).to_bytes(_XOR_CHUNK_BYTES, "little")
            pos += _XOR_CHUNK_BYTES
    rem = length - pos
    if rem:
        sub = mv[pos:]
        rem_mask = (mask * ((rem + 3) // 4))[:rem]
        sub[:] = (int.from_bytes(sub, "little") ^ int.from_bytes(rem_mask, "little")).to_bytes(
            rem, "little"
        )


def ws_accept_key(sec_key: str) -> str:
    digest = hashlib.sha1(sec_key.encode("ascii") + _WS_GUID).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_send_frame(sock, opcode: int, parts, total_len: int, *, mask: bool) -> None:
    mask_bit = 0x80 if mask else 0x00
    if total_len < 126:
        header = struct.pack("!BB", 0x80 | opcode, mask_bit | total_len)
    elif total_len <= 0xFFFF:
        header = struct.pack("!BBH", 0x80 | opcode, mask_bit | 126, total_len)
    else:
        header = struct.pack("!BBQ", 0x80 | opcode, mask_bit | 127, total_len)
    mask_key = os.urandom(4) if mask else b""
    prefix_len = len(header) + len(mask_key)
    frame = bytearray(prefix_len + total_len)
    frame[: len(header)] = header
    if mask:
        frame[len(header) : prefix_len] = mask_key
    pos = prefix_len
    for part in parts:
        part_len = len(part)
        if part_len:
            frame[pos : pos + part_len] = part
            pos += part_len
    if mask:
        _xor_mask_inplace(frame, prefix_len, total_len, mask_key)
    sock.sendall(frame)


def ws_send_close(sock, code: int = 1000, *, mask: bool = False) -> None:
    try:
        ws_send_frame(sock, WS_OP_CLOSE, (struct.pack("!H", code),), 2, mask=mask)
    except OSError:
        pass


class BufferedSocket:
    """Minimal buffered reader around a blocking TCP/TLS socket."""

    def __init__(self, sock) -> None:
        self.sock = sock
        self._buf = bytearray()
        self._pos = 0

    def has_buffered(self) -> bool:
        return self._pos < len(self._buf)

    def push_bytes(self, data: bytes) -> None:
        if data:
            self._buf.extend(data)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self) -> BufferedSocket:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    def read_until(self, delimiter: bytes, max_bytes: int) -> bytes:
        while True:
            idx = self._buf.find(delimiter, self._pos)
            if idx != -1:
                end = idx + len(delimiter)
                if end - self._pos > max_bytes:
                    raise WsProtocolError("WS handshake header exceeds size limit")
                out = bytes(self._buf[self._pos : end])
                self._pos = end
                if self._pos == len(self._buf):
                    self._buf.clear()
                    self._pos = 0
                return out
            if len(self._buf) - self._pos >= max_bytes:
                raise WsProtocolError("WS handshake header exceeds size limit")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise EOFError("Incomplete WS handshake")
            self._buf.extend(chunk)

    def read_exact_bytearray(self, n: int) -> bytearray:
        out = bytearray(n)
        if n == 0:
            return out
        filled = 0
        avail = len(self._buf) - self._pos
        if avail > 0:
            take = min(avail, n)
            out[:take] = self._buf[self._pos : self._pos + take]
            self._pos += take
            filled = take
            if self._pos == len(self._buf):
                self._buf.clear()
                self._pos = 0
        mv = memoryview(out)
        while filled < n:
            got = self.sock.recv_into(mv[filled:])
            if got == 0:
                raise EOFError("Incomplete WS frame")
            filled += got
        return out

    def read_idle_header(self, poll_s: float, shutdown_event, register_idle) -> bytearray | None:
        if len(self._buf) - self._pos >= 2:
            return self.read_exact_bytearray(2)
        first = bytearray(1)
        mv = memoryview(first)
        if len(self._buf) - self._pos == 1:
            first[0] = self._buf[self._pos]
            self._buf.clear()
            self._pos = 0
            got_first = True
        else:
            got_first = False
        while not got_first:
            if shutdown_event.is_set():
                return None
            self.sock.settimeout(poll_s)
            register_idle(self.sock, True)
            try:
                got = self.sock.recv_into(mv)
            except TimeoutError:
                continue
            except OSError:
                if shutdown_event.is_set():
                    return None
                raise
            finally:
                register_idle(self.sock, False)
            if got == 0:
                return None
            got_first = True
        self.sock.settimeout(_WS_IO_TIMEOUT_S)
        second = self.read_exact_bytearray(1)
        return bytearray((first[0], second[0]))


def ws_recv_message(
    bsock: BufferedSocket,
    max_body_bytes,
    *,
    expect_masked: bool,
    reply_mask: bool,
    shutdown_event=None,
    register_idle=None,
):
    message_opcode = None
    assembled = None
    while True:
        if shutdown_event is not None and assembled is None and register_idle is not None:
            head = bsock.read_idle_header(_WS_IDLE_POLL_S, shutdown_event, register_idle)
            if head is None:
                return None
        else:
            head = bsock.read_exact_bytearray(2)

        b0, b1 = head[0], head[1]
        if b0 & 0x70:
            raise WsProtocolError("unsupported WebSocket RSV bits")
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        if masked != expect_masked:
            raise WsProtocolError("unexpected WebSocket frame masking")
        if length == 126:
            length = struct.unpack("!H", bsock.read_exact_bytearray(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", bsock.read_exact_bytearray(8))[0]

        if opcode >= 0x8:
            if not fin or length > 125:
                raise WsProtocolError("invalid WebSocket control frame")
        else:
            limit = _resolve_limit(max_body_bytes)
            current = 0 if assembled is None else len(assembled)
            if length > limit or current + length > limit:
                raise WsProtocolError("WS body exceeds the transport size limit")

        mask_key = bytes(bsock.read_exact_bytearray(4)) if masked else b""
        payload = bsock.read_exact_bytearray(length)
        if masked:
            _xor_mask_inplace(payload, 0, length, mask_key)

        if opcode == WS_OP_CLOSE:
            ws_send_close(bsock.sock, 1000, mask=reply_mask)
            return None
        if opcode == WS_OP_PING:
            ws_send_frame(bsock.sock, WS_OP_PONG, (payload,), len(payload), mask=reply_mask)
            continue
        if opcode == WS_OP_PONG:
            continue
        if opcode in (WS_OP_BINARY, WS_OP_TEXT):
            if message_opcode is not None:
                raise WsProtocolError("unexpected new WebSocket data frame during fragmentation")
            if fin:
                return opcode, payload
            message_opcode = opcode
            assembled = payload
        elif opcode == _WS_OP_CONT:
            if message_opcode is None or assembled is None:
                raise WsProtocolError("unexpected WebSocket continuation frame")
            assembled.extend(payload)
            if fin:
                return message_opcode, assembled
        else:
            raise WsProtocolError(f"unsupported WebSocket opcode: {opcode}")


def ws_connect(
    endpoint: PolicyEndpoint,
    *,
    timeout_s: float,
    max_error_body_bytes=0,
) -> BufferedSocket:
    raw_sock = socket.create_connection((endpoint.hostname, endpoint.port), timeout=timeout_s)
    sock: socket.socket = raw_sock
    try:
        raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if endpoint.scheme == "wss":
            sock = ssl.create_default_context().wrap_socket(
                raw_sock, server_hostname=endpoint.hostname
            )
        sock.settimeout(timeout_s)
        sec_key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock.sendall(
            (
                f"GET {endpoint.ws_path} HTTP/1.1\r\n"
                f"Host: {endpoint.host_header}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {sec_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            ).encode("ascii")
        )
        bsock = BufferedSocket(sock)
        lines = (
            bsock.read_until(b"\r\n\r\n", _WS_MAX_HANDSHAKE_BYTES)
            .decode("iso-8859-1")
            .split("\r\n")
        )
        status_parts = lines[0].split(" ", 2)
        if len(status_parts) < 2 or not status_parts[0].startswith("HTTP/1."):
            raise WsProtocolError("invalid WebSocket handshake response")
        try:
            status_code = int(status_parts[1])
        except ValueError as exc:
            raise WsProtocolError("invalid WebSocket handshake status code") from exc
        reason = status_parts[2] if len(status_parts) > 2 else ""
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if not line:
                continue
            if ":" not in line:
                raise WsProtocolError("malformed WebSocket handshake header")
            key, value = line.split(":", 1)
            key_lower, val = key.strip().lower(), value.strip()
            headers[key_lower] = f"{headers[key_lower]}, {val}" if key_lower in headers else val
        if status_code != 101:
            err_body = b""
            limit = _resolve_limit(max_error_body_bytes)
            raw_len = headers.get("content-length", "")
            if limit > 0 and raw_len.isdigit() and 0 < int(raw_len) <= limit:
                try:
                    err_body = bytes(bsock.read_exact_bytearray(int(raw_len)))
                except (OSError, EOFError, ValueError):
                    pass
            raise WsHandshakeError(status_code, reason, headers, err_body)
        conn_tokens = {tok.strip().lower() for tok in headers.get("connection", "").split(",")}
        if (
            headers.get("upgrade", "").lower() != "websocket"
            or "upgrade" not in conn_tokens
            or headers.get("sec-websocket-accept") != ws_accept_key(sec_key)
        ):
            raise WsProtocolError("invalid WebSocket upgrade response headers")
        return bsock
    except BaseException:
        for candidate in (sock, raw_sock) if sock is not raw_sock else (sock,):
            try:
                candidate.close()
            except OSError:
                pass
        raise
