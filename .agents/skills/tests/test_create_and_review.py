"""Tests for create-pr and review-pr skill scripts."""

from __future__ import annotations

from conftest import load_skill_module

lint_pr = load_skill_module("_sk_lint_pr", "create-pr/lint_pr.py")
preflight = load_skill_module("_sk_preflight", "review-pr/preflight.py")
lint_review = load_skill_module("_sk_lint_review", "review-pr/lint_review.py")
eval_review = load_skill_module("_sk_eval_review", "review-pr/eval_review.py")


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

    tpl_errors = {f.code for f in lint_pr.lint_body(lint_pr.load_template()) if f.level == "ERROR"}
    assert {"section-empty", "checkbox-unticked"} <= tpl_errors

    good_body = (
        "## Description\n\nAlign parcel instruction.\n\n"
        "## Types of Changes\n\n- [x] Bug fix\n\n"
        "## Testing\n\n`pytest`\n\n"
        "## Manual Verification\n\nNot needed.\n\n"
        "## Checklist\n\n- [x] Checks passed.\n"
    )
    assert lint_pr.lint_body(good_body) == []
    assert (
        lint_pr.fix_body("    ## Description\n\n    Line one\n    line two.\n", unwrap=True)
        == "## Description\n\nLine one line two.\n"
    )


def test_preflight_identifiers_and_ast_signals(tmp_path):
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
        "-    val = os.getenv('RUABENCH_OLD_MODE')\n"
    )
    assert preflight._extract_removed_identifiers(diff) == [
        "--old-flag",
        "RUABENCH_OLD_MODE",
        "old_helper",
    ]

    mod = tmp_path / "big.py"
    mod.write_text(
        "import threading\n"
        "def f(a, ignore_errors=False):\n"
        "    if a == 1:\n"
        "        pass\n"
        "    elif a == 2:\n"
        "        pass\n"
        "    elif a == 3:\n"
        "        pass\n"
        "    elif a == 4:\n"
        "        pass\n"
        "    elif a == 5:\n"
        "        pass\n"
        "l1, l2, l3 = threading.Lock(), threading.Lock(), threading.Lock()\n",
        encoding="utf-8",
    )
    kinds = {sig["kind"] for sig in preflight._ast_signals_for_file(mod, "big.py")}
    assert {"bypass-kwarg", "if-elif-dispatch", "lock-sprawl"} <= kinds


def test_lint_review_hunks_threads_and_golden_catalog():
    left, right = lint_review.parse_patch_lines(
        "@@ -10,2 +10,3 @@\n line10\n-old11\n+new11\n+new12\n"
    )
    assert left == frozenset({10, 11})
    assert right == frozenset({10, 11, 12})

    payload = {
        "commit_id": "85529fc",
        "event": "COMMENT",
        "body": (
            "**Verdict:** Comment — one inline note.\n\n"
            "- **Setup:** `pytest`\n"
            "- **Result:** passed offline checks\n\n"
            "| ID | Severity | Category | Posted | Finding |\n"
            "|---|---|---|---|---|\n"
            "| F1 | major | correctness | inline | Wrong dwell unit |\n"
            "| F2 | minor | docs | here | Missing paired doc update |\n"
            "| F3 | minor | style | thread | Carried-forward note |\n\n"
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
                    "Uses ms instead of s; maybe check units.\n\n"
                    "Suggested fix: convert to seconds.\n\n"
                    "Evidence: `task.yaml:6`.\n"
                ),
            }
        ],
    }
    errors, warnings = lint_review.lint_payload(
        payload,
        pr_hunks={"ruabench/task/example.py": (left, right)},
        existing_threads={("ruabench/task/example.py", 12)},
    )
    assert errors == []
    assert len(warnings) == 2

    bad_errors, _ = lint_review.lint_payload(
        payload, pr_hunks={"ruabench/task/example.py": (frozenset(), frozenset({1, 2}))}
    )
    assert any("outside PR diff hunks" in e for e in bad_errors)

    assert eval_review.validate_catalog() == []
