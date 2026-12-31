#!/usr/bin/env python3
"""Validate RUABench review-pr golden_bugs.json catalog schema and invariants."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.dont_write_bytecode = True

DEFAULT_CATALOG = Path(__file__).with_name("golden_bugs.json")
ALLOWED_CATEGORIES = frozenset(
    {"correctness", "design", "reuse", "tests", "docs", "docs-style", "style"}
)
REQUIRED_FIELDS = ("id", "pr", "category", "failure_class", "title", "paths", "detection_hint")


def validate_catalog(path: Path = DEFAULT_CATALOG) -> list[str]:
    """Return error strings for any schema or cap violation in ``golden_bugs.json``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"failed to load {path}: {exc}"]
    if not isinstance(data, dict):
        return ["catalog root must be a JSON object"]

    errors: list[str] = []
    if data.get("schema_version") != 1:
        errors.append(f"unsupported schema_version: {data.get('schema_version')!r}")
    max_cases = data.get("max_cases", 0)
    max_per_class = data.get("max_per_class", 0)
    cases = data.get("cases")
    if not isinstance(cases, list):
        return ["'cases' must be a list"]
    if isinstance(max_cases, int) and max_cases > 0 and len(cases) > max_cases:
        errors.append(f"case count {len(cases)} exceeds max_cases ({max_cases})")

    seen_ids: set[str] = set()
    class_counts: Counter[str] = Counter()
    for idx, case in enumerate(cases, start=1):
        if not isinstance(case, dict):
            errors.append(f"cases[{idx}] must be an object")
            continue
        for field in REQUIRED_FIELDS:
            if field not in case or not case[field]:
                errors.append(f"cases[{idx}] missing non-empty '{field}'")
        cid = case.get("id")
        if isinstance(cid, str):
            if cid in seen_ids:
                errors.append(f"duplicate case id '{cid}'")
            seen_ids.add(cid)
        cat = case.get("category")
        if cat not in ALLOWED_CATEGORIES:
            errors.append(f"cases[{idx}] invalid category {cat!r}")
        if not isinstance(case.get("pr"), int) or isinstance(case.get("pr"), bool):
            errors.append(f"cases[{idx}] 'pr' must be an integer")
        paths = case.get("paths")
        if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths):
            errors.append(f"cases[{idx}] 'paths' must be a non-empty list of strings")
        fclass = case.get("failure_class")
        if isinstance(fclass, str):
            class_counts[fclass] += 1

    if isinstance(max_per_class, int) and max_per_class > 0:
        for fclass, count in sorted(class_counts.items()):
            if count > max_per_class:
                errors.append(
                    f"failure_class '{fclass}' has {count} cases (max_per_class={max_per_class})"
                )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cmd", choices=("validate",), help="validate golden_bugs.json")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    args = parser.parse_args(argv)
    errors = validate_catalog(args.catalog)
    if errors:
        for err in errors:
            print(f"[E] {err}")
        print(f"summary: {len(errors)} error(s)")
        return 1
    data = json.loads(args.catalog.read_text(encoding="utf-8"))
    print(f"summary: {len(data['cases'])} case(s) valid, 0 error(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
