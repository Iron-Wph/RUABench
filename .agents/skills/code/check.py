#!/usr/bin/env python3
"""Check RUABench code: Ruff, __init__.py, package-data, lazy imports, AST guards, shell syntax.

Usage::

    python3 .agents/skills/code/check.py              # read-only checks on changed files
    python3 .agents/skills/code/check.py --fix        # auto-fix via pre-commit or ruff
    python3 .agents/skills/code/check.py --ci         # repo-wide static checks
    python3 .agents/skills/code/check.py FILE ...

Default mode is strictly read-only. Pass ``--fix`` only when you want
``pre-commit`` or ``ruff --fix`` to rewrite files in place.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import _shared_ast  # noqa: E402
import route  # noqa: E402

PACKAGE_ROOTS = ("ruabench", "policy")
PACKAGE_PREFIXES = tuple(f"{pkg}/" for pkg in PACKAGE_ROOTS)
DATA_SUFFIXES = frozenset({".yaml", ".yml", ".json", ".cpp", ".sh"})
PRINT_EXEMPT_FILES = frozenset(
    {
        "ruabench/runner/cli.py",
        "ruabench/runner/__main__.py",
    }
)


def _run_ruff_readonly(paths: list[str]) -> list[route.Finding]:
    py_paths = [p for p in paths if p.endswith(".py") and (route.REPO_ROOT / p).is_file()]
    if not py_paths:
        return []
    if not shutil.which("ruff"):
        print("skipped: ruff not installed (run with uvx ruff@0.17.8 or install ruff)")
        return []
    findings: list[route.Finding] = []
    check_res = subprocess.run(
        ["ruff", "check", *py_paths],
        cwd=route.REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if check_res.returncode != 0:
        print(check_res.stdout + check_res.stderr)
        findings.append(
            route.Finding(
                "major",
                "pyproject.toml",
                None,
                "code/pre-commit",
                "ruff check failed on changed Python files (output above)",
            )
        )
    fmt_res = subprocess.run(
        ["ruff", "format", "--check", *py_paths],
        cwd=route.REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if fmt_res.returncode != 0:
        print(fmt_res.stdout + fmt_res.stderr)
        findings.append(
            route.Finding(
                "major",
                "pyproject.toml",
                None,
                "code/pre-commit",
                "ruff format --check failed on changed Python files (output above)",
            )
        )
    return findings


def _run_fix_tools(paths: list[str]) -> list[route.Finding]:
    existing = [p for p in paths if (route.REPO_ROOT / p).is_file()]
    if not existing:
        return []
    if shutil.which("pre-commit"):
        result = subprocess.run(
            ["pre-commit", "run", "--files", *existing],
            cwd=route.REPO_ROOT,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            return []
        print(result.stdout + result.stderr)
        return [
            route.Finding(
                "major",
                ".pre-commit-config.yaml",
                None,
                "code/pre-commit",
                "pre-commit failed on changed files (output above)",
            )
        ]
    py_paths = [p for p in existing if p.endswith(".py")]
    if not py_paths:
        return []
    if not shutil.which("ruff"):
        print("skipped: pre-commit and ruff not installed")
        return []
    findings: list[route.Finding] = []
    check_res = subprocess.run(
        ["ruff", "check", "--fix", *py_paths],
        cwd=route.REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if check_res.returncode != 0:
        print(check_res.stdout + check_res.stderr)
        findings.append(
            route.Finding(
                "major",
                "pyproject.toml",
                None,
                "code/pre-commit",
                "ruff check --fix failed on changed Python files (output above)",
            )
        )
    fmt_res = subprocess.run(
        ["ruff", "format", *py_paths],
        cwd=route.REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if fmt_res.returncode != 0:
        print(fmt_res.stdout + fmt_res.stderr)
        findings.append(
            route.Finding(
                "major",
                "pyproject.toml",
                None,
                "code/pre-commit",
                "ruff format failed on changed Python files (output above)",
            )
        )
    return findings


def check_init(root: Path | None = None) -> list[route.Finding]:
    """Every directory with Python files under ruabench/ or policy/ needs __init__.py."""
    base = (root or route.REPO_ROOT).resolve()
    if not route.session_once(f"code-init:{base}"):
        return []
    findings: list[route.Finding] = []
    for pkg in PACKAGE_ROOTS:
        pkg_dir = base / pkg
        if not pkg_dir.is_dir():
            continue
        for directory in sorted([pkg_dir, *(p for p in pkg_dir.rglob("*") if p.is_dir())]):
            if "__pycache__" in directory.parts:
                continue
            if any(directory.glob("*.py")) and not (directory / "__init__.py").is_file():
                rel_dir = directory.relative_to(base).as_posix()
                findings.append(
                    route.Finding(
                        "major",
                        rel_dir,
                        None,
                        "code/init",
                        "contains Python files but no __init__.py",
                    )
                )
    return findings


def check_package_data(
    root: Path | None = None,
    *,
    only_paths: frozenset[str] | None = None,
) -> list[route.Finding]:
    """Ensure shipped data files under ruabench/ and policy/ match setuptools package-data."""
    base = (root or route.REPO_ROOT).resolve()
    pyproject_path = base / "pyproject.toml"
    if not pyproject_path.is_file():
        return []
    if only_paths is None and not route.session_once(f"code-pkgdata:{base}"):
        return []
    try:
        pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return [route.Finding("critical", "pyproject.toml", None, "code/package-data", str(exc))]
    pkg_data = pyproject.get("tool", {}).get("setuptools", {}).get("package-data", {})
    covered: set[str] = set()
    for pkg, globs in pkg_data.items():
        pkg_dir = base / pkg.replace(".", "/")
        if not pkg_dir.is_dir():
            continue
        for pattern in globs:
            for matched in pkg_dir.glob(pattern):
                if matched.is_file():
                    covered.add(matched.relative_to(base).as_posix())

    findings: list[route.Finding] = []
    for pkg in PACKAGE_ROOTS:
        pkg_dir = base / pkg
        if not pkg_dir.is_dir():
            continue
        for candidate in sorted(pkg_dir.rglob("*")):
            if not candidate.is_file() or candidate.suffix not in DATA_SUFFIXES:
                continue
            if "__pycache__" in candidate.parts:
                continue
            rel = candidate.relative_to(base).as_posix()
            if only_paths is not None and rel not in only_paths:
                continue
            if rel not in covered:
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        None,
                        "code/package-data",
                        "not covered by [tool.setuptools.package-data] in pyproject.toml",
                    )
                )
    return findings


def check_lazy_imports(
    paths: list[str] | None = None,
    root: Path | None = None,
) -> list[route.Finding]:
    """Reject module top-level heavy simulator imports under ruabench/ and policy/."""
    base = (root or route.REPO_ROOT).resolve()
    if paths is None:
        if not route.session_once(f"code-lazy:{base}"):
            return []
        targets = [
            p.relative_to(base).as_posix()
            for pkg in PACKAGE_ROOTS
            if (base / pkg).is_dir()
            for p in sorted((base / pkg).rglob("*.py"))
            if "__pycache__" not in p.parts
        ]
    else:
        targets = [
            p
            for p in paths
            if p.endswith(".py") and p.startswith(PACKAGE_PREFIXES) and (base / p).is_file()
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
                    "code/lazy-import",
                    f"top-level import of optional simulator package '{mod}'; "
                    "import lazily inside the function or branch that uses it",
                )
            )
    return findings


def check_ast_hygiene(
    selection: route.Selection,
    root: Path | None = None,
) -> list[route.Finding]:
    """Run diff-scoped AST rules on changed Python files under ruabench/, policy/, and tests/."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    for change in selection.changes:
        if change.status == "D" or not change.path.endswith(".py"):
            continue
        path = base / change.path
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        allowed = selection.lines(change)

        if change.path.startswith("tests/"):
            for lineno, snippet in _shared_ast.iter_relative_cwd_reads_in_test(
                source, change.path, allowed_lines=allowed
            ):
                findings.append(
                    route.Finding(
                        "minor",
                        change.path,
                        lineno,
                        "code/cwd-in-test",
                        f"relative path read `{snippet}` breaks when test_distribution.sh runs "
                        "pytest from a temp dir; resolve from Path(__file__).resolve()",
                    )
                )
            continue

        if not change.path.startswith(PACKAGE_PREFIXES):
            continue

        for lineno, is_self, snippet in _shared_ast.iter_defensive_attr_probes(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "major" if is_self else "minor",
                    change.path,
                    lineno,
                    "code/defensive-attr-probe",
                    (
                        f"defensive `{snippet}` probes `self`; initialize the attribute in "
                        "`__init__` and access it directly"
                        if is_self
                        else f"added `{snippet}`; access RUABench objects directly (keep only "
                        "for optional external or runtime-version APIs)"
                    ),
                )
            )
        for lineno, snippet in _shared_ast.iter_frame_hacks(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "major",
                    change.path,
                    lineno,
                    "code/frame-hack",
                    f"call-frame inspection `{snippet}` couples runtime logic to caller layout",
                )
            )
        for lineno, snippet in _shared_ast.iter_path_layout_hacks(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "major",
                    change.path,
                    lineno,
                    "code/path-layout-hack",
                    f"repo-layout heuristic `{snippet}` breaks wheel/sdist installs",
                )
            )
        for lineno, snippet in _shared_ast.iter_string_type_sniffs(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "minor",
                    change.path,
                    lineno,
                    "code/string-type-sniff",
                    f"string type comparison `{snippet}`; use isinstance or polymorphism",
                )
            )
        for lineno, snippet in _shared_ast.iter_signature_sniffs(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "minor",
                    change.path,
                    lineno,
                    "code/signature-sniff",
                    f"signature sniffing `{snippet}`; prefer an explicit interface or keyword arg",
                )
            )
        for lineno, snippet in _shared_ast.iter_cross_private_access(
            source, change.path, allowed_lines=allowed
        ):
            findings.append(
                route.Finding(
                    "minor",
                    change.path,
                    lineno,
                    "code/cross-private-access",
                    f"cross-object private access `{snippet}`; expose a public method or property",
                )
            )
        if change.path not in PRINT_EXEMPT_FILES:
            for lineno in _shared_ast.iter_runtime_prints(
                source, change.path, allowed_lines=allowed
            ):
                findings.append(
                    route.Finding(
                        "major",
                        change.path,
                        lineno,
                        "code/no-print",
                        "added print() in runtime code; use logging or CLI output "
                        "(or '# noqa: T201' when printing is intentional)",
                    )
                )
    return findings


def check_shell_syntax(paths: list[str], root: Path | None = None) -> list[route.Finding]:
    """Validate changed shell scripts with ``bash -n``."""
    base = (root or route.REPO_ROOT).resolve()
    sh_paths = [p for p in paths if p.endswith(".sh") and (base / p).is_file()]
    if not sh_paths:
        return []
    if not shutil.which("bash"):
        print("skipped: bash not installed")
        return []
    findings: list[route.Finding] = []
    for rel in sh_paths:
        res = subprocess.run(["bash", "-n", rel], cwd=base, capture_output=True, text=True)
        if res.returncode != 0:
            lines = (res.stderr.strip() or res.stdout.strip()).splitlines()
            findings.append(
                route.Finding(
                    "critical",
                    rel,
                    None,
                    "code/shell-syntax",
                    lines[0] if lines else "bash -n failed",
                )
            )
    return findings


def check_public_content(root: Path | None = None) -> list[route.Finding]:
    """Run ``.github/scripts/check_public_content.py`` when present in the checkout."""
    base = (root or route.REPO_ROOT).resolve()
    script = base / ".github" / "scripts" / "check_public_content.py"
    if not script.is_file() or not route.session_once(f"code-public:{base}"):
        return []
    res = subprocess.run([sys.executable, str(script)], cwd=base, capture_output=True, text=True)
    if res.returncode == 0:
        return []
    detail = (res.stderr.strip() or res.stdout.strip())[:300]
    return [
        route.Finding(
            "major",
            ".github/scripts/check_public_content.py",
            None,
            "code/public-content",
            detail or "public content check failed",
        )
    ]


def main(argv: list[str] | None = None) -> int:
    parser = route.check_parser("Check RUABench code changes.")
    parser.add_argument(
        "--fix",
        action="store_true",
        help="run auto-fixing pre-commit (or ruff --fix + format) instead of read-only checks",
    )
    args = parser.parse_args(argv)
    findings: list[route.Finding] = []

    if args.ci:
        findings.extend(check_init())
        findings.extend(check_package_data())
        findings.extend(check_lazy_imports(paths=None))
        findings.extend(check_public_content())
        return route.report("code", findings)

    selection = route.select("code", args)
    if not selection.changes:
        return route.report("code", [])

    live_paths = [c.path for c in selection.changes if c.status != "D"]
    if args.fix:
        findings.extend(_run_fix_tools(live_paths))
    else:
        findings.extend(_run_ruff_readonly(live_paths))

    findings.extend(check_init())
    if "pyproject.toml" in {c.path for c in selection.changes}:
        findings.extend(check_package_data())
    else:
        data_paths = frozenset(p for p in live_paths if p.startswith(PACKAGE_PREFIXES))
        if any(Path(p).suffix in DATA_SUFFIXES for p in data_paths):
            findings.extend(check_package_data(only_paths=data_paths))
    findings.extend(check_lazy_imports(paths=live_paths))
    findings.extend(check_ast_hygiene(selection))
    findings.extend(check_shell_syntax(live_paths))
    return route.report("code", findings)


if __name__ == "__main__":
    raise SystemExit(main())
