"""Shared stdlib AST helpers for RUABench code, runtime, and PR-review skills."""

from __future__ import annotations

import ast
import sys

sys.dont_write_bytecode = True

HEAVY_SIM_MODULES = frozenset({"isaacsim", "omni", "pxr", "isaaclab", "curobo", "warp", "carb"})
NAMESPACE_TARGET_NAMES = frozenset({"args", "ns", "namespace", "parsed_args"})
_ALLOWED_PRIVATE_BASES = frozenset({"self", "cls", "_", "sys"})
_PATH_READ_METHODS = frozenset({"read_text", "read_bytes", "open", "exists", "is_file", "is_dir"})


def _overlaps_lines(node: ast.AST, allowed_lines: frozenset[int] | None) -> bool:
    if allowed_lines is None:
        return True
    start = getattr(node, "lineno", None)
    if start is None:
        return False
    end = getattr(node, "end_lineno", start) or start
    return any(line in allowed_lines for line in range(start, end + 1))


def _snippet(source: str, node: ast.AST, fallback: str) -> str:
    return " ".join((ast.get_source_segment(source, node) or fallback).split())[:120]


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
        if not (is_hasattr or is_getattr_default) or not _overlaps_lines(node, allowed_lines):
            continue
        target = node.args[0]
        if (
            is_getattr_default
            and isinstance(target, ast.Name)
            and target.id in NAMESPACE_TARGET_NAMES
        ):
            continue
        is_self = isinstance(target, ast.Name) and target.id == "self"
        probes.append((node.lineno, is_self, _snippet(source, node, node.func.id)))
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


def iter_frame_hacks(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for ``sys._getframe``, ``inspect.currentframe``, or ``stack``."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if not _overlaps_lines(node, allowed_lines):
            continue
        owner = node.func.value
        attr = node.func.attr
        if isinstance(owner, ast.Name) and (
            (owner.id == "sys" and attr == "_getframe")
            or (owner.id == "inspect" and attr in ("currentframe", "stack"))
        ):
            hits.append((node.lineno, _snippet(source, node, f"{owner.id}.{attr}")))
    return hits


def iter_path_layout_hacks(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, detail)`` for brittle repo-layout or ``PYTHONPATH`` heuristics."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not _overlaps_lines(node, allowed_lines):
            continue
        # Deep Path(__file__)...parents[N] (N >= 3) breaks when installed as a wheel.
        if (
            isinstance(node, ast.Subscript)
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "parents"
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)
            and node.slice.value >= 3
            and "__file__" in _snippet(source, node.value, "")
        ):
            hits.append((node.lineno, _snippet(source, node, "parents[N]")))
        # Nested dirname(dirname(...)) on __file__.
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "dirname"
            and node.args
            and isinstance(node.args[0], ast.Call)
            and isinstance(node.args[0].func, ast.Attribute)
            and node.args[0].func.attr == "dirname"
            and "__file__" in _snippet(source, node.args[0], "")
        ):
            hits.append((node.lineno, _snippet(source, node, "nested dirname")))
        # Mutating os.environ["PYTHONPATH"].
        elif isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Subscript)
            and isinstance(t.slice, ast.Constant)
            and t.slice.value == "PYTHONPATH"
            for t in node.targets
        ):
            hits.append((node.lineno, _snippet(source, node, "PYTHONPATH mutation")))
        elif isinstance(node, ast.Compare) and any(
            isinstance(c, ast.Constant) and c.value == "site-packages"
            for c in [node.left, *node.comparators]
        ):
            hits.append((node.lineno, _snippet(source, node, "site-packages check")))
    return hits


def iter_string_type_sniffs(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for ``type(x).__name__``/``__module__`` string checks."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare) or not _overlaps_lines(node, allowed_lines):
            continue
        operands = [node.left, *node.comparators]
        has_type_attr = any(
            isinstance(op, ast.Attribute)
            and op.attr in ("__name__", "__module__")
            and isinstance(op.value, ast.Call)
            and isinstance(op.value.func, ast.Name)
            and op.value.func.id == "type"
            for op in operands
        )
        has_str = any(isinstance(op, ast.Constant) and isinstance(op.value, str) for op in operands)
        if has_type_attr and has_str:
            hits.append((node.lineno, _snippet(source, node, "type(x).__name__")))
    return hits


def iter_signature_sniffs(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for ``inspect.signature(...)`` calls."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if not _overlaps_lines(node, allowed_lines):
            continue
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "inspect"
            and node.func.attr == "signature"
        ):
            hits.append((node.lineno, _snippet(source, node, "inspect.signature")))
    return hits


def iter_cross_private_access(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for reading another object's single-underscore attribute."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or not _overlaps_lines(node, allowed_lines):
            continue
        attr = node.attr
        if not attr.startswith("_") or attr.startswith("__"):
            continue
        value = node.value
        if isinstance(value, ast.Name) and (
            value.id in _ALLOWED_PRIVATE_BASES or value.id.startswith("_")
        ):
            continue
        if (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Name)
            and value.func.id == "super"
        ):
            continue
        # Module-level imports (e.g. ctypes._fields or pathlib) are excluded when uppercase or dunder.
        if not isinstance(value, ast.Name):
            continue
        hits.append((node.lineno, _snippet(source, node, f"{value.id}.{attr}")))
    return hits


def iter_bare_or_silent_excepts(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, reason)`` for bare ``except:`` or ``except Exception: pass`` handlers."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler) or not _overlaps_lines(node, allowed_lines):
            continue
        if node.type is None:
            hits.append((node.lineno, "bare except: catches SystemExit and KeyboardInterrupt"))
        elif (
            isinstance(node.type, ast.Name)
            and node.type.id == "Exception"
            and len(node.body) == 1
            and isinstance(node.body[0], (ast.Pass, ast.Continue))
        ):
            hits.append((node.lineno, "silent 'except Exception: pass/continue' hides failures"))
    return hits


def iter_subprocess_without_timeout(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for ``subprocess.run(...)`` calls without ``timeout=``."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if not _overlaps_lines(node, allowed_lines):
            continue
        if (
            isinstance(node.func.value, ast.Name)
            and node.func.value.id == "subprocess"
            and node.func.attr in ("run", "check_output", "check_call")
            and not any(kw.arg == "timeout" for kw in node.keywords)
        ):
            hits.append((node.lineno, _snippet(source, node, f"subprocess.{node.func.attr}")))
    return hits


def iter_relative_cwd_reads_in_test(
    source: str,
    filename: str = "<string>",
    *,
    allowed_lines: frozenset[int] | None = None,
) -> list[tuple[int, str]]:
    """Return ``(lineno, snippet)`` for ``Path('rel/...').read_text()`` calls fragile under cwd."""
    try:
        tree = ast.parse(source, filename=filename)
    except SyntaxError:
        return []
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr not in _PATH_READ_METHODS or not _overlaps_lines(node, allowed_lines):
            continue
        base = node.func.value
        if (
            isinstance(base, ast.Call)
            and isinstance(base.func, ast.Name)
            and base.func.id == "Path"
            and len(base.args) == 1
            and isinstance(base.args[0], ast.Constant)
            and isinstance(base.args[0].value, str)
            and not base.args[0].value.startswith("/")
        ):
            hits.append((node.lineno, _snippet(source, node, f"Path({base.args[0].value!r})")))
    return hits
