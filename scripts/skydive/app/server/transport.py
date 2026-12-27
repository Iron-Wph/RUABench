"""Launch the same isolated Linux worker locally or through OpenSSH."""

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from .. import preview
from ..commands import task_id
from . import web

HERE = Path(__file__).resolve().parent
APP = HERE.parent
REMOTE_DIR = APP / "remote"
ROOT = APP.parent
REMOTE = ".local/state/ruabench/skydive"


DEFAULTS = dict(
    host=None,
    user=None,
    ssh_port=None,
    identity_file=None,
    jump_host=None,
    remote_profile="skydive",
    tactile=False,
    connect_timeout=8,
    port=8765,
    external_camera="external",
    wrist_camera=None,
    preview="standard",
    codec="auto",
    encoder="nvenc",
    task=None,
    mode="offline",
    seed=100064,
    gpu=None,
    idle=False,
)


def read_settings(path=None):
    if path is None:
        path = ROOT / "settings.json"
        if not path.exists():
            return DEFAULTS.copy()
    config = json.loads(path.expanduser().read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or config.keys() - DEFAULTS.keys():
        raise ValueError(f"Check the settings in {path}. OpenSSH manages credentials.")
    return {**DEFAULTS, **config}


def check_settings(cfg):
    if type(cfg.port) is not int or not 1 <= cfg.port <= 65535:
        raise ValueError("Choose a port from 1 to 65535.")
    if cfg.gpu is not None and (type(cfg.gpu) is not int or cfg.gpu < 0):
        raise ValueError("Choose a non-negative GPU index.")


def endpoint(cfg):
    """A missing host selects a local worker. Never retry a failed SSH login locally."""
    if cfg.host is not None:
        return ssh_args(cfg)
    if any(x is not None for x in (cfg.user, cfg.ssh_port, cfg.jump_host, cfg.identity_file)):
        raise ValueError("SSH options require --host. To override stored settings, use --local.")
    check_settings(cfg)
    if not shutil.which("bash"):
        raise ValueError("Local simulation needs a Linux host with Bash. Use --host for SSH.")
    return ["bash", "-c"]


def ssh_args(cfg):
    if not shutil.which("ssh"):
        raise RuntimeError("OpenSSH client not found. Add ssh to PATH.")
    if not cfg.host:
        raise ValueError("Specify a simulation host IP or SSH alias with --host or settings.json.")
    for item in (cfg.host, cfg.user, cfg.jump_host):
        if item is None:
            continue
        if not isinstance(item, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", item):
            raise ValueError(
                "Use hostnames, IPv4 addresses or aliases for host and jump_host. Specify the user separately."
            )
    if type(cfg.connect_timeout) is not int or cfg.connect_timeout <= 0:
        raise ValueError("Set connect_timeout to a positive integer in seconds.")
    if cfg.identity_file is not None and (
        not isinstance(cfg.identity_file, str) or not cfg.identity_file
    ):
        raise ValueError("Set identity_file to a local private key path or null.")
    check_settings(cfg)
    if cfg.ssh_port is not None and (
        type(cfg.ssh_port) is not int or not 1 <= cfg.ssh_port <= 65535
    ):
        raise ValueError("Choose an SSH port from 1 to 65535.")
    # Use the verified known_hosts and ProxyJump configuration for this alias.
    args = ["ssh", "-T"]
    if cfg.user:
        args.extend(["-l", cfg.user])
    if cfg.ssh_port is not None:
        args.extend(["-p", str(cfg.ssh_port)])
    if cfg.jump_host:
        args.extend(["-J", cfg.jump_host])
    options = [
        f"ConnectTimeout={cfg.connect_timeout}",
        "ServerAliveInterval=8",
        "ServerAliveCountMax=3",
        "StrictHostKeyChecking=yes",
        "UpdateHostKeys=no",
        "ForwardAgent=no",
        "ClearAllForwardings=yes",
        "ControlMaster=no",
        "ControlPath=none",
        "NumberOfPasswordPrompts=2",
    ]
    if cfg.batch or not sys.stdin.isatty():
        options.append("BatchMode=yes")
    for option in options:
        args.extend(["-o", option])
    if cfg.identity_file:
        key = Path(os.path.expandvars(cfg.identity_file)).expanduser()
        if not key.is_absolute():
            key = Path.cwd() / key
        if not key.is_file():
            raise ValueError("The local identity file does not exist.")
        args.extend(["-o", "IdentitiesOnly=yes", "-i", str(key)])
    return [*args, cfg.host]


CHECK_FILES = (
    (REMOTE_DIR / "remote.sh", "remote.sh"),
    (APP / "__init__.py", "app/__init__.py"),
    (APP / "preview.py", "app/preview.py"),
    (REMOTE_DIR / "__init__.py", "app/remote/__init__.py"),
    (REMOTE_DIR / "runtime.py", "app/remote/runtime.py"),
)
REMOTE_FILES = (
    *CHECK_FILES,
    (APP / "commands.py", "app/commands.py"),
    (REMOTE_DIR / "worker.py", "app/remote/worker.py"),
    (REMOTE_DIR / "geometry.py", "app/remote/geometry.py"),
    (REMOTE_DIR / "adapter.py", "app/remote/adapter.py"),
    (REMOTE_DIR / "motion.py", "app/remote/motion.py"),
    (REMOTE_DIR / "observations.py", "app/remote/observations.py"),
)


def profile(cfg, mode=None):
    name = cfg.remote_profile
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Use a remote profile name without a path or .env suffix")
    codec = preview.resolve(cfg.codec, mode or cfg.mode, cfg.preview)
    if cfg.encoder not in ("nvenc", "x264"):
        raise ValueError("Choose nvenc or x264 for H.264.")
    prefix = 'cd "$HOME" || exit 75; ' if cfg.host is None else ""
    return (
        prefix + f"export RUABENCH_CONSOLE_PROFILE={name} RUABENCH_CONSOLE_CODEC={codec} "
        f"RUABENCH_CONSOLE_ENCODER={cfg.encoder}; "
    )


def entries(data):
    """Use native IDs first. Older runners can apply registered FR3 overlays."""
    rows = {}
    for item in data["entries"]:
        key = task_id(item["task_id"])
        if key in rows:
            raise ValueError("Duplicate task ID " + key)
        # Older catalogues supply only a Chinese title. Preserve it for Chinese
        # pages and use the registered config or class name for the English list.
        title = item.get("name") or ""
        chinese = item.get("name_zh")
        if re.search(r"[\u3400-\u9fff]", title):
            chinese = chinese or title
            title = ""
        label = item.get("name_en") or title
        if not label and item.get("config"):
            label = Path(item["config"]).parent.name.replace("_", " ")
        if not label and item.get("class"):
            name = item["class"].rsplit(":", 1)[-1].removesuffix("Task")
            if re.fullmatch(r"[A-Za-z0-9_]+", name):
                label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ")
        rows[key] = dict(id=key, label=label or key, source=key, overlay=False)
        if chinese:
            rows[key]["label_zh"] = chinese
    if not rows:
        raise ValueError("The host has no registered tasks.")
    if data.get("legacy_fr3"):
        # Standalone distributions can include the same upstream catalogue beside start.py.
        path = ROOT.parent.parent / "ruabench/task/catalogue.json"
        if not path.is_file():
            path = ROOT / "catalogue.json"
        if path.is_file():
            for item in json.loads(path.read_text(encoding="utf-8")):
                key, source = task_id(item["task_id"]), item.get("source_task_id")
                if item.get("embodiment") == "fr3_sharpa" and source in rows and key not in rows:
                    rows[key] = dict(rows[source], id=key, source=source, overlay=True)
    return rows


def discover(cfg):
    result = subprocess.run(
        [*endpoint(cfg), profile(cfg) + "bash -s -- list auto ''"],
        cwd=HERE,
        input=(REMOTE_DIR / "remote.sh").read_bytes().replace(b"\r\n", b"\n"),
        stdout=subprocess.PIPE,
    )
    if result.returncode:
        if cfg.host is None:
            raise ValueError("Task discovery failed. Check the local simulation profile.")
        raise ValueError("Task discovery failed. Check SSH and the server configuration.")
    try:
        return entries(json.loads(result.stdout))
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid task registry. Check ruabench/task/catalogue.json.") from exc


def select(rows, key):
    if key is None:
        return next(iter(rows.values()))
    if task_id(key) not in rows:
        raise ValueError("Unregistered task " + key + ". Reload the task list.")
    return rows[key]


def check(cfg):
    args = endpoint(cfg)
    for path in (*(src for src, _ in REMOTE_FILES), *web.FILES):
        if not path.is_file():
            raise FileNotFoundError(path)
    print(f"Checking {cfg.host or 'local Linux host'} without starting a simulation.", flush=True)
    entry = select(discover(cfg), cfg.task)
    gpu = "auto" if cfg.gpu is None else str(cfg.gpu)
    command = shlex.join(
        [
            "bash",
            "remote.sh",
            "check",
            gpu,
            entry["id"],
            str(cfg.seed),
            cfg.mode,
            "touch" if cfg.tactile else "vision",
            entry["source"] if entry["overlay"] else "",
        ]
    )
    # The check runs the same configuration builder in a temporary directory.
    script = (
        profile(cfg) + "set -eu; umask 077; "
        f"mkdir -p {REMOTE}/runs; cd {REMOTE}/runs; "
        'd=$(mktemp -d "$PWD/check.XXXXXXXX"); '
        """trap 'rm -rf -- "$d"' EXIT; cd "$d"; tar xf -; """ + command
    )
    res = subprocess.run([*args, script], cwd=HERE, input=package(CHECK_FILES))
    if cfg.host and res.returncode == 255:
        print("SSH failed. Verify connectivity, host identity and login access.", file=sys.stderr)
    return res.returncode


def package(files=REMOTE_FILES):
    data = io.BytesIO()
    with tarfile.open(mode="w", fileobj=data, format=tarfile.GNU_FORMAT) as tf:
        for path, arcname in files:
            raw = path.read_bytes()
            if arcname.endswith(".sh"):
                raw = raw.replace(b"\r\n", b"\n")
            entry = tarfile.TarInfo(arcname)
            entry.size = len(raw)
            entry.mode = 0o600
            tf.addfile(entry, io.BytesIO(raw))
    return data.getvalue()


def deploy(cfg, run, entry, seed, mode, log, tactile=False):
    # Send a fixed-length archive and then reuse the same worker pipes for the episode.
    # A dedicated directory avoids overwriting files used by another device.
    if not re.fullmatch(r"[0-9a-f]{16}", run):
        raise ValueError("Invalid run directory.")
    bundle = package()
    gpu = "auto" if cfg.gpu is None else str(cfg.gpu)
    argv = shlex.join(
        [
            "bash",
            "remote.sh",
            "run",
            gpu,
            task_id(entry["id"]),
            str(seed),
            mode,
            "touch" if tactile else "vision",
            cfg.preview,
            cfg.external_camera,
            cfg.wrist_camera or "",
            task_id(entry["source"]) if entry["overlay"] else "",
        ]
    )
    remote = (
        f"set -eu; umask 077; mkdir -p {REMOTE}/runs; cd {REMOTE}/runs; "
        f"mkdir {run}; cd {run}; head -c {len(bundle)} > upload.tar; "
        f'test "$(wc -c < upload.tar)" -eq {len(bundle)}; tar xf upload.tar; '
        f"exec flock -n -E 73 ../../.session.lock {argv}"
    )
    proc = subprocess.Popen(
        [*endpoint(cfg), profile(cfg, mode) + remote],
        cwd=HERE,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=log,
    )
    try:
        proc.stdin.write(bundle)
        proc.stdin.flush()
    except OSError as error:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait()
        if cfg.host is None:
            raise RuntimeError("Worker transfer interrupted. Check the local run log.") from error
        raise RuntimeError(
            "SSH transfer interrupted. Check the terminal or run --check."
        ) from error
    return proc
