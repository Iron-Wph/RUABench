"""Tests for .agents/skills/code/check.py and _shared_ast.py."""

from __future__ import annotations

from conftest import REPO_ROOT, load_skill_module

route = load_skill_module("_sk_route_c", "route.py")
shared_ast = load_skill_module("_sk_ast_c", "_shared_ast.py")
code_check = load_skill_module("_sk_code", "code/check.py")


def test_repo_passes_code_ci_invariants():
    assert code_check.check_init(REPO_ROOT) == []
    assert code_check.check_package_data(REPO_ROOT) == []
    assert code_check.check_lazy_imports(paths=None, root=REPO_ROOT) == []


def test_shared_ast_hygiene_helpers():
    source = (
        "import isaacsim\n"
        "import inspect, os, sys\n"
        "from pathlib import Path\n"
        "ROOT = Path(__file__).resolve().parents[4]\n"
        "def run(self, args, obj, other):\n"
        "    if hasattr(self, 'x'):\n"
        "        pass\n"
        "    _ = getattr(args, 'flag', False)\n"
        "    _ = getattr(obj, 'value', 1)\n"
        "    _ = sys._getframe(1)\n"
        "    _ = type(obj).__name__ == 'Foo'\n"
        "    _ = inspect.signature(run)\n"
        "    _ = other._secret\n"
        "    _ = self._mine\n"
        "    os.environ['PYTHONPATH'] = 'x'\n"
        "    print('debug')\n"
        "    print('ok')  # noqa: T201\n"
        "if __name__ == '__main__':\n"
        "    print('cli')\n"
    )
    assert shared_ast.iter_top_level_heavy_imports(source) == [(1, "isaacsim")]
    assert [(ln, is_self) for ln, is_self, _ in shared_ast.iter_defensive_attr_probes(source)] == [
        (6, True),
        (9, False),
    ]
    assert [ln for ln, _ in shared_ast.iter_frame_hacks(source)] == [10]
    assert {ln for ln, _ in shared_ast.iter_path_layout_hacks(source)} == {4, 15}
    assert [ln for ln, _ in shared_ast.iter_string_type_sniffs(source)] == [11]
    assert [ln for ln, _ in shared_ast.iter_signature_sniffs(source)] == [12]
    assert [ln for ln, _ in shared_ast.iter_cross_private_access(source)] == [13]
    assert shared_ast.iter_runtime_prints(source) == [16]


def test_code_check_fixture_and_cwd_in_test(tmp_path):
    pkg = tmp_path / "ruabench" / "sub"
    pkg.mkdir(parents=True)
    (pkg / "mod.py").write_text("import omni.kit\n", encoding="utf-8")
    (pkg / "extra.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.setuptools.package-data]\n"ruabench" = ["*.yaml"]\n', encoding="utf-8"
    )
    (tmp_path / "bad.sh").write_text("if true; then\n", encoding="utf-8")
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_demo.py").write_text(
        "from pathlib import Path\nDATA = Path('ruabench/task/catalogue.json').read_text()\n",
        encoding="utf-8",
    )

    assert any(f.rule == "code/init" for f in code_check.check_init(tmp_path))
    assert any(f.rule == "code/package-data" for f in code_check.check_package_data(tmp_path))
    assert any(
        f.rule == "code/lazy-import"
        for f in code_check.check_lazy_imports(paths=["ruabench/sub/mod.py"], root=tmp_path)
    )
    assert any(
        f.rule == "code/shell-syntax"
        for f in code_check.check_shell_syntax(["bad.sh"], root=tmp_path)
    )
    sel = route.Selection("main", (route.Change("A", "tests/test_demo.py"),), all_lines=False)
    assert any(
        f.rule == "code/cwd-in-test" for f in code_check.check_ast_hygiene(sel, root=tmp_path)
    )
