"""Export native episode results or print the interleaved keyboard experiment plan."""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import fmean

# Keep the standalone "python app/evaluate.py" entry point usable.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "app"

from .commands import MODES, task_id
from .remote.worker import terminal_report


def plan(seed, rounds, tasks):
    if not tasks or len(set(tasks)) != len(tasks):
        raise ValueError("Choose one or more distinct tasks")
    tasks = [task_id(key) for key in tasks]
    for batch in range(rounds):
        for slot, offset in enumerate((0, 1, 3, 2)):
            for side in range(len(tasks)):
                task_index = (batch + slot + side) % len(tasks)
                mode = MODES[(batch + offset + 2 * task_index) % len(MODES)]
                yield dict(
                    batch=batch + 1, task_id=tasks[task_index], seed=seed + batch, preset=mode
                )


def preview_fields(data):
    params = data.get("encoder_settings")
    if isinstance(params, dict):
        params = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return dict(
        preview=data.get("preview"),
        codec=data.get("codec"),
        encoder=data.get("encoder"),
        encoder_settings=params,
    )


def log_rows(path):
    # Count accepted submissions once, regardless of receipt updates or retries.
    counts = Counter()
    keys = Counter()
    settings = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            run = event["run"]
            if event["event"] == "start":
                settings[run] = preview_fields(event)
            elif event["event"] == "connected":
                settings[run] = preview_fields(event["metadata"])
            elif event["event"] == "submitted":
                counts[run] += 1
                keys[run] += event["record"]["source"] == "keyboard"
            elif event["event"] == "terminal":
                row = event["detail"]["report"]
                if not row.get("episode_id"):
                    raise ValueError(f"{path} contains a legacy report. Use its native result.json")
                if row["episode_id"] != event["episode"]:
                    raise ValueError(f"Unexpected episode in {path}")
                preview = settings.pop(run, preview_fields({}))
                yield dict(row, actions=counts[run], keyboard=keys[run], **preview)


def native_row(path):
    episode = json.loads(path.read_text(encoding="utf-8"))
    eid = episode["episode_id"]
    if not isinstance(eid, str) or not eid or eid in (".", "..") or "/" in eid or "\\" in eid:
        raise ValueError(f"Invalid episode ID in {path}")
    metrics = path.parent / "episodes" / eid / "episode_metrics.json"
    evaluation = json.loads(metrics.read_text(encoding="utf-8")) if metrics.exists() else {}
    row = terminal_report(episode, evaluation)
    history = path.with_name("actions.json")
    counts = dict(actions=None, keyboard=None, **preview_fields({}))
    if history.exists():
        data = json.loads(history.read_text(encoding="utf-8"))
        if data["run"]["episode"] != eid:
            raise ValueError(f"Unexpected episode in {history}")
        actions = data["actions"]
        counts.update(
            actions=len(actions),
            keyboard=sum(a["source"] == "keyboard" for a in actions),
            **preview_fields(data["run"]),
        )
    return dict(row, **counts)


def export(paths):
    seen = set()
    for path in paths:
        rows = log_rows(path) if path.suffix == ".jsonl" else [native_row(path)]
        for row in rows:
            if row["episode_id"] in seen:
                raise ValueError(f"Repeated episode in {path}")
            seen.add(row["episode_id"])
            yield row


def summarize(rows):
    """Keep denominators visible. A missing metric is never a zero measurement."""
    groups = defaultdict(list)
    for row in rows:
        fields = preview_fields(row)
        groups[row["console_task"], row["preset"], tuple(fields.items())].append(row)
    for (task, preset, preview), group in groups.items():
        valid = [row for row in group if row["valid"]]
        scores = [row["score"] for row in valid if row["score"] is not None]
        at = [row["at_score"] for row in valid if row["at_score"] is not None]
        yield {
            "console_task": task,
            "preset": preset,
            **dict(preview),
            "episodes": len(group),
            "valid": len(valid),
            "success_rate": fmean(row["success"] for row in valid) if valid else None,
            "scored": len(scores),
            "mean_score": fmean(scores) if scores else None,
            "at_scored": len(at),
            "mean_at_score": fmean(at) if at else None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="actions.jsonl or env_0/result.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="print a schedule without running it")
    mode.add_argument(
        "--summary",
        action="store_true",
        help="group by task, preset, preview size, codec and encoder settings",
    )
    parser.add_argument("--tasks", nargs="+", help="registered IDs to interleave with --plan")
    parser.add_argument("--seed", type=int, default=100064)
    parser.add_argument("--rounds", type=int, default=15, help="seeds per task and preset")
    args = parser.parse_args()
    if args.plan == bool(args.paths):
        parser.error("choose --plan or one or more results")
    if args.plan != bool(args.tasks):
        parser.error("use --plan and --tasks together")
    if args.rounds <= 0 or not 0 <= args.seed <= 2**31 - args.rounds:
        parser.error("choose a positive round count and a valid seed range")
    try:
        rows = list(plan(args.seed, args.rounds, args.tasks) if args.plan else export(args.paths))
        if args.summary:
            rows = list(summarize(rows))
    except (KeyError, ValueError, TypeError, OSError) as error:
        parser.error(str(error))
    if not rows:
        parser.error("no completed episodes")
    # Error strings may include file paths, so leave them in the original run logs.
    fields = [k for k in rows[0] if k not in ("stop_reason", "infrastructure_error")]
    writer = csv.DictWriter(
        sys.stdout, fieldnames=fields, extrasaction="ignore", lineterminator="\n"
    )
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
