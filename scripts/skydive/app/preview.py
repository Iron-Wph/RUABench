"""Encode one paired observation. Only the simulator imports Pillow, NumPy and PyAV."""

import io
import json
from fractions import Fraction

VIEWS = ("external", "wrist")
VIDEO_HZ = 20
GOP = 20


def resolve(codec, mode, preview):
    if preview == "compact":
        if codec not in ("auto", "jpeg"):
            raise ValueError("Compact previews require JPEG.")
        return "jpeg"
    if codec == "auto":
        return "png" if mode == "offline" else "h264"
    if codec not in ("jpeg", "png", "h264"):
        raise ValueError("Unknown preview codec.")
    return codec


def encoding(codec, mode, preview, encoder="nvenc"):
    """Use the same settings for preflight, live encoding and run metadata."""
    codec = resolve(codec, mode, preview)
    if encoder not in ("nvenc", "x264"):
        raise ValueError("Choose nvenc or x264 for H.264.")
    if codec != "h264":
        if codec == "png":
            options = {"compress_level": 6}
        elif preview == "compact":
            options = {"quality": 44, "subsampling": 2, "optimize": True}
        else:
            options = {"quality": 92, "subsampling": 0}
        return dict(codec=codec, encoder="pillow", encoder_settings=options)

    options = {"profile": "baseline", "level": "3.1", "qp": "18", "forced-idr": "1"}
    if encoder == "nvenc":
        options.update(
            {
                "tune": "ull",
                "preset": "p3",
                "rc": "constqp",
                "rc-lookahead": "0",
                "zerolatency": "1",
                "delay": "0",
                "gpu": "0",
            }
        )
    else:
        options.update(
            {
                "preset": "veryfast",
                "tune": "zerolatency",
                "x264-params": "scenecut=0:repeat-headers=1:annexb=1:bframes=0:ref=1:threads=3",
            }
        )
    return dict(
        codec="h264",
        encoder="h264_nvenc" if encoder == "nvenc" else "libx264",
        encoder_settings=dict(
            width=1280,
            height=480,
            pix_fmt="yuv420p",
            fps=VIDEO_HZ,
            gop_size=1 if mode == "offline" else GOP,
            max_b_frames=0,
            options=options,
        ),
    )


def video_encoder(info):
    name = info["encoder"]
    cfg = info["encoder_settings"]
    try:
        import av

        ctx = av.CodecContext.create(name, "w")
        ctx.width, ctx.height = cfg["width"], cfg["height"]
        ctx.pix_fmt = cfg["pix_fmt"]
        ctx.time_base = Fraction(1, cfg["fps"])
        ctx.framerate = Fraction(cfg["fps"], 1)
        ctx.gop_size = cfg["gop_size"]
        ctx.max_b_frames = cfg["max_b_frames"]
        ctx.options = dict(cfg["options"])
        ctx.open()
        return ctx
    except (ImportError, OSError, ValueError) as exc:
        hint = (
            "Check NVENC support or select --encoder x264."
            if name == "h264_nvenc"
            else "Install PyAV with libx264 in the simulation environment."
        )
        raise RuntimeError(f"PyAV could not open {name}. {hint}") from exc


def still(rgb, codec, compact, settings):
    from PIL import Image

    im = Image.fromarray(rgb)
    buf = io.BytesIO()
    if compact:
        im = im.resize((320, 240))
    im.save(buf, codec.upper(), **settings)
    return buf.getvalue()


class Preview:
    def __init__(self, codec, preview, *, mode="realtime", encoder="nvenc"):
        self.info = encoding(codec, mode, preview, encoder)
        self.codec = self.info["codec"]
        self.settings = self.info["encoder_settings"]
        self.compact = preview == "compact"
        self.encoder = video_encoder(self.info) if self.codec == "h264" else None
        self.index = 0

    def pair(self, frames, restart=False):
        import numpy as np

        rgb = [np.asarray(a, dtype=np.uint8)[:, :, :3] for a in frames]
        if len(rgb) != 2 or any(a.shape != (480, 640, 3) for a in rgb):
            raise ValueError("Point picking requires two 640 × 480 camera frames.")
        if self.encoder is None:
            return [still(a, self.codec, self.compact, self.settings) for a in rgb], True

        import av

        frame = av.VideoFrame.from_ndarray(np.concatenate(rgb, axis=1), format="rgb24")
        frame = frame.reformat(format=self.settings["pix_fmt"])
        frame.pts = self.index
        key = restart or self.index % self.settings["gop_size"] == 0
        if key:
            frame.pict_type = av.video.frame.PictureType.I
        packets = self.encoder.encode(frame)
        if len(packets) != 1 or packets[0].pts != self.index:
            raise RuntimeError("H.264 did not return the current image pair. Check encoder delay.")
        if key and not packets[0].is_keyframe:
            raise RuntimeError("H.264 did not produce the requested keyframe.")
        self.index += 1
        return [bytes(packets[0])], packets[0].is_keyframe


def packet(metadata, parts=()):
    """Keep the JSON line protocol. Only image bytes follow the corresponding header."""
    if parts:
        metadata = dict(metadata, sizes=[len(b) for b in parts])
    header = json.dumps(
        metadata,
        ensure_ascii=False,
        allow_nan=False,
        default=lambda x: x.tolist(),
        separators=(",", ":"),
    ).encode()
    return b"".join((header, b"\n", *parts))


def events(stream, log):
    while True:
        line = stream.readline()
        if not line:
            return
        if not line.startswith(b"{"):
            log.write(line)
            continue
        event = json.loads(line)
        sizes = event.pop("sizes", None)
        if event.get("type") == "view" and (
            sizes is None or event.get("codec") not in ("png", "jpeg", "h264")
        ):
            raise ValueError("Incomplete preview header.")
        if sizes is not None:
            if (
                event["type"] != "view"
                or not isinstance(sizes, list)
                or len(sizes) != (1 if event.get("codec") == "h264" else 2)
                or any(type(n) is not int or not 0 < n <= 4 * 1024 * 1024 for n in sizes)
            ):
                raise ValueError("Invalid preview payload lengths.")
            parts = []
            for n in sizes:
                data = stream.read(n)
                if len(data) != n:
                    raise EOFError("Interrupted preview transfer.")
                parts.append(data)
            event["parts"] = parts
        yield event
