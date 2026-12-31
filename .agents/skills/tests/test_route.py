"""Tests for .agents/skills/route.py and repository entry-point layout."""

from __future__ import annotations

import json
import subprocess

import pytest
from conftest import REPO_ROOT, SKILLS_DIR, load_skill_module

route = load_skill_module("_sk_route", "route.py")


def test_agent_entry_points_and_no_pycache():
    agents_md = REPO_ROOT / "AGENTS.md"
    assert agents_md.is_file()
    assert len(agents_md.read_text(encoding="utf-8").splitlines()) < 200
    assert (REPO_ROOT / "CLAUDE.md").resolve() == agents_md.resolve()
    assert (REPO_ROOT / ".claude" / "skills").resolve() == SKILLS_DIR.resolve()
    gemini = json.loads((REPO_ROOT / ".gemini" / "settings.json").read_text(encoding="utf-8"))
    assert "AGENTS.md" in gemini["context"]["fileName"]
    assert not list(SKILLS_DIR.rglob("__pycache__"))


def test_load_areas_and_glob_matching(tmp_path):
    names = [area.name for area in route.load_areas()]
    assert names == ["code", "docs", "runtime", "tasks"]

    assert route.glob_regex("ruabench/**").match("ruabench/task/registry.py")
    assert route.glob_regex("*.py").match("setup.py")
    assert not route.glob_regex("*.py").match("ruabench/core/clock.py")
    assert route.glob_regex("**/*.py").match("ruabench/core/clock.py")

    bad_skill = tmp_path / "SKILL.md"
    bad_skill.write_text("---\nname: bad\npaths: [a.py]\n---\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="YAML block list"):
        route.read_paths(bad_skill)


def test_session_once_deduplicates_within_session(tmp_path, monkeypatch):
    monkeypatch.setenv("RUABENCH_ROUTE_SESSION_DIR", str(tmp_path))
    assert route.session_once("shared-check") is True
    assert route.session_once("shared-check") is False
    assert route.session_once("other-check") is True


def test_parse_added_lines_and_real_git_diff(tmp_path):
    diff = "@@ -1,0 +10,3 @@\n+a\n+b\n+c\n@@ -20,1 +25,0 @@\n"
    assert route.parse_added_lines(diff) == frozenset({10, 11, 12})

    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True, env=env
    )
    (repo / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    out = subprocess.check_output(["git", "diff", "-U0", "HEAD", "--", "a.py"], cwd=repo, text=True)
    assert route.parse_added_lines(out) == frozenset({2})
