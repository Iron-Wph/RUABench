#!/usr/bin/env python3
"""Validate, post, and update RUABench GitHub review JSON payloads.

Subcommands::

    template                                   print the main-comment Markdown skeleton
    lint [--pr N] [--repo OWNER/REPO] FILE     validate a review JSON payload
    post --pr N [--repo OWNER/REPO] FILE       lint and post a review via gh api
    update --pr N --review ID [--repo R] FILE  update an existing review body in place
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

DEFAULT_REPO = "RLinf/RUABench"
ALLOWED_EVENTS = frozenset({"COMMENT", "REQUEST_CHANGES", "APPROVE"})
ALLOWED_SEVERITIES = ("critical", "major", "minor")
ALLOWED_CATEGORIES = ("correctness", "design", "reuse", "tests", "docs", "docs-style", "style")
BODY_MAX_CHARS = 65536
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
TABLE_ROW_RE = re.compile(
    r"^\|\s*(F\d+)\s*\|\s*([a-z]+)\s*\|\s*([a-z-]+)\s*\|\s*(here|inline|thread)\s*\|\s*(.+?)\s*\|$"
)
INLINE_HEADER_RE = re.compile(r"^\*\*(F\d+)\s+·\s+([a-z]+)\s+·\s+([a-z-]+):\s+(.+?)\*\*$")
SECTION_F_RE = re.compile(r"^####\s+(F\d+)\b", re.MULTILINE)
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
PLACEHOLDER_RE = re.compile(r"<(?:PR head SHA|main comment|inline comment|plain title)>")
HEDGE_RE = re.compile(r"\b(?:maybe|perhaps|might want to|could possibly|probably)\b", re.IGNORECASE)

TEMPLATE = """\
**Verdict:** Request changes | Comment | Approve — one sentence summarizing the blocking issue or pass.

- **Setup:** `<env / command>`
- **Result:** `<observed outcome; keep 5-step smoke distinct from full-episode success>`

| ID | Severity | Category | Posted | Finding |
|---|---|---|---|---|
| F1 | major | correctness | inline | Example concise title |

#### F1 · major · correctness: Example main-comment finding

State the concrete problem in 1-3 sentences.

Suggested fix: state the structural or localized change.

Evidence: cite the check output or line trace.
"""


def _has_unclosed_fence(text: str) -> bool:
    fence = ""
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if not fence:
            if m:
                fence = m.group(1)
        elif (
            m
            and m.group(1)[0] == fence[0]
            and len(m.group(1)) >= len(fence)
            and not m.group(2).strip()
        ):
            fence = ""
    return bool(fence)


def parse_patch_lines(patch: str) -> tuple[frozenset[int], frozenset[int]]:
    """Return ``(left_lines, right_lines)`` present inside a unified diff patch."""
    left: set[int] = set()
    right: set[int] = set()
    lnum = rnum = 0
    for line in patch.splitlines():
        m = HUNK_HEADER_RE.match(line)
        if m:
            lnum = int(m.group(1))
            rnum = int(m.group(3))
            continue
        if line.startswith("+"):
            right.add(rnum)
            rnum += 1
        elif line.startswith("-"):
            left.add(lnum)
            lnum += 1
        elif line.startswith(" "):
            left.add(lnum)
            right.add(rnum)
            lnum += 1
            rnum += 1
    return frozenset(left), frozenset(right)


def _fetch_pr_context(
    pr_number: int, repo: str
) -> tuple[dict[str, tuple[frozenset[int], frozenset[int]]], set[tuple[str, int]]]:
    files_res = subprocess.run(
        ["gh", "api", f"repos/{repo}/pulls/{pr_number}/files", "--paginate"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if files_res.returncode != 0:
        raise SystemExit(f"error: failed to fetch PR files: {files_res.stderr.strip()}")
    hunks: dict[str, tuple[frozenset[int], frozenset[int]]] = {}
    for entry in json.loads(files_res.stdout):
        patch = entry.get("patch") or ""
        hunks[entry["filename"]] = parse_patch_lines(patch)

    comments_res = subprocess.run(
        ["gh", "api", f"repos/{repo}/pulls/{pr_number}/comments", "--paginate"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    existing_threads: set[tuple[str, int]] = set()
    if comments_res.returncode == 0 and comments_res.stdout.strip():
        for item in json.loads(comments_res.stdout):
            line = item.get("line") or item.get("original_line")
            if isinstance(line, int):
                existing_threads.add((item.get("path", ""), line))
    return hunks, existing_threads


def lint_payload(
    payload: dict[str, object],
    *,
    pr_hunks: dict[str, tuple[frozenset[int], frozenset[int]]] | None = None,
    existing_threads: set[tuple[str, int]] | None = None,
) -> tuple[list[str], list[str]]:
    """Validate a GitHub create-review JSON payload and return ``(errors, warnings)``."""
    errors: list[str] = []
    warnings: list[str] = []

    commit_id = payload.get("commit_id")
    if not isinstance(commit_id, str) or not re.fullmatch(r"[0-9a-f]{7,40}", commit_id):
        errors.append("commit_id must be a 7-40 char lowercase hex SHA")

    event = payload.get("event")
    if event not in ALLOWED_EVENTS:
        errors.append(f"event must be one of {sorted(ALLOWED_EVENTS)}, got {event!r}")

    body = payload.get("body")
    if not isinstance(body, str) or not body.strip():
        errors.append("body must be a non-empty string")
        return errors, warnings
    if len(body) > BODY_MAX_CHARS:
        errors.append(f"body exceeds GitHub limit ({len(body)} > {BODY_MAX_CHARS})")
    if _has_unclosed_fence(body):
        errors.append("body has an unclosed fenced code block")
    if PLACEHOLDER_RE.search(body):
        errors.append("body contains unresolved template placeholders")
    if "### Inline comments" in body or "## Check summary" in body:
        errors.append("omit '### Inline comments' and '## Check summary' from posted body")

    for label in ("Setup", "Result"):
        m = re.search(rf"^- \*\*{label}:\*\* (.+)$", body, re.MULTILINE)
        if m and len(m.group(1)) > 300:
            warnings.append(f"{label} bullet exceeds 300 chars ({len(m.group(1))})")

    table_rows: dict[str, tuple[str, str, str]] = {}
    minor_count = 0
    for line in body.splitlines():
        m = TABLE_ROW_RE.match(line.strip())
        if not m:
            continue
        fid, sev, cat, posted, _title = m.groups()
        if fid in table_rows:
            errors.append(f"duplicate findings table row for {fid}")
        if sev not in ALLOWED_SEVERITIES:
            errors.append(f"{fid}: invalid severity '{sev}'")
        if cat not in ALLOWED_CATEGORIES:
            errors.append(f"{fid}: invalid category '{cat}'")
        if sev == "minor":
            minor_count += 1
        table_rows[fid] = (sev, cat, posted)
    if minor_count > 5:
        warnings.append(f"{minor_count} minor findings (keep minor noise concise, <= 5)")

    section_ids = set(SECTION_F_RE.findall(body))
    expected_here = {fid for fid, (_s, _c, posted) in table_rows.items() if posted == "here"}
    for fid in sorted(expected_here - section_ids):
        errors.append(f"{fid}: Posted=here requires a '#### {fid}' section in body")
    for fid in sorted(section_ids - expected_here):
        errors.append(f"{fid}: '#### {fid}' section present but Posted is not 'here'")

    comments = payload.get("comments", [])
    if not isinstance(comments, list):
        errors.append("comments must be a list")
        return errors, warnings

    inline_ids: set[str] = set()
    for idx, item in enumerate(comments, start=1):
        if not isinstance(item, dict):
            errors.append(f"comments[{idx}]: expected object")
            continue
        for key in ("path", "line", "side", "body"):
            if key not in item:
                errors.append(f"comments[{idx}]: missing '{key}'")
        cpath = item.get("path")
        cline = item.get("line")
        cside = item.get("side")
        cbody = item.get("body")
        if pr_hunks is not None and isinstance(cpath, str) and isinstance(cline, int):
            if cpath not in pr_hunks:
                errors.append(f"comments[{idx}]: '{cpath}' is not in the PR diff")
            else:
                left_lines, right_lines = pr_hunks[cpath]
                valid = left_lines if cside == "LEFT" else right_lines
                if valid and cline not in valid:
                    errors.append(
                        f"comments[{idx}]: {cpath}:{cline} ({cside}) is outside PR diff hunks"
                    )
        if existing_threads and isinstance(cpath, str) and isinstance(cline, int):
            if (cpath, cline) in existing_threads:
                warnings.append(
                    f"comments[{idx}]: {cpath}:{cline} already has a review thread "
                    "(consider Posted=thread reply instead)"
                )

        if not isinstance(cbody, str) or not cbody.strip():
            errors.append(f"comments[{idx}]: body must be non-empty")
            continue
        if _has_unclosed_fence(cbody):
            errors.append(f"comments[{idx}]: unclosed fenced code block")
        if PLACEHOLDER_RE.search(cbody):
            errors.append(f"comments[{idx}]: contains unresolved placeholder")
        if HEDGE_RE.search(cbody):
            warnings.append(f"comments[{idx}]: avoid hedging phrasing; state evidence directly")
        first_line = cbody.splitlines()[0].strip()
        hm = INLINE_HEADER_RE.match(first_line)
        if not hm:
            errors.append(
                f"comments[{idx}]: header must match '**F<n> · <severity> · <category>: <title>**'"
            )
            continue
        fid, sev, cat, _title = hm.groups()
        inline_ids.add(fid)
        if fid not in table_rows:
            errors.append(f"comments[{idx}]: {fid} missing from Findings table")
        else:
            t_sev, t_cat, t_posted = table_rows[fid]
            if t_posted != "inline":
                errors.append(f"comments[{idx}]: {fid} table Posted is '{t_posted}', not 'inline'")
            if sev != t_sev or cat != t_cat:
                errors.append(f"comments[{idx}]: {fid} header ({sev}/{cat}) disagrees with table")
        if "Suggested fix:" not in cbody:
            errors.append(f"comments[{idx}]: {fid} missing 'Suggested fix:'")
        if "Evidence:" not in cbody:
            errors.append(f"comments[{idx}]: {fid} missing 'Evidence:'")

    expected_inline = {fid for fid, (_s, _c, posted) in table_rows.items() if posted == "inline"}
    for fid in sorted(expected_inline - inline_ids):
        errors.append(f"{fid}: Posted=inline missing matching entry in comments[]")

    return errors, warnings


def _post_review(pr_number: int, repo: str, payload_path: Path) -> int:
    res = subprocess.run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{repo}/pulls/{pr_number}/reviews",
            "--input",
            str(payload_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise SystemExit(f"error: gh api failed: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    print(data.get("html_url", "posted"))
    return 0


def _update_review(pr_number: int, review_id: int, repo: str, body: str) -> int:
    res = subprocess.run(
        [
            "gh",
            "api",
            "--method",
            "PUT",
            f"repos/{repo}/pulls/{pr_number}/reviews/{review_id}",
            "-f",
            f"body={body}",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if res.returncode != 0:
        raise SystemExit(f"error: gh api PUT failed: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    print(data.get("html_url", "updated"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template", help="print main-comment Markdown skeleton")

    p_lint = sub.add_parser("lint", help="validate a review JSON payload")
    p_lint.add_argument("--pr", type=int, help="validate inline lines against PR diff hunks")
    p_lint.add_argument("--repo", default=DEFAULT_REPO, help="OWNER/REPO (default: RLinf/RUABench)")
    p_lint.add_argument("file", type=Path, help="path to review JSON file")

    p_post = sub.add_parser("post", help="lint and post a review JSON payload")
    p_post.add_argument("--pr", type=int, required=True, help="PR number")
    p_post.add_argument("--repo", default=DEFAULT_REPO, help="OWNER/REPO (default: RLinf/RUABench)")
    p_post.add_argument("file", type=Path, help="path to review JSON file")

    p_upd = sub.add_parser("update", help="update an existing review body in place")
    p_upd.add_argument("--pr", type=int, required=True, help="PR number")
    p_upd.add_argument("--review", type=int, required=True, help="review ID")
    p_upd.add_argument("--repo", default=DEFAULT_REPO, help="OWNER/REPO (default: RLinf/RUABench)")
    p_upd.add_argument("file", type=Path, help="path to review JSON file")

    args = parser.parse_args(argv)
    if args.cmd == "template":
        sys.stdout.write(TEMPLATE)
        return 0

    payload = json.loads(args.file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("error: review JSON root must be an object")

    pr_hunks = existing_threads = None
    if args.pr is not None and args.cmd in ("lint", "post"):
        pr_hunks, existing_threads = _fetch_pr_context(args.pr, args.repo)

    errors, warnings = lint_payload(payload, pr_hunks=pr_hunks, existing_threads=existing_threads)
    for err in errors:
        print(f"[E] {err}")
    for warn in warnings:
        print(f"[W] {warn}")
    print(f"summary: {len(errors)} error(s), {len(warnings)} warning(s)")
    if errors:
        return 1
    if args.cmd == "post":
        return _post_review(args.pr, args.repo, args.file)
    if args.cmd == "update":
        return _update_review(args.pr, args.review, args.repo, str(payload["body"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
