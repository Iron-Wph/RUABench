"""Tests for .agents/skills/docs/check.py."""

from __future__ import annotations

from conftest import REPO_ROOT, load_skill_module

docs_check = load_skill_module("_sk_docs", "docs/check.py")


def test_repo_docs_parity_and_links():
    all_docs = docs_check._all_doc_paths(REPO_ROOT)
    assert docs_check.check_parity(all_docs, changed_set=None, root=REPO_ROOT) == []
    assert docs_check.check_relative_links(all_docs, root=REPO_ROOT) == []


def test_docs_structural_parity_and_content_rules(tmp_path):
    (tmp_path / "README.md").write_text(
        "# Title\n\n## One\n\nYou can simply click [missing](nope.md). TODO fix.\n"
        "```bash\nsimply ignored\n```\n",
        encoding="utf-8",
    )
    (tmp_path / "README.zh-CN.md").write_text(
        "# 标题\n\n您这里使用「引号」，运行5步。这不是A而是B。\n",
        encoding="utf-8",
    )
    (tmp_path / "CONTRIBUTING.md").write_text("hello\n", encoding="utf-8")

    parity = docs_check.check_parity(
        ["README.md", "CONTRIBUTING.md"],
        changed_set=frozenset({"README.md", "CONTRIBUTING.md"}),
        check_structure=True,
        root=tmp_path,
    )
    rules = {(f.path, f.rule) for f in parity}
    assert ("CONTRIBUTING.md", "docs/parity") in rules
    assert ("README.md", "docs/heading-parity") in rules
    assert ("README.md", "docs/fence-parity") in rules

    links = docs_check.check_relative_links(["README.md"], root=tmp_path)
    assert [f.rule for f in links] == ["docs/link"]

    long_en = "word " * 150 + "\n"
    (tmp_path / "long.md").write_text(long_en, encoding="utf-8")
    content = docs_check.check_content_lines(
        ["README.md", "README.zh-CN.md", "long.md"],
        allowed_for={"README.md": None, "README.zh-CN.md": None, "long.md": None},
        root=tmp_path,
    )
    c_rules = {(f.path, f.rule) for f in content}
    assert ("README.md", "docs/no-todo") in c_rules
    assert ("README.md", "docs/en-style") in c_rules
    assert ("README.zh-CN.md", "docs/zh-style") in c_rules
    assert ("long.md", "docs/long-paragraph") in c_rules
    assert sum(1 for f in content if f.path == "README.md" and f.rule == "docs/en-style") == 1
