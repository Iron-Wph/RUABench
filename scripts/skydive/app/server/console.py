#!/usr/bin/env python3
"""Loopback console for RUABench simulation on this Linux host or over SSH."""

import argparse
import datetime
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .. import preview
from ..commands import MODES, READS, allowed, task_id
from . import stream, transport, web

_UNSET = object()


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def check_settings(task, seed, mode):
    if task is not None:
        task_id(task)
    if mode not in MODES or type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError("Check the task, mode and seed.")


def unique_keys(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("Duplicate JSON field " + k)
        out[k] = v
    return out


def parse(raw):
    def invalid(x):
        raise ValueError("Non-finite value " + x)

    return json.loads(raw, object_pairs_hook=unique_keys, parse_constant=invalid)


class Console:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.websocket = importlib.util.find_spec("wsproto") is not None
        self.frames = stream.Frames()
        self.root = cfg.logs.expanduser()
        self.root.mkdir(parents=True, exist_ok=True)
        self.catalog_lock = threading.Lock()
        self.catalog = {}
        self.owner = None
        self.child = None
        self.state = {
            "run": "idle",
            "phase": "idle",
            "message": "Select a task and start the simulation",
            "mode": cfg.mode,
            "tactile": cfg.tactile,
            "seed": cfg.seed,
            "task": cfg.task,
        }
        self.pending = None
        self.receipts = {}
        self.images = {}
        self.counter = 0
        self.last = self.last_view = 0
        self.activity = time.monotonic()
        self.closing = False
        self._terminal_logged = False
        threading.Thread(target=self.idle_release, daemon=True).start()

    def log(self, kind, *, run=None, episode=_UNSET, **detail):
        with (self.root / "actions.jsonl").open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "time": now(),
                        "run": self.state["run"] if run is None else run,
                        "episode": self.state.get("episode") if episode is _UNSET else episode,
                        "event": kind,
                        **detail,
                    },
                    ensure_ascii=False,
                    allow_nan=False,
                )
                + "\n"
            )

    def idle_release(self):
        while True:
            time.sleep(30)
            with self.lock:
                if self.closing:
                    return
                if self.child and time.monotonic() - self.activity > 3600 and not self.pending:
                    self.release(
                        "Released the simulation after an hour without input. Start a new session to continue."
                    )

    def _settle(self, phase, **detail):
        if self.pending:
            self.pending.update(phase=phase, updated=now(), **detail)
            self.log("receipt", record=self.pending)
            if phase in ("done", "failed", "unknown", "rejected"):
                self.pending = None

    def _stale(self):
        t = time.monotonic()
        if t - self.last > 5:
            return True
        if self.state["mode"] != "offline" and t - self.last_view > 2.5:
            return True
        return not all(v in self.images for v in ("external", "wrist"))

    def preview_packet(self, seen):
        with self.changed:
            if seen == f"{self.state['run']}-{self.counter}" and not self.closing:
                self.changed.wait(0.12)
            return self.frames.encode(
                dict(self.view(seen, binary=True), websocket=self.websocket), seen
            )

    def view(self, seen, *, binary=False):
        with self.lock:
            s = dict(self.state)
            s["stale"] = self._stale()
            s["age"] = round(time.monotonic() - self.last_view, 2) if self.last_view else None
            s["busy"] = self.pending is not None
            s["history"] = [dict(r) for r in list(self.receipts.values())[-25:][::-1]]
            s["revision"] = f"{s['run']}-{self.counter}"
            if seen != s["revision"]:
                s["images"] = (
                    self.images if binary else self.frames.json_images(self.images, s.get("codec"))
                )
            return s

    def release(self, message="Simulation closed. Releasing GPU."):
        with self.lock:
            self._settle("unknown", error="Episode closed without an action receipt.")
            if self.owner:
                self.owner.set()
            self.owner = None
            self._terminal_logged = False
            self.state.update(phase="idle", message=message)
            self.log("release")

    def tasks(self, refresh=False):
        # SSH authentication must never block state polling or interrupt a live episode.
        with self.catalog_lock:
            if refresh or not self.catalog:
                self.catalog = transport.discover(self.cfg)
            return self.catalog

    def start(self, task, seed, mode, old=None, tactile=False):
        if type(tactile) is not bool:
            raise ValueError("Invalid tactile setting.")
        check_settings(task, seed, mode)
        entry = transport.select(self.tasks(), task)
        task = entry["id"]
        with self.lock:
            if self.closing:
                raise ValueError("The console is shutting down.")
            if old is not None and old != self.state["run"]:
                raise ValueError("Stale episode. Refresh the page.")
            if self.state["phase"] == "loading":
                raise ValueError("Starting the episode. Please wait.")
            if self.owner:
                self.owner.set()
            self._settle("unknown", error="Reset before receiving the action result.")
            token = threading.Event()
            self.owner = token
            run = uuid.uuid4().hex[:16]
            self.state = dict(
                run=run,
                phase="loading",
                tactile=tactile,
                mode=mode,
                seed=seed,
                task=task,
                task_label=entry["label"],
                task_label_zh=entry.get("label_zh"),
                message="Connecting over SSH. Check the terminal for a login prompt."
                if self.cfg.host
                else "Starting the local simulation worker.",
                started=time.time(),
            )
            self.counter += 1
            self.last_view = self.last = 0
            self.activity = time.monotonic()
            self.images = {}
            self.frames = stream.Frames()
            self.receipts = {}
            self._terminal_logged = False
            self.log(
                "start",
                task=task,
                mode=mode,
                seed=seed,
                preview=self.cfg.preview,
                **preview.encoding(self.cfg.codec, mode, self.cfg.preview, self.cfg.encoder),
            )
            thread = threading.Thread(
                target=self.launch, args=(token, run, entry, seed, mode, tactile), daemon=True
            )
            previous = getattr(self, "thread", None)
            self.thread = thread
            thread.previous = previous
            thread.start()
            return dict(run=run)

    def launch(self, token, run, entry, seed, mode, tactile):
        prev = threading.current_thread().previous
        if prev:
            prev.join()
        threading.current_thread().previous = None
        if token.is_set():
            return
        proc = None
        ended = threading.Event()
        terminal_done = threading.Event()
        session_episode = None
        terminal_logged = False
        try:
            with (self.root / (run + ".log")).open("wb") as log:
                proc = transport.deploy(self.cfg, run, entry, seed, mode, log, tactile)
                with self.lock:
                    self.child = proc
                    if token is self.owner:
                        self.state.update(message="Loading scene and robot")

                def disconnect():
                    token.wait()
                    if proc.poll() is not None:
                        return
                    deadline = time.monotonic() + 75
                    if ended.is_set():
                        terminal_done.wait(timeout=max(0.0, deadline - time.monotonic()))
                    if proc.poll() is None:
                        try:
                            proc.stdin.close()
                        except OSError:
                            pass
                        try:
                            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
                        except subprocess.TimeoutExpired:
                            proc.terminate()

                threading.Thread(target=disconnect, daemon=True).start()
                for event in preview.events(proc.stdout, log):
                    kind = event.get("type")
                    with self.changed:
                        if kind == "meta" and event.get("episode") is not None:
                            session_episode = event["episode"]
                        elif kind == "view" and (event.get("status") or {}).get("active") is False:
                            ended.set()
                        elif kind == "error":
                            terminal_done.set()
                        elif kind == "terminal":
                            ended.set()
                            report = event.get("report")
                            if (
                                session_episode is None
                                and isinstance(report, dict)
                                and report.get("episode_id") is not None
                            ):
                                session_episode = report["episode_id"]
                        if token is self.owner:
                            if kind == "terminal":
                                if terminal_logged:
                                    continue
                                terminal_logged = True
                            self.update(event)
                            self.changed.notify_all()
                            if kind == "terminal":
                                terminal_done.set()
                        elif kind == "terminal" and not terminal_logged:
                            terminal_logged = True
                            detail = {k: v for k, v in event.items() if k != "type"}
                            self.log(
                                "terminal",
                                run=run,
                                episode=session_episode,
                                detail=detail,
                            )
                            terminal_done.set()
                code = proc.wait()
                if code == 73:
                    raise RuntimeError(
                        "Another console session is running under this account. Stop it from the original device first."
                    )
                if code == 74:
                    raise RuntimeError("No idle GPU available. Try again later.")
                if code == 75:
                    raise RuntimeError(
                        "Simulation environment or assets unavailable. Run --check to inspect the remote configuration."
                    )
                if self.cfg.host and code == 255:
                    raise RuntimeError(
                        "SSH failed. Check the terminal or run --check to verify connectivity and access."
                    )
                with self.lock:
                    if token is self.owner and self.state["phase"] not in ("ended", "error"):
                        raise RuntimeError("Simulation disconnected. Check the logs and restart.")
        except Exception as e:
            with self.lock:
                if token is self.owner:
                    self._settle("unknown", error="Connection lost. The action was not resent.")
                    message = (
                        str(e)
                        if isinstance(e, RuntimeError)
                        else "Remote launch or communication failed. Check SSH and the run log."
                        if self.cfg.host
                        else "Local worker failed. Check the run log."
                    )
                    self.state.update(phase="error", message=message)
                    self.log("error", detail=str(e)[:400])
        finally:
            terminal_done.set()
            token.set()
            if proc and proc.poll() is None:
                try:
                    proc.wait(timeout=80)
                except subprocess.TimeoutExpired:
                    proc.terminate()
            with self.lock:
                if self.child is proc:
                    self.child = None

    def update(self, m):
        kind = m.pop("type")
        s = self.state
        self.last = time.monotonic()
        if kind == "view":
            images = m.pop("images")
            if m["frame"] != s.get("frame") or s["mode"] == "offline":
                self.last_view = self.last
            self.images = images
            self.counter += 1
            self.frames.replace(
                f"{s['run']}-{self.counter}",
                m.get("codec"),
                m.pop("parts", ()),
                m.pop("keyframe", True),
            )
            m.setdefault("view_pose", m["pose"])
            if (
                s.get("arm") == m.get("arm", s.get("arm"))
                and s.get("pose")
                and s["pose"]["sim_s"] > m["pose"]["sim_s"]
            ):
                m.pop("pose")
                m.pop("arm_poses", None)
            if not s.get("initial"):
                s["initial"] = m["view_pose"]
            s.update(m)
            if s["phase"] not in ("ended", "error"):
                s.update(phase="ready" if m["status"]["active"] else "ended", message="")
        elif kind == "missing":
            if m.get("message"):
                self.log("notice", message=m["message"])
            self.images = {}
            self.frames = stream.Frames()
            self.counter += 1
        elif kind == "meta":
            m.pop("mode", None)
            s.update(m)
            self.log("connected", metadata=m)
        elif kind == "loading":
            s["message"] = m["message"]
            if "gpu" in m:
                s["gpu"] = m["gpu"]
        elif kind == "error":
            self._settle("unknown", error=m["message"])
            s.update(phase="error", message=m["message"])
            self.log("error", detail=m)
        elif kind == "terminal":
            if self._terminal_logged:
                return
            self._terminal_logged = True
            if s["phase"] != "error":
                s.update(phase="ended", message="", **m)
            self._settle("unknown", error="Episode ended without an action receipt.")
            episode = s.get("episode")
            if episode is None and isinstance(m.get("report"), dict):
                episode = m["report"].get("episode_id")
            self.log("terminal", episode=episode, detail=m)
        elif kind == "notice":
            self.log("notice", message=m["message"])
        elif kind in ("phase", "done", "failed") and self.pending and m["id"] == self.pending["id"]:
            if kind == "phase":
                self._settle(m["phase"], **{k: v for k, v in m.items() if k not in ("id", "phase")})
            elif kind == "done":
                d = m["data"]
                if "waypoints" in d:
                    s["waypoints"] = d["waypoints"]
                if "pose" in d and d["pose"]["sim_s"] >= s["pose"]["sim_s"]:
                    s["pose"] = d["pose"]
                    if "arm_poses" in d:
                        s["arm_poses"] = d["arm_poses"]
                self._settle(
                    "failed" if d.get("warning") else "done", data=d, error=d.get("warning")
                )
            else:
                self._settle("unknown" if m.get("unknown") else "failed", error=m["error"])
                if m.get("unknown"):
                    s.update(
                        phase="error",
                        message="The simulator closed the episode after an execution timeout.",
                    )

    def submit(self, msg):
        with self.lock:
            s = self.state
            rid = msg.get("id")
            if not isinstance(rid, str) or not re.fullmatch("[a-zA-Z0-9_-]{6,70}", rid):
                raise ValueError("Invalid action ID.")
            if not s.get("episode") or msg.get("episode") != s.get("episode"):
                raise ValueError("The episode changed. Refresh the state.")
            if rid in self.receipts:
                old = self.receipts[rid]
                if msg.get("body") != old["body"] or msg.get("arm") != old["arm"]:
                    raise ValueError("This ID belongs to another action.")
                return dict(old)
            if s["phase"] != "ready" or not self.child:
                raise ValueError("Simulation is not ready.")
            if self.pending:
                raise ValueError("An action is already in progress.")
            c = msg.get("body")
            if msg.get("arm") != s.get("arm"):
                raise ValueError("The active arm changed. Refresh the state.")
            name = allowed(c, s)
            if self._stale() and name not in READS:
                raise ValueError(
                    "Stale view or disconnected session. Refresh the observation first."
                )
            if msg.get("source") not in ("button", "json", "camera", "keyboard"):
                raise ValueError("Unknown action source.")
            displayed = msg.get("displayed_frame")
            if displayed is not None and (
                type(displayed) is not int
                or not 0 <= displayed < 2**53
                or (
                    name == "point" and msg["source"] == "camera" and displayed != c.get("frame_id")
                )
            ):
                raise ValueError("Invalid displayed frame.")
            if name == "point" and "frame_id" not in c:
                c = {**c, "frame_id": s["frame"] if displayed is None else displayed}
            self.activity = time.monotonic()
            record = dict(
                id=rid,
                seq=len(self.receipts) + 1,
                arm=s.get("arm"),
                body=msg["body"],
                source=msg["source"],
                received=now(),
                phase="accepted",
                frame=c.get("frame_id", s.get("frame")),
                displayed_frame=msg.get("displayed_frame"),
            )
            self.pending = self.receipts[rid] = record
            self.log("submitted", record=record)
            try:
                self.child.stdin.write(
                    (
                        json.dumps(dict(id=rid, episode=s["episode"], arm=s.get("arm"), body=c))
                        + "\n"
                    ).encode()
                )
                self.child.stdin.flush()
            except OSError:
                self._settle("unknown", error="Connection lost. Action outcome unknown.")
                s.update(phase="error", message="Connection lost. The action was not resent.")
            return dict(record)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def valid(self):
        return self.headers.get("Host") == self.server.authority

    def reply(self, data, status=200, mime="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(
                data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "Content-Security-Policy",
                f"default-src 'self'; connect-src 'self' ws://{self.server.authority}; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def do_GET(self):
        if not self.valid():
            return self.reply({"error": "Local access only."}, 403)
        u = urlsplit(self.path)
        c = self.server.console
        asset = web.asset(u.path, parse_qs(u.query).get("lang", ["en"])[0])
        if asset:
            return self.reply(asset[0], 200, asset[1])
        if u.path == "/stream":
            return stream.socket_preview(self)
        if u.path == "/view":
            seen = parse_qs(u.query).get("seen", [""])[0]
            return self.reply(c.preview_packet(seen), 200, "application/octet-stream")
        if u.path == "/state":
            return self.reply(c.view(parse_qs(u.query).get("seen", [""])[0]))
        if u.path.startswith("/action/"):
            with c.lock:
                rec = c.receipts.get(u.path[8:])
                return self.reply(rec or {"error": "Action not found."}, 200 if rec else 404)
        if u.path == "/history":
            with c.lock:
                return self.reply(dict(run=c.state, actions=list(c.receipts.values())))
        if u.path == "/favicon.ico":
            return self.reply(b"", 204)
        self.reply({"error": "Not found"}, 404)

    def do_POST(self):
        if not self.valid() or self.headers.get("Origin") != "http://" + self.server.authority:
            return self.reply({"error": "Use the local console."}, 403)
        if self.headers.get_content_type() != "application/json":
            return self.reply({"error": "JSON required."}, 415)
        c = self.server.console
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 8192:
                raise ValueError("The request body must fit within 8192 bytes.")
            msg = parse(self.rfile.read(size))
            if type(msg) is not dict:
                raise ValueError("A JSON object is required.")
            if self.path == "/tasks":
                return self.reply(list(c.tasks(refresh=msg.get("refresh") is True).values()))
            if self.path == "/action":
                return self.reply(c.submit(msg), 202)
            if self.path == "/session":
                with c.lock:
                    if not msg.get("run") or msg["run"] != c.state["run"]:
                        raise ValueError("The session has changed.")
                    if msg.get("operation") == "close":
                        c.release()
                        return self.reply({"ok": True})
                if msg.get("operation") == "start":
                    return self.reply(
                        c.start(
                            task_id(msg["task"]),
                            msg["seed"],
                            msg["mode"],
                            msg["run"],
                            msg.get("tactile", False),
                        ),
                        202,
                    )
            return self.reply({"error": "Unknown operation."}, 404)
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as e:
            with c.lock:
                c.log("rejected", error=str(e)[:240])
            return self.reply({"error": str(e)[:240]}, 422)


def open_existing(port, open_browser):
    url = f"http://127.0.0.1:{port}/"
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            url, timeout=2
        ) as response:
            if "<title>RUABench</title>" not in response.read(2048).decode("utf-8", "ignore"):
                return False
    except OSError:
        return False
    print(
        "A console already uses this port. Keeping the existing session. Select another --port to use new settings.",
        url,
        flush=True,
    )
    if open_browser:
        webbrowser.open(url)
    return True


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description=__doc__, argument_default=argparse.SUPPRESS, allow_abbrev=False
    )
    p.add_argument(
        "--config", type=Path, default=None, help="use this JSON file instead of settings.json"
    )
    p.add_argument("--port", type=int, help="local browser port (default 8765)")
    location = p.add_mutually_exclusive_group()
    location.add_argument(
        "--local",
        action="store_true",
        help="use the local Linux simulator, overriding the saved SSH host",
    )
    location.add_argument("--host", help="simulation host IPv4 address, hostname or SSH alias")
    p.add_argument("--user", help="simulation host SSH username")
    p.add_argument("--ssh-port", type=int, help="remote SSH port (default from OpenSSH)")
    p.add_argument(
        "--remote-profile", help="Linux profile name under ~/.config/ruabench (default skydive)"
    )
    p.add_argument(
        "--tactile",
        action=argparse.BooleanOptionalAction,
        help="enable tactile feedback for --check or the initial episode",
    )
    p.add_argument("--jump-host", help="SSH jump host or alias (-J)")
    p.add_argument("--connect-timeout", type=int, help="SSH connection timeout in seconds")
    p.add_argument("--identity-file", help="use an existing key on this device")
    p.add_argument("--external-camera", help="global camera channel (default external)")
    p.add_argument("--wrist-camera", help="wrist channel (default from the active episode)")
    p.add_argument(
        "--preview", choices=("standard", "compact"), help="preview size and sampling interval"
    )
    p.add_argument(
        "--codec",
        choices=("auto", "jpeg", "png", "h264"),
        help="auto selects PNG offline and H.264 online. Compact previews use JPEG.",
    )
    p.add_argument(
        "--encoder",
        choices=("nvenc", "x264"),
        help="H.264 encoder on the simulation host. Default NVENC, x264 uses the CPU.",
    )
    p.add_argument("--gpu", type=int, help="use this GPU only if idle")
    p.add_argument("--task", help="exact registered task ID (default first entry)")
    p.add_argument("--mode", choices=MODES)
    p.add_argument("--seed", type=int)
    p.add_argument("--logs", type=Path, default=transport.ROOT / "logs")
    p.add_argument(
        "--idle", action=argparse.BooleanOptionalAction, help="wait for a browser start command"
    )
    p.add_argument("--open", action="store_true", default=False, help="open the browser")
    inspect = p.add_mutually_exclusive_group()
    inspect.add_argument(
        "--list-tasks",
        action="store_true",
        default=False,
        help="read the task registry without starting a simulator",
    )
    inspect.add_argument(
        "--show-config",
        action="store_true",
        default=False,
        help="show connection and camera settings without contacting the host",
    )
    inspect.add_argument(
        "--check",
        action="store_true",
        default=False,
        help="check simulation paths and any SSH connection without running simulation",
    )
    p.add_argument(
        "--batch", action="store_true", default=False, help="disable interactive SSH login"
    )
    args = p.parse_args(argv)
    cfg = argparse.Namespace(**{**transport.read_settings(args.config), **vars(args)})
    if getattr(args, "local", False):
        if any(hasattr(args, k) for k in ("user", "ssh_port", "identity_file", "jump_host")):
            raise ValueError("Do not combine --local with SSH options.")
        cfg.host = cfg.user = cfg.ssh_port = cfg.identity_file = cfg.jump_host = None
    check_settings(cfg.task, cfg.seed, cfg.mode)
    if cfg.preview == "compact" and cfg.codec not in ("auto", "jpeg"):
        raise ValueError("Compact previews require JPEG. Choose standard for PNG or H.264.")
    if cfg.preview not in ("standard", "compact"):
        raise ValueError("Choose standard or compact for preview.")
    transport.profile(cfg)
    if type(cfg.tactile) is not bool:
        raise ValueError("tactile must be true or false")
    if type(cfg.idle) is not bool:
        raise ValueError("Set idle to true or false.")
    cameras = [cfg.external_camera]
    if cfg.wrist_camera is not None:
        cameras.append(cfg.wrist_camera)
    for name in cameras:
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]*", name):
            raise ValueError("Use a channel name such as external or wrist.")
    if cfg.external_camera == cfg.wrist_camera:
        raise ValueError("Use different channels for the global and wrist views.")
    return cfg


def show_config(cfg):
    user = cfg.user or "SSH config"
    port = cfg.ssh_port or "SSH config (usually 22)"
    jump = cfg.jump_host or "SSH config"
    if cfg.host:
        print(f"Simulation host  {cfg.host}  user {user}  SSH port {port}")
        print(f"Jump host  {jump}  connection timeout {cfg.connect_timeout} s")
    else:
        print("Simulation host  local Linux worker")
    print(f"Simulation profile  {cfg.remote_profile}  tactile {cfg.tactile}")
    print(f"Local URL  http://127.0.0.1:{cfg.port}/")
    wrist = cfg.wrist_camera or "Auto-select primary wrist camera"
    size = "320 × 240" if cfg.preview == "compact" else "640 × 480"
    print(f"Cameras  global {cfg.external_camera}  wrist {wrist}  preview {cfg.preview} {size}")
    info = preview.encoding(cfg.codec, cfg.mode, cfg.preview, cfg.encoder)
    print(f"Preview codec  {info['codec']} / {info['encoder']} ({cfg.codec}, {cfg.mode})")
    gpu = "Auto-select idle GPU" if cfg.gpu is None else cfg.gpu
    start = "Waiting for the browser" if cfg.idle else "Start episode on launch"
    print(f"Settings  {cfg.task or 'first entry'}  {cfg.mode}  seed {cfg.seed}  GPU {gpu}  {start}")
    print(f"Local logs  {cfg.logs.expanduser().resolve()}")


def main():
    os.umask(0o077)
    cfg = parse_args()
    if cfg.list_tasks:
        for item in transport.discover(cfg).values():
            label = item["label"]
            if item["overlay"]:
                label += " · " + web.labels("en")["legacyHand"]
            print(item["id"], label, sep="\t")
        return 0
    if cfg.check:
        show_config(cfg)
        return transport.check(cfg)
    transport.endpoint(cfg)
    if cfg.show_config:
        show_config(cfg)
        return 0
    try:
        server = ThreadingHTTPServer(("127.0.0.1", cfg.port), Handler)
    except OSError as exc:
        if open_existing(cfg.port, cfg.open):
            return 0
        raise RuntimeError(
            f"Local port {cfg.port} is unavailable. Change port in settings.json."
        ) from exc
    show_config(cfg)
    if cfg.host:
        print("If SSH requests login, use this terminal.", flush=True)
    with server as http:
        http.authority = f"127.0.0.1:{http.server_port}"
        service = http.console = Console(cfg)
        url = "http://" + http.authority + "/"
        print("RUABench   " + url, flush=True)

        def close(*_):
            threading.Thread(target=http.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, close)
        try:
            if not cfg.idle:
                service.start(cfg.task, cfg.seed, cfg.mode, tactile=cfg.tactile)
            if cfg.open:
                webbrowser.open(url)
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            service.closing = True
            service.release()
            if hasattr(service, "thread"):
                service.thread.join(timeout=85)


if __name__ == "__main__":
    sys.exit(main())
