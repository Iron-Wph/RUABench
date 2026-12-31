"""Tests for .agents/skills/runtime/check.py."""

from __future__ import annotations

from conftest import REPO_ROOT, load_skill_module

route = load_skill_module("_sk_route_r", "route.py")
runtime_check = load_skill_module("_sk_runtime", "runtime/check.py")


def test_repo_passes_runtime_lazy_imports():
    assert runtime_check.check_lazy_imports(paths=None, root=REPO_ROOT) == []


def test_runtime_hygiene_rules(tmp_path):
    mod = tmp_path / "ruabench" / "env" / "worker.py"
    mod.parent.mkdir(parents=True)
    mod.write_text(
        "import subprocess\n"
        "import curobo\n"
        "def run():\n"
        "    try:\n"
        "        subprocess.run(['echo', 'hi'])\n"
        "    except:\n"
        "        pass\n"
        "    try:\n"
        "        subprocess.run(['echo', 'ok'], timeout=5)\n"
        "    except Exception:\n"
        "        pass\n",
        encoding="utf-8",
    )
    assert any(
        f.rule == "runtime/lazy-import"
        for f in runtime_check.check_lazy_imports(paths=["ruabench/env/worker.py"], root=tmp_path)
    )
    sel = route.Selection("main", (route.Change("A", "ruabench/env/worker.py"),), all_lines=False)
    findings = runtime_check.check_runtime_hygiene(sel, root=tmp_path)
    rules = [(f.line, f.rule) for f in findings]
    assert (5, "runtime/subprocess-timeout") in rules
    assert (6, "runtime/no-bare-except") in rules
    assert (10, "runtime/no-bare-except") in rules
    assert (9, "runtime/subprocess-timeout") not in rules
