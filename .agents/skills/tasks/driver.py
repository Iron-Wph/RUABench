#!/usr/bin/env python3
"""Read-only task preflight and command-preview driver for RUABench.

Subcommands::

    list                          summarize tasks by family and embodiment variants
    show <task_id|number>         inspect catalogue entry, config paths, and variants
    dry-run <task_id|number>      print (or --run) offline eval --dry-run command
    check-config <task_id|number> print (or --run) ruabench run --check-config command
    smoke-cmd --sha <40-hex>      print the isolated 5-step GPU smoke command
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[3]
CATALOGUE_PATH = REPO_ROOT / "ruabench" / "task" / "catalogue.json"
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")


def load_catalogue(root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    """Load ``ruabench/task/catalogue.json`` offline without importing Isaac Sim."""
    path = root / "ruabench" / "task" / "catalogue.json"
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_entry(query: str, catalogue: list[dict[str, Any]]) -> dict[str, Any]:
    """Resolve a task ID (e.g. ``C-TR-01``) or number (e.g. ``1`` / ``task 01``)."""
    raw = query.strip()
    lowered = raw.lower().replace("-", " ").replace("_", " ")
    num_str = lowered.removeprefix("task ").strip()
    if num_str.isdecimal():
        num = int(num_str)
        for row in catalogue:
            if row.get("number") == num:
                return row
    for row in catalogue:
        if row.get("task_id", "").lower() == raw.lower():
            return row
    raise SystemExit(f"error: unknown task '{query}'")


def family_of(row: dict[str, Any]) -> str:
    """Extract the task family directory from ``config``."""
    parts = Path(row["config"]).parts
    return parts[1] if len(parts) > 1 else "unknown"


def _cmd_list(catalogue: list[dict[str, Any]]) -> int:
    families = Counter(family_of(row) for row in catalogue)
    embodiments = Counter(row.get("embodiment", "default") for row in catalogue)
    print(f"Total tasks: {len(catalogue)}")
    print("\nBy family:")
    for fam, count in sorted(families.items()):
        print(f"  {fam}: {count}")
    print("\nBy embodiment:")
    for emb, count in sorted(embodiments.items()):
        print(f"  {emb}: {count}")
    return 0


def _cmd_show(query: str, catalogue: list[dict[str, Any]]) -> int:
    row = resolve_entry(query, catalogue)
    tid = row["task_id"]
    cfg_rel = f"ruabench/task/{row['config']}"
    lang_rel = Path(cfg_rel).with_name("language.yaml").as_posix()
    print(f"number: {row['number']:02d} (task {row['number']:02d})")
    print(f"task_id: {tid}")
    print(f"family: {family_of(row)}")
    print(f"class: {row['class']}")
    print(f"config: {cfg_rel}")
    print(f"language: {lang_rel}")
    if "source_task_id" in row:
        print(f"source_task_id: {row['source_task_id']}")
    if "embodiment" in row:
        print(f"embodiment: {row['embodiment']}")
    variants = [r["task_id"] for r in catalogue if r.get("source_task_id") == tid]
    if variants:
        print(f"variants: {', '.join(variants)}")
    return 0


def _cmd_eval_preview(args: argparse.Namespace, catalogue: list[dict[str, Any]]) -> int:
    row = resolve_entry(args.task, catalogue)
    cmd = [
        sys.executable,
        "-m",
        "ruabench",
        "eval",
        "vla",
        args.policy,
        "--task",
        row["task_id"],
        "--scene",
        args.scene,
        "--seed",
        str(args.seed),
        "--mode",
        args.mode,
        "--output",
        args.output,
        "--dry-run",
    ]
    print(shlex.join(cmd))
    if args.run:
        return subprocess.run(cmd, cwd=REPO_ROOT, timeout=90).returncode
    return 0


def _cmd_check_config(args: argparse.Namespace, catalogue: list[dict[str, Any]]) -> int:
    row = resolve_entry(args.task, catalogue)
    cmd = [sys.executable, "-m", "ruabench", "run", "--task", row["task_id"], "--check-config"]
    print(shlex.join(cmd))
    if args.run:
        return subprocess.run(cmd, cwd=REPO_ROOT, timeout=90).returncode
    return 0


def _cmd_smoke(args: argparse.Namespace) -> int:
    if not SHA40_RE.match(args.sha):
        raise SystemExit("error: --sha must be a full 40-character lowercase commit SHA")
    cmd = [
        "python",
        ".github/scripts/gpu_smoke.py",
        "--sha",
        args.sha,
        "--output",
        args.output,
    ]
    print("# Requires allocated GPU, .venv-isaac, and RUABENCH_USD_ASSETS.")
    print("# Verifies 5 steps, rendering evidence, and cleanup (not full-episode task success).")
    print(shlex.join(cmd))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="summarize tasks by family and embodiment")

    p_show = sub.add_parser("show", help="inspect a task entry and its variants")
    p_show.add_argument("task", help="task_id (e.g. C-TR-01) or number (e.g. 1)")

    p_dry = sub.add_parser("dry-run", help="preview or run eval --dry-run")
    p_dry.add_argument("task")
    p_dry.add_argument("--policy", default="pi05")
    p_dry.add_argument("--scene", default="warehouse")
    p_dry.add_argument("--seed", type=int, default=42)
    p_dry.add_argument("--mode", choices=("offline", "realtime"), default="offline")
    p_dry.add_argument("--output", default="runs/preview")
    p_dry.add_argument("--run", action="store_true", help="execute the previewed command")

    p_cfg = sub.add_parser("check-config", help="preview or run --check-config")
    p_cfg.add_argument("task")
    p_cfg.add_argument("--run", action="store_true", help="execute the previewed command")

    p_smoke = sub.add_parser("smoke-cmd", help="print the 5-step GPU smoke command")
    p_smoke.add_argument("--sha", required=True, help="40-character reviewed commit SHA")
    p_smoke.add_argument("--output", default="outputs/smoke-01")

    args = parser.parse_args(argv)
    if args.cmd == "smoke-cmd":
        return _cmd_smoke(args)

    catalogue = load_catalogue()
    if args.cmd == "list":
        return _cmd_list(catalogue)
    if args.cmd == "show":
        return _cmd_show(args.task, catalogue)
    if args.cmd == "dry-run":
        return _cmd_eval_preview(args, catalogue)
    return _cmd_check_config(args, catalogue)


if __name__ == "__main__":
    raise SystemExit(main())
