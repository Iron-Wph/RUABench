#!/usr/bin/env python3
"""Check RUABench task catalogue, configs, defaults refs, ranges, AST classes, and placeholders.

Usage::

    python3 .agents/skills/tasks/check.py             # changed task/config files + catalogue
    python3 .agents/skills/tasks/check.py --ci        # full repo-wide catalogue validation
    python3 .agents/skills/tasks/check.py FILE ...
"""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import route  # noqa: E402

CATALOGUE_REL = "ruabench/task/catalogue.json"
CONFIGS_DIR_REL = "ruabench/configs"
PLACEHOLDER_RE = re.compile(r"/path/to/|\b(?:TODO|TBD|FIXME)\b")
TASK_ID_LINE_RE = re.compile(r"^task_id:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$", re.MULTILINE)

try:
    import yaml  # type: ignore[import-untyped]
except ModuleNotFoundError:  # pragma: no cover - exercised when PyYAML is absent
    yaml = None


def _class_exists_in_file(py_path: Path, class_name: str) -> bool:
    try:
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    except (OSError, SyntaxError):
        return False
    return any(isinstance(node, ast.ClassDef) and node.name == class_name for node in tree.body)


def _load_yaml(path: Path) -> tuple[Any, str | None]:
    if yaml is None:
        return None, None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, str(exc)


def _load_catalogue(root: Path) -> tuple[list[dict[str, Any]] | None, list[route.Finding]]:
    cat_path = root / CATALOGUE_REL
    if not cat_path.is_file():
        return None, [
            route.Finding(
                "critical", CATALOGUE_REL, None, "tasks/catalogue", "catalogue.json is missing"
            )
        ]
    try:
        data = json.loads(cat_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, [
            route.Finding(
                "critical", CATALOGUE_REL, None, "tasks/catalogue", f"invalid JSON: {exc}"
            )
        ]
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        return None, [
            route.Finding(
                "critical",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                "expected a JSON list of task objects",
            )
        ]
    return data, []


def _check_defaults_and_ranges(root: Path, rel: str, doc: dict[str, Any]) -> list[route.Finding]:
    findings: list[route.Finding] = []
    defaults = doc.get("defaults")
    if isinstance(defaults, dict):
        configs_root = root / CONFIGS_DIR_REL
        for key, value in defaults.items():
            # `scene` references external asset bundles staged via RUABENCH_USD_ASSETS.
            if key == "scene" or not isinstance(value, str) or not value.endswith(".yaml"):
                continue
            target = configs_root / value
            if not target.is_file():
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        None,
                        "tasks/defaults-ref",
                        f"defaults.{key} target '{CONFIGS_DIR_REL}/{value}' does not exist",
                    )
                )

    for section_name in ("parameters", "randomization"):
        section = doc.get(section_name)
        if not isinstance(section, dict):
            continue
        for key, value in section.items():
            if (
                "dwell" in key
                and isinstance(value, (int, float))
                and not isinstance(value, bool)
                and value <= 0
            ):
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        None,
                        "tasks/param-range",
                        f"{section_name}.{key} must be positive, got {value!r}",
                    )
                )
            if (
                key.endswith("_range")
                and isinstance(value, list)
                and len(value) == 2
                and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)
                and value[0] > value[1]
            ):
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        None,
                        "tasks/param-range",
                        f"{section_name}.{key} has min > max ({value!r})",
                    )
                )
    return findings


def _check_task_doc(root: Path, path: Path, *, expected_task_id: str) -> list[route.Finding]:
    rel = path.relative_to(root).as_posix()
    findings: list[route.Finding] = []
    if yaml is not None:
        doc, err = _load_yaml(path)
        if err is not None:
            return [route.Finding("critical", rel, None, "tasks/yaml-syntax", err)]
        actual_id = doc.get("task_id") if isinstance(doc, dict) else None
        if isinstance(doc, dict):
            findings.extend(_check_defaults_and_ranges(root, rel, doc))
    else:
        m = TASK_ID_LINE_RE.search(path.read_text(encoding="utf-8"))
        actual_id = m.group(1).strip() if m else None
    if actual_id != expected_task_id:
        findings.append(
            route.Finding(
                "major",
                rel,
                None,
                "tasks/task-config",
                f"expected task_id '{expected_task_id}', found {actual_id!r}",
            )
        )
    return findings


def _check_language_doc(root: Path, path: Path, *, task_id: str) -> list[route.Finding]:
    if yaml is None:
        return []
    rel = path.relative_to(root).as_posix()
    doc, err = _load_yaml(path)
    if err is not None:
        return [route.Finding("critical", rel, None, "tasks/yaml-syntax", err)]
    if not isinstance(doc, dict):
        return [
            route.Finding("major", rel, None, "tasks/language", f"{task_id}: expected YAML mapping")
        ]
    findings: list[route.Finding] = []
    desc = doc.get("description")
    if not isinstance(desc, str) or not desc.strip():
        findings.append(
            route.Finding(
                "major",
                rel,
                None,
                "tasks/language",
                f"{task_id}: 'description' must be a non-empty string",
            )
        )
    instructions = doc.get("instructions")
    if (
        not isinstance(instructions, list)
        or not instructions
        or not all(isinstance(item, str) and item.strip() for item in instructions)
    ):
        findings.append(
            route.Finding(
                "major",
                rel,
                None,
                "tasks/language",
                f"{task_id}: 'instructions' must be a non-empty list of non-empty strings",
            )
        )
    return findings


def _validate_catalogue_entry(
    root: Path,
    row: dict[str, Any],
    task_ids: set[str],
    *,
    check_yaml: bool,
) -> list[route.Finding]:
    findings: list[route.Finding] = []
    task_id = row.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        return [
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                f"entry missing non-empty task_id: {row!r}",
            )
        ]

    config_rel = row.get("config")
    if not isinstance(config_rel, str) or not config_rel.strip():
        findings.append(
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                f"{task_id}: missing non-empty 'config' path",
            )
        )
    else:
        config_path = root / "ruabench" / "task" / config_rel
        if not config_path.is_file():
            findings.append(
                route.Finding(
                    "major",
                    f"ruabench/task/{config_rel}",
                    None,
                    "tasks/catalogue",
                    f"{task_id}: task config does not exist",
                )
            )
        else:
            lang_path = config_path.with_name("language.yaml")
            if not lang_path.is_file():
                findings.append(
                    route.Finding(
                        "major",
                        lang_path.relative_to(root).as_posix(),
                        None,
                        "tasks/catalogue",
                        f"{task_id}: missing sibling language.yaml",
                    )
                )
            elif check_yaml:
                findings.extend(_check_language_doc(root, lang_path, task_id=task_id))
            if check_yaml:
                findings.extend(_check_task_doc(root, config_path, expected_task_id=task_id))

    cls_spec = row.get("class")
    if not isinstance(cls_spec, str) or ":" not in cls_spec:
        findings.append(
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                f"{task_id}: 'class' must be formatted as 'module.path:ClassName'",
            )
        )
    else:
        mod, cls_name = cls_spec.split(":", 1)
        py_path = root / (mod.replace(".", "/") + ".py")
        if not py_path.is_file():
            findings.append(
                route.Finding(
                    "major",
                    CATALOGUE_REL,
                    None,
                    "tasks/catalogue",
                    f"{task_id}: class module not found ({py_path.relative_to(root).as_posix()})",
                )
            )
        elif not _class_exists_in_file(py_path, cls_name):
            findings.append(
                route.Finding(
                    "major",
                    py_path.relative_to(root).as_posix(),
                    None,
                    "tasks/catalogue",
                    f"{task_id}: class '{cls_name}' not defined at module scope",
                )
            )

    source_id = row.get("source_task_id")
    if source_id is not None and source_id not in task_ids:
        findings.append(
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/source-task",
                f"{task_id}: source_task_id '{source_id}' not found in catalogue.json",
            )
        )
    return findings


def check_catalogue(
    root: Path | None = None,
    *,
    check_all_yamls: bool = False,
) -> tuple[list[route.Finding], dict[str, str]]:
    """Validate ``ruabench/task/catalogue.json`` and return ``(findings, config_to_task_id)``."""
    base = (root or route.REPO_ROOT).resolve()
    data, load_findings = _load_catalogue(base)
    if data is None:
        return load_findings, {}

    findings: list[route.Finding] = []
    numbers: list[int] = []
    task_ids: set[str] = set()
    duplicate_ids: set[str] = set()
    config_to_task_id: dict[str, str] = {}

    for row in data:
        num = row.get("number")
        if isinstance(num, int) and not isinstance(num, bool):
            numbers.append(num)
        else:
            findings.append(
                route.Finding(
                    "major",
                    CATALOGUE_REL,
                    None,
                    "tasks/catalogue",
                    f"entry missing integer 'number': {row!r}",
                )
            )
        tid = row.get("task_id")
        if isinstance(tid, str) and tid.strip():
            if tid in task_ids:
                duplicate_ids.add(tid)
            task_ids.add(tid)
            cfg = row.get("config")
            if isinstance(cfg, str) and cfg.strip():
                config_to_task_id[f"ruabench/task/{cfg}"] = tid

    if len(set(numbers)) != len(numbers):
        findings.append(
            route.Finding("major", CATALOGUE_REL, None, "tasks/catalogue", "duplicate task number")
        )
    elif numbers and sorted(numbers) != list(range(1, len(data) + 1)):
        findings.append(
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                f"task numbers must be contiguous 1..{len(data)}",
            )
        )
    for tid in sorted(duplicate_ids):
        findings.append(
            route.Finding(
                "major",
                CATALOGUE_REL,
                None,
                "tasks/catalogue",
                f"duplicate task_id '{tid}'",
            )
        )

    for row in data:
        findings.extend(_validate_catalogue_entry(base, row, task_ids, check_yaml=check_all_yamls))
    return findings, config_to_task_id


def check_changed_yamls(
    selection: route.Selection,
    config_to_task_id: dict[str, str],
    root: Path | None = None,
) -> list[route.Finding]:
    """Validate changed YAML files for syntax, task/language contracts, and placeholders."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    skipped_yaml = False
    for change in selection.changes:
        if change.status == "D" or not change.path.endswith((".yaml", ".yml")):
            continue
        path = base / change.path
        if not path.is_file():
            continue
        if yaml is None and not skipped_yaml:
            print("skipped: PyYAML not installed (full YAML syntax and language parsing skipped)")
            skipped_yaml = True
        if yaml is not None:
            _doc, err = _load_yaml(path)
            if err is not None:
                findings.append(
                    route.Finding("critical", change.path, None, "tasks/yaml-syntax", err)
                )
                continue
        if change.path in config_to_task_id:
            findings.extend(
                _check_task_doc(base, path, expected_task_id=config_to_task_id[change.path])
            )
        elif path.name == "language.yaml":
            task_yaml = path.with_name("task.yaml")
            rel_task = task_yaml.relative_to(base).as_posix()
            tid = config_to_task_id.get(rel_task, path.parent.name)
            findings.extend(_check_language_doc(base, path, task_id=tid))

        allowed = selection.lines(change)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if allowed is not None and lineno not in allowed:
                continue
            if PLACEHOLDER_RE.search(line):
                findings.append(
                    route.Finding(
                        "major",
                        change.path,
                        lineno,
                        "tasks/placeholder",
                        "placeholder (/path/to/ or TODO/TBD/FIXME) in task or config YAML",
                    )
                )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = route.check_parser("Check RUABench tasks, catalogue, and configs.")
    args = parser.parse_args(argv)
    findings: list[route.Finding] = []

    if args.ci:
        if yaml is None:
            print("skipped: PyYAML not installed (full YAML syntax and language parsing skipped)")
        cat_findings, _ = check_catalogue(check_all_yamls=True)
        findings.extend(cat_findings)
        return route.report("tasks", findings)

    selection = route.select("tasks", args)
    if not selection.changes:
        return route.report("tasks", [])

    cat_findings, config_to_task_id = check_catalogue(check_all_yamls=False)
    findings.extend(cat_findings)
    findings.extend(check_changed_yamls(selection, config_to_task_id))
    return route.report("tasks", findings)


if __name__ == "__main__":
    raise SystemExit(main())
