#!/usr/bin/env python3
"""Check RUABench env, runner, and policy modules for error handling, timeouts, and lazy imports.

Usage::

    python3 .agents/skills/runtime/check.py             # changed runtime/policy files
    python3 .agents/skills/runtime/check.py --ci        # repo-wide lazy-import gate
    python3 .agents/skills/runtime/check.py FILE ...
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import _shared_ast  # noqa: E402
import route  # noqa: E402

RUNTIME_ROOTS = ("ruabench/env", "ruabench/runner", "policy")
RUNTIME_PREFIXES = tuple(f"{p}/" for p in RUNTIME_ROOTS)


def check_lazy_imports(
    paths: list[str] | None = None,
    root: Path | None = None,
) -> list[route.Finding]:
    """Check runtime/policy files for eager top-level simulator imports."""
    base = (root or route.REPO_ROOT).resolve()
    if paths is None:
        targets = [
            p.relative_to(base).as_posix()
            for r in RUNTIME_ROOTS
            if (base / r).is_dir()
            for p in sorted((base / r).rglob("*.py"))
            if "__pycache__" not in p.parts
        ]
    else:
        targets = [
            p
            for p in paths
            if p.endswith(".py") and p.startswith(RUNTIME_PREFIXES) and (base / p).is_file()
        ]
    findings: list[route.Finding] = []
    for rel in targets:
        if not route.session_once(f"lazy-file:{base}:{rel}"):
            continue
        source = (base / rel).read_text(encoding="utf-8")
        for lineno, mod in _shared_ast.iter_top_level_heavy_imports(source, rel):
            findings.append(
                route.Finding(
                    "major",
                    rel,
                    lineno,
                    "runtime/lazy-import",
                    f"top-level import of optional simulator package '{mod}'; import lazily",
                )
            )
    return findings


def check_runtime_hygiene(
    selection: route.Selection,
    root: Path | None = None,
) -> list[route.Finding]:
    """Flag added bare/silent except handlers and subprocess calls lacking timeout=."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    for change in selection.changes:
        if (
            change.status == "D"
            or not change.path.endswith(".py")
            or not change.path.startswith(RUNTIME_PREFIXES)
        ):
            continue
        path = base / change.path
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        allowed = selection.lines(change)
        for lineno, reason in _shared_ast.iter_bare_or_silent_excepts(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding("major", change.path, lineno, "runtime/no-bare-except", reason)
            )
        for lineno, snippet in _shared_ast.iter_subprocess_without_timeout(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "minor",
                    change.path,
                    lineno,
                    "runtime/subprocess-timeout",
                    f"`{snippet}` has no timeout=; add an explicit timeout to prevent hangs",
                )
            )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = route.check_parser("Check RUABench env, runner, and policy modules.")
    args = parser.parse_args(argv)
    if args.ci:
        return route.report("runtime", check_lazy_imports(paths=None))

    selection = route.select("runtime", args)
    if not selection.changes:
        return route.report("runtime", [])
    live_paths = [c.path for c in selection.changes if c.status != "D"]
    findings: list[route.Finding] = []
    findings.extend(check_lazy_imports(paths=live_paths))
    findings.extend(check_runtime_hygiene(selection))
    return route.report("runtime", findings)


if __name__ == "__main__":
    raise SystemExit(main())
