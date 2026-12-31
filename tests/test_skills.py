"""Offline tests for RUABench agent skills under .agents/skills/."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

sys.dont_write_bytecode = True

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / ".agents" / "skills"


def _load_module(name: str, path: Path) -> ModuleType:
    """Load a skill script by absolute path without relying on cwd or sys.path."""
    added = False
    skills_str = str(SKILLS_DIR)
    if skills_str not in sys.path:
        sys.path.insert(0, skills_str)
        added = True
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        if added and skills_str in sys.path:
            sys.path.remove(skills_str)


route = _load_module("_ruabench_skill_route", SKILLS_DIR / "route.py")
shared_ast = _load_module("_ruabench_skill_shared_ast", SKILLS_DIR / "_shared_ast.py")
code_check = _load_module("_ruabench_skill_code_check", SKILLS_DIR / "code" / "check.py")
docs_check = _load_module("_ruabench_skill_docs_check", SKILLS_DIR / "docs" / "check.py")
tasks_check = _load_module("_ruabench_skill_tasks_check", SKILLS_DIR / "tasks" / "check.py")
lint_pr = _load_module("_ruabench_skill_lint_pr", SKILLS_DIR / "create-pr" / "lint_pr.py")
preflight = _load_module("_ruabench_skill_preflight", SKILLS_DIR / "review-pr" / "preflight.py")
lint_review = _load_module(
    "_ruabench_skill_lint_review", SKILLS_DIR / "review-pr" / "lint_review.py"
)


def test_agent_entry_points_and_no_pycache():
    agents_md = REPO_ROOT / "AGENTS.md"
    assert agents_md.is_file()
    assert len(agents_md.read_text(encoding="utf-8").splitlines()) < 200

    claude_md = REPO_ROOT / "CLAUDE.md"
    assert claude_md.resolve() == agents_md.resolve()

    claude_skills = REPO_ROOT / ".claude" / "skills"
    assert claude_skills.resolve() == SKILLS_DIR.resolve()

    gemini_settings = json.loads((REPO_ROOT / ".gemini" / "settings.json").read_text("utf-8"))
    assert "AGENTS.md" in gemini_settings["context"]["fileName"]

    assert not list(SKILLS_DIR.rglob("__pycache__"))


def test_route_loads_areas_and_matches_globs(tmp_path):
    areas = route.load_areas()
    names = [area.name for area in areas]
    assert names == ["code", "docs", "tasks"]

    assert route.glob_regex("ruabench/**").match("ruabench/task/registry.py")
    assert route.glob_regex("*.py").match("setup.py")
    assert not route.glob_regex("*.py").match("ruabench/core/clock.py")
    assert route.glob_regex("**/*.py").match("ruabench/core/clock.py")

    bad_skill = tmp_path / "SKILL.md"
    bad_skill.write_text("---\nname: bad\npaths: [a.py]\n---\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="YAML block list"):
        route.read_paths(bad_skill)

    diff = "@@ -1,0 +10,3 @@\n+a\n+b\n+c\n@@ -20,1 +25,0 @@\n"
    assert route.parse_added_lines(diff) == frozenset({10, 11, 12})


def test_shared_ast_helpers():
    source = (
        "import isaacsim\n"
        "def run(self, args, obj):\n"
        "    if hasattr(self, 'x'):\n"
        "        pass\n"
        "    _ = getattr(args, 'flag', False)\n"
        "    _ = getattr(obj, 'value', 1)\n"
        "    print('debug')\n"
        "    print('ok')  # noqa: T201\n"
        "if __name__ == '__main__':\n"
        "    print('cli')\n"
    )
    assert shared_ast.iter_top_level_heavy_imports(source) == [(1, "isaacsim")]
    assert [
        (line, is_self) for line, is_self, _ in shared_ast.iter_defensive_attr_probes(source)
    ] == [
        (3, True),
        (6, False),
    ]
    assert shared_ast.iter_runtime_prints(source) == [7]


def test_code_check_catches_real_violations_and_passes_repo(tmp_path):
    assert code_check.check_init(REPO_ROOT) == []
    assert code_check.check_package_data(REPO_ROOT) == []
    assert code_check.check_lazy_imports(paths=None, root=REPO_ROOT) == []

    # Synthetic fixture exercising init, package-data, lazy import, and shell syntax.
    pkg_dir = tmp_path / "ruabench" / "sub"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "mod.py").write_text("import omni.kit\n", encoding="utf-8")
    (pkg_dir / "extra.yaml").write_text("a: 1\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.setuptools.package-data]\n"ruabench" = ["*.yaml"]\n', encoding="utf-8"
    )
    (tmp_path / "bad.sh").write_text("if true; then\n", encoding="utf-8")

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


def test_docs_check_parity_links_and_style(tmp_path):
    all_docs = docs_check._all_doc_paths(REPO_ROOT)
    assert docs_check.check_parity(all_docs, changed_set=None, root=REPO_ROOT) == []
    assert docs_check.check_relative_links(all_docs, root=REPO_ROOT) == []

    (tmp_path / "README.md").write_text(
        "You can simply click [missing](nope.md). TODO fix.\n```\nsimply ignored\n```\n",
        encoding="utf-8",
    )
    (tmp_path / "README.zh-CN.md").write_text(
        "您这里使用「引号」，运行5步。这不是A而是B。\n",
        encoding="utf-8",
    )
    (tmp_path / "CONTRIBUTING.md").write_text("hello\n", encoding="utf-8")

    parity = docs_check.check_parity(
        ["README.md", "CONTRIBUTING.md"],
        changed_set=frozenset({"README.md", "CONTRIBUTING.md"}),
        root=tmp_path,
    )
    assert any(f.severity == "major" and f.path == "CONTRIBUTING.md" for f in parity)
    assert any(f.severity == "minor" and f.path == "README.md" for f in parity)

    links = docs_check.check_relative_links(["README.md"], root=tmp_path)
    assert [f.rule for f in links] == ["docs/link"]

    content = docs_check.check_content_lines(
        ["README.md", "README.zh-CN.md"],
        allowed_for={"README.md": None, "README.zh-CN.md": None},
        root=tmp_path,
    )
    rules = {(f.path, f.rule) for f in content}
    assert ("README.md", "docs/no-todo") in rules
    assert ("README.md", "docs/en-style") in rules
    assert ("README.zh-CN.md", "docs/zh-style") in rules
    assert sum(1 for f in content if f.path == "README.md" and f.rule == "docs/en-style") == 1


def test_tasks_check_validates_repo_and_catches_broken_catalogue(tmp_path):
    findings, mapping = tasks_check.check_catalogue(REPO_ROOT, check_all_yamls=True)
    assert findings == []
    assert "ruabench/task/config/target_selection/pick_parcel_single/task.yaml" in mapping

    task_root = tmp_path / "ruabench" / "task"
    cfg_dir = task_root / "config" / "demo"
    fam_dir = task_root / "family"
    cfg_dir.mkdir(parents=True)
    fam_dir.mkdir(parents=True)
    (fam_dir / "impl.py").write_text("class Other:\n    pass\n", encoding="utf-8")
    (cfg_dir / "task.yaml").write_text("task_id: WRONG-ID\npath: /path/to/x\n", encoding="utf-8")
    cat = [
        {
            "number": 1,
            "task_id": "DEMO-01",
            "class": "ruabench.task.family.impl:MissingTask",
            "config": "config/demo/task.yaml",
            "source_task_id": "NO-SUCH-TASK",
        },
        {
            "number": 1,
            "task_id": "DEMO-01",
            "class": "ruabench.task.family.impl:MissingTask",
            "config": "config/demo/task.yaml",
        },
    ]
    (task_root / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")

    bad, bad_map = tasks_check.check_catalogue(tmp_path, check_all_yamls=True)
    messages = "\n".join(str(f) for f in bad)
    assert "duplicate task number" in messages
    assert "duplicate task_id 'DEMO-01'" in messages
    assert "missing sibling language.yaml" in messages
    assert "not defined at module scope" in messages
    assert "source_task_id 'NO-SUCH-TASK'" in messages
    assert "expected task_id 'DEMO-01'" in messages

    sel = route.Selection(
        "main",
        (route.Change("A", "ruabench/task/config/demo/task.yaml"),),
        all_lines=False,
    )
    yaml_findings = tasks_check.check_changed_yamls(sel, bad_map, root=tmp_path)
    assert any(f.rule == "tasks/placeholder" for f in yaml_findings)


def test_lint_pr_title_body_and_fix():
    assert lint_pr.lint_title("fix(task): align instruction with sampled parcel") == []
    assert lint_pr.lint_title("feat(runner)!: drop legacy flag") == []

    bad_codes = {
        f.code
        for f in lint_pr.lint_title("Fix(new): Added something too long " + "x" * 60 + " (#12)")
    }
    assert {
        "title-type-case",
        "title-scope-vague",
        "title-pr-suffix",
        "title-length",
        "title-case",
    } <= bad_codes
    assert any(f.code == "title-period" for f in lint_pr.lint_title("fix(task): end with dot."))

    template_body = lint_pr.load_template()
    tpl_errors = {f.code for f in lint_pr.lint_body(template_body) if f.level == "ERROR"}
    assert "section-empty" in tpl_errors
    assert "checkbox-unticked" in tpl_errors

    good_body = (
        "## Description\n\nAlign parcel instruction.\n\n"
        "## Types of Changes\n\n- [x] Bug fix\n\n"
        "## Testing\n\n`pytest`\n\n"
        "## Manual Verification\n\nNot needed.\n\n"
        "## Checklist\n\n- [x] Checks passed.\n"
    )
    assert lint_pr.lint_body(good_body) == []

    wrapped = "    ## Description\n\n    Line one\n    line two.\n"
    fixed = lint_pr.fix_body(wrapped, unwrap=True)
    assert fixed == "## Description\n\nLine one line two.\n"


def test_preflight_and_lint_review():
    assert preflight.classify_concern("ruabench/core/clock.py") == "core"
    assert preflight.classify_concern("ruabench/task/catalogue.json") == "task"
    assert preflight.classify_concern(".github/workflows/ci.yml") == "ci"
    assert preflight.classify_concern(".agents/skills/route.py") == "skills"

    diff = (
        "--- a/ruabench/core/clock.py\n"
        "+++ b/ruabench/core/clock.py\n"
        "-def old_helper():\n"
        "+def new_helper():\n"
        "-    parser.add_argument('--old-flag')\n"
    )
    assert preflight._extract_removed_identifiers(diff) == ["--old-flag", "old_helper"]

    valid_payload = {
        "commit_id": "85529fc",
        "event": "COMMENT",
        "body": (
            "**Verdict:** Comment — one inline note.\n\n"
            "- **Setup:** `pytest`\n"
            "- **Result:** passed offline checks\n\n"
            "| ID | Severity | Category | Posted | Finding |\n"
            "|---|---|---|---|---|\n"
            "| F1 | major | correctness | inline | Wrong dwell unit |\n"
            "| F2 | minor | docs | here | Missing paired doc update |\n\n"
            "#### F2 · minor · docs: Missing paired doc update\n\n"
            "Update README.zh-CN.md alongside README.md.\n\n"
            "Suggested fix: update both files.\n\n"
            "Evidence: `docs/parity`.\n"
        ),
        "comments": [
            {
                "path": "ruabench/task/example.py",
                "line": 12,
                "side": "RIGHT",
                "body": (
                    "**F1 · major · correctness: Wrong dwell unit**\n\n"
                    "Uses ms instead of s.\n\n"
                    "Suggested fix: convert to seconds.\n\n"
                    "Evidence: `task.yaml:6`.\n"
                ),
            }
        ],
    }
    assert lint_review.lint_payload(valid_payload) == []

    bad_payload = dict(valid_payload, comments=[])
    assert any("F1" in err for err in lint_review.lint_payload(bad_payload))
