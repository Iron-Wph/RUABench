#!/usr/bin/env python3
"""Build a deterministic pre-review brief for a RUABench pull request or branch.

Computes against ``--base`` (and optional ``--since`` for Round 2+ re-reviews):

1. Concern partition (core, env, task, runner, policy, configs, scripts, tests, docs, ci, skills)
   and ``blind_pass_required`` gating.
2. AST design signals on changed Python files (eager simulator imports, defensive attr probes,
   long functions, deep nesting, monolith files, lock sprawl, bypass kwargs, if-elif dispatch).
3. Untouched-consumer sweep: extracts removed/renamed top-level Python symbols, CLI flags,
   ``RUABENCH_*`` env vars, and YAML keys from the diff and greps outside the changed files.
4. Recent ``main`` history and ``churn_hotspots`` on touched high-risk files.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import _shared_ast  # noqa: E402
import route  # noqa: E402

CONCERN_RULES = (
    ("skills", (".agents/", ".claude/", ".gemini/", "AGENTS.md", "CLAUDE.md")),
    ("ci", (".github/", ".pre-commit-config.yaml", "pyproject.toml")),
    ("docs", ("README.md", "README.zh-CN.md", "CONTRIBUTING.md", "CONTRIBUTING.zh-CN.md", "docs/")),
    ("tests", ("tests/",)),
    ("core", ("ruabench/core/",)),
    ("env", ("ruabench/env/",)),
    ("task", ("ruabench/task/",)),
    ("configs", ("ruabench/configs/",)),
    ("runner", ("ruabench/runner/",)),
    ("policy", ("policy/",)),
    ("scripts", ("scripts/",)),
)
LONG_FUNCTION_LINES = 80
MONOLITH_FILE_LINES = 600
DEEP_NESTING_DEPTH = 5
IF_ELIF_BRANCH_LIMIT = 5
LARGE_DIFF_LINES = 400
CHURN_COMMIT_THRESHOLD = 4
REMOVED_DEF_RE = re.compile(r"^-\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
ADDED_DEF_RE = re.compile(r"^\+\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
REMOVED_FLAG_RE = re.compile(r"""^-.*add_argument\(\s*['"](--[a-z0-9][a-z0-9-]*)['"]""")
ADDED_FLAG_RE = re.compile(r"""^\+.*add_argument\(\s*['"](--[a-z0-9][a-z0-9-]*)['"]""")
ENV_VAR_RE = re.compile(r"\b(RUABENCH_[A-Z0-9_]{3,})\b")
BYPASS_KWARG_PREFIXES = ("ignore_", "skip_", "allow_", "bypass_", "force_")
IGNORED_SYMBOLS = frozenset({"main", "setup", "teardown", "reset", "step", "close", "__init__"})


def classify_concern(path: str) -> str:
    """Map a repository-relative path to a review concern bucket."""
    for label, prefixes in CONCERN_RULES:
        if any(path == p.rstrip("/") or path.startswith(p) for p in prefixes):
            return label
    return "other"


def _diff_numstat(diff_base: str) -> tuple[int, int]:
    added = removed = 0
    out = route.git("diff", "--numstat", diff_base)
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        a, r = parts[0], parts[1]
        if a.isdigit():
            added += int(a)
        if r.isdigit():
            removed += int(r)
    return added, removed


def _extract_removed_identifiers(diff_text: str) -> list[str]:
    removed_defs: set[str] = set()
    added_defs: set[str] = set()
    removed_flags: set[str] = set()
    added_flags: set[str] = set()
    removed_envs: set[str] = set()
    added_envs: set[str] = set()
    for line in diff_text.splitlines():
        if line.startswith("---") or line.startswith("+++"):
            continue
        if m := REMOVED_DEF_RE.match(line):
            name = m.group(1)
            if not name.startswith("_") and name not in IGNORED_SYMBOLS:
                removed_defs.add(name)
        elif m := ADDED_DEF_RE.match(line):
            added_defs.add(m.group(1))
        if m := REMOVED_FLAG_RE.match(line):
            removed_flags.add(m.group(1))
        elif m := ADDED_FLAG_RE.match(line):
            added_flags.add(m.group(1))
        if line.startswith("-"):
            removed_envs.update(ENV_VAR_RE.findall(line))
        elif line.startswith("+"):
            added_envs.update(ENV_VAR_RE.findall(line))
    return sorted(
        (removed_defs - added_defs) | (removed_flags - added_flags) | (removed_envs - added_envs)
    )


def _sweep_untouched_consumers(
    identifiers: list[str],
    changed_paths: set[str],
    root: Path,
) -> dict[str, list[str]]:
    consumers: dict[str, list[str]] = {}
    for ident in identifiers[:40]:
        if ident.startswith("--"):
            args = ["git", "grep", "-l", "-F", ident]
        else:
            args = ["git", "grep", "-l", "-w", ident]
        res = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=15)
        if res.returncode not in (0, 1):
            continue
        hits = [p for p in res.stdout.splitlines() if p not in changed_paths]
        if hits:
            consumers[ident] = hits[:20]
    return consumers


def _max_nesting_depth(node: ast.AST, depth: int = 0) -> int:
    block_nodes = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)
    best = depth
    for child in ast.iter_child_nodes(node):
        next_depth = depth + 1 if isinstance(child, block_nodes) else depth
        best = max(best, _max_nesting_depth(child, next_depth))
    return best


def _elif_chain_length(node: ast.If) -> int:
    length = 1
    current = node
    while len(current.orelse) == 1 and isinstance(current.orelse[0], ast.If):
        length += 1
        current = current.orelse[0]
    return length


def _ast_signals_for_file(path: Path, rel: str) -> list[dict[str, object]]:
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
    except (OSError, SyntaxError):
        return []
    signals: list[dict[str, object]] = []
    total_lines = len(source.splitlines())
    if total_lines >= MONOLITH_FILE_LINES:
        signals.append(
            {"kind": "monolith-file", "path": rel, "line": 1, "detail": f"{total_lines} lines"}
        )
    for lineno, mod in _shared_ast.iter_top_level_heavy_imports(source, rel):
        signals.append({"kind": "eager-sim-import", "path": rel, "line": lineno, "detail": mod})
    for lineno, is_self, snippet in _shared_ast.iter_defensive_attr_probes(source, rel):
        signals.append(
            {
                "kind": "self-attr-probe" if is_self else "attr-probe",
                "path": rel,
                "line": lineno,
                "detail": snippet[:120],
            }
        )
    lock_count = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
            length = node.end_lineno - node.lineno + 1
            if length >= LONG_FUNCTION_LINES:
                signals.append(
                    {
                        "kind": "long-function",
                        "path": rel,
                        "line": node.lineno,
                        "detail": f"{node.name} ({length} lines)",
                    }
                )
            depth = _max_nesting_depth(node)
            if depth >= DEEP_NESTING_DEPTH:
                signals.append(
                    {
                        "kind": "deep-nesting",
                        "path": rel,
                        "line": node.lineno,
                        "detail": f"{node.name} (depth {depth})",
                    }
                )
            for arg in [*node.args.args, *node.args.kwonlyargs]:
                if arg.arg.startswith(BYPASS_KWARG_PREFIXES):
                    signals.append(
                        {
                            "kind": "bypass-kwarg",
                            "path": rel,
                            "line": node.lineno,
                            "detail": f"{node.name}({arg.arg}=...)",
                        }
                    )
        elif isinstance(node, ast.If):
            chain = _elif_chain_length(node)
            if chain >= IF_ELIF_BRANCH_LIMIT:
                signals.append(
                    {
                        "kind": "if-elif-dispatch",
                        "path": rel,
                        "line": node.lineno,
                        "detail": f"{chain} chained branches",
                    }
                )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("Lock", "RLock"):
                lock_count += 1
    if lock_count >= 3:
        signals.append(
            {
                "kind": "lock-sprawl",
                "path": rel,
                "line": 1,
                "detail": f"{lock_count} Lock/RLock calls",
            }
        )
    return signals


def _recent_history_and_churn(
    base: str, paths: list[str], root: Path
) -> tuple[dict[str, list[str]], list[dict[str, object]]]:
    history: dict[str, list[str]] = {}
    churn: list[dict[str, object]] = []
    for rel in paths[:20]:
        res = subprocess.run(
            ["git", "log", "-n", "8", "--oneline", base, "--", rel],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and res.stdout.strip():
            commits = res.stdout.splitlines()
            history[rel] = commits[:3]
            if len(commits) >= CHURN_COMMIT_THRESHOLD:
                churn.append({"path": rel, "recent_commits": len(commits)})
    return history, churn


def _changed_files_since(diff_ref: str) -> list[route.Change]:
    found: dict[str, route.Change] = {}
    for line in route.git("diff", "--name-status", "-M", diff_ref).splitlines():
        status, *paths = line.split("\t")
        old_path = paths[0] if len(paths) > 1 else None
        found[paths[-1]] = route.Change(status[0], paths[-1], old_path)
    for path in route.git("ls-files", "--others", "--exclude-standard").splitlines():
        found[path] = route.Change("A", path)
    return sorted(found.values(), key=lambda c: c.path)


def build_brief(
    base: str,
    *,
    since: str | None = None,
    root: Path | None = None,
) -> dict[str, object]:
    """Compute a structured preflight brief dict for the current checkout."""
    repo = (root or route.REPO_ROOT).resolve()
    diff_ref = since or route.merge_base(base)
    touched = _changed_files_since(diff_ref) if since else route.changes(base)
    changed_paths = {c.path for c in touched}

    by_concern: dict[str, list[str]] = defaultdict(list)
    for change in touched:
        by_concern[classify_concern(change.path)].append(change.path)

    added, removed = _diff_numstat(diff_ref)
    product_paths = [
        c.path
        for c in touched
        if c.status != "D"
        and c.path.endswith(".py")
        and classify_concern(c.path) in ("core", "env", "task", "runner", "policy")
    ]
    diff_text = route.git("diff", "-U0", diff_ref)
    identifiers = _extract_removed_identifiers(diff_text)
    untouched = _sweep_untouched_consumers(identifiers, changed_paths, repo)

    signals: list[dict[str, object]] = []
    for rel in product_paths[:40]:
        full = repo / rel
        if full.is_file():
            signals.extend(_ast_signals_for_file(full, rel))

    high_risk_paths = [
        p for key in ("core", "env", "task", "runner", "ci") for p in by_concern.get(key, ())
    ]
    history, churn = _recent_history_and_churn(base, high_risk_paths, repo)
    blind_pass_required = (added + removed) > LARGE_DIFF_LINES and bool(product_paths)

    return {
        "base": base,
        "diff_ref": diff_ref,
        "file_count": len(touched),
        "lines_added": added,
        "lines_removed": removed,
        "blind_pass_required": blind_pass_required,
        "concerns": dict(sorted(by_concern.items())),
        "removed_or_renamed_identifiers": identifiers,
        "untouched_consumers": untouched,
        "design_signals": signals[:60],
        "churn_hotspots": churn,
        "recent_history": history,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="compare against this ref (default: RUABench main)")
    parser.add_argument("--since", help="optional commit SHA for Round 2+ delta review")
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    args = parser.parse_args(argv)
    base = args.base or route.default_base()
    brief = build_brief(base, since=args.since)

    if args.json:
        print(json.dumps(brief, indent=2))
        return 0

    print(f"# Preflight Brief (base: {brief['base']}, diff_ref: {str(brief['diff_ref'])[:9]})")
    print(
        f"- Files: {brief['file_count']} (+{brief['lines_added']} / -{brief['lines_removed']})"
        f" | blind_pass_required: {brief['blind_pass_required']}"
    )
    print("\n## Concerns")
    for concern, files in brief["concerns"].items():
        print(f"- {concern} ({len(files)}): {', '.join(files[:8])}")
    if brief["untouched_consumers"]:
        print("\n## Untouched consumers")
        for ident, hits in brief["untouched_consumers"].items():
            print(f"- `{ident}`: {', '.join(hits[:10])}")
    if brief["churn_hotspots"]:
        print("\n## Churn hotspots")
        for spot in brief["churn_hotspots"]:
            print(f"- {spot['path']} ({spot['recent_commits']} recent commits)")
    if brief["design_signals"]:
        print("\n## Design signals")
        for sig in brief["design_signals"][:20]:
            print(f"- {sig['kind']} {sig['path']}:{sig['line']}: {sig['detail']}")
    if brief["recent_history"]:
        print("\n## Recent base history")
        for rel, commits in list(brief["recent_history"].items())[:8]:
            print(f"- {rel}: {commits[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
