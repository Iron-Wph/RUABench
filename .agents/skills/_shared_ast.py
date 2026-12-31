"""Shared stdlib AST helpers for RUABench code and PR-review skills."""

from __future__ import annotations

import ast
import sys

sys.dont_write_bytecode = True

HEAVY_SIM_MODULES = frozenset({"isaacsim", "omni", "pxr", "isaaclab", "curobo", "warp", "carb"})
NAMESPACE_TARGET_NAMES = frozenset({"args", "ns", "namespace", "parsed_args"})


def iter_defensive_attr_probes(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, bool, str]]:
    """Return ``(lineno, is_self_probe, snippet)`` for ``hasattr`` or 3-arg ``getattr`` calls."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    probes: list[tuple[int, bool, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
            continue
        is_hasattr = node.func.id == "hasattr" and len(node.args) >= 2
        is_getattr_default = node.func.id == "getattr" and len(node.args) >= 3
        if not (is_hasattr or is_getattr_default):
            continue
        end_lineno = node.end_lineno or node.lineno
        if allowed_lines is not None and not any(
            line in allowed_lines for line in range(node.lineno, end_lineno + 1)
        ):
            continue
        target = node.args[0]
        if (
            is_getattr_default
            and isinstance(target, ast.Name)
            and target.id in NAMESPACE_TARGET_NAMES
        ):
            continue
        snippet = " ".join((ast.get_source_segment(source, node) or node.func.id).split())
        is_self = isinstance(target, ast.Name) and target.id == "self"
        probes.append((node.lineno, is_self, snippet))
    return probes


def iter_top_level_heavy_imports(
    source: str,
    filename: str = "<string>",
    *,
    modules: frozenset[str] = HEAVY_SIM_MODULES,
) -> list[tuple[int, str]]:
    """Return ``(lineno, top_level_module)`` for eager simulator imports at module scope."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top in modules:
                    hits.append((node.lineno, top))
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            top = node.module.split(".", 1)[0]
            if top in modules:
                hits.append((node.lineno, top))
    return hits


def _is_main_guard(node: ast.If) -> bool:
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.ops) != 1:
        return False
    if not isinstance(test.ops[0], ast.Eq) or len(test.comparators) != 1:
        return False
    left, right = test.left, test.comparators[0]
    return (
        isinstance(left, ast.Name)
        and left.id == "__name__"
        and isinstance(right, ast.Constant)
        and right.value == "__main__"
    ) or (
        isinstance(right, ast.Name)
        and right.id == "__name__"
        and isinstance(left, ast.Constant)
        and left.value == "__main__"
    )


def _walk_non_main(nodes: list[ast.stmt]):
    for stmt in nodes:
        if isinstance(stmt, ast.If) and _is_main_guard(stmt):
            yield from _walk_non_main(stmt.orelse)
            continue
        yield stmt
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.stmt):
                yield from _walk_non_main([child])
            else:
                yield from _walk_non_main_expr(child)


def _walk_non_main_expr(node: ast.AST):
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _walk_non_main_expr(child)


def iter_runtime_prints(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[int]:
    """Return line numbers of ``print(...)`` calls outside ``if __name__ == '__main__':``."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    lines: list[int] = []
    source_lines = source.splitlines()
    for node in _walk_non_main(tree.body):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        ):
            continue
        lineno = node.lineno
        if allowed_lines is not None and lineno not in allowed_lines:
            continue
        if 1 <= lineno <= len(source_lines) and "noqa: T201" in source_lines[lineno - 1]:
            continue
        lines.append(lineno)
    return sorted(set(lines))
