#!/usr/bin/env python3
"""Validate and format RUABench GitHub review JSON payloads.

Subcommands::

    template                  print the main-comment Markdown skeleton
    lint [--pr N] FILE        validate a review JSON payload
    post --pr N FILE          lint and post a review via gh api (explicit use only)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

ALLOWED_EVENTS = frozenset({"COMMENT", "REQUEST_CHANGES", "APPROVE"})
ALLOWED_SEVERITIES = ("critical", "major", "minor")
ALLOWED_CATEGORIES = ("correctness", "design", "reuse", "tests", "docs", "docs-style", "style")
BODY_MAX_CHARS = 65536
TABLE_ROW_RE = re.compile(
    r"^\|\s*(F\d+)\s*\|\s*([a-z]+)\s*\|\s*([a-z-]+)\s*\|\s*(here|inline|thread)\s*\|\s*(.+?)\s*\|$"
)
INLINE_HEADER_RE = re.compile(r"^\*\*(F\d+)\s+·\s+([a-z]+)\s+·\s+([a-z-]+):\s+(.+?)\*\*$")
SECTION_F_RE = re.compile(r"^####\s+(F\d+)\b", re.MULTILINE)
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
PLACEHOLDER_RE = re.compile(r"<(?:PR head SHA|main comment|inline comment|plain title)>")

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


def lint_payload(payload: dict[str, object]) -> list[str]:
    """Validate a GitHub create-review JSON payload and return error strings."""
    errors: list[str] = []
    commit_id = payload.get("commit_id")
    if not isinstance(commit_id, str) or not re.fullmatch(r"[0-9a-f]{7,40}", commit_id):
        errors.append("commit_id must be a 7-40 char lowercase hex SHA")

    event = payload.get("event")
    if event not in ALLOWED_EVENTS:
        errors.append(f"event must be one of {sorted(ALLOWED_EVENTS)}, got {event!r}")

    body = payload.get("body")
    if not isinstance(body, str) or not body.strip():
        errors.append("body must be a non-empty string")
        return errors
    if len(body) > BODY_MAX_CHARS:
        errors.append(f"body exceeds GitHub limit ({len(body)} > {BODY_MAX_CHARS})")
    if _has_unclosed_fence(body):
        errors.append("body has an unclosed fenced code block")
    if PLACEHOLDER_RE.search(body):
        errors.append("body contains unresolved template placeholders")
    if "### Inline comments" in body or "## Check summary" in body:
        errors.append("omit '### Inline comments' and '## Check summary' from posted body")

    table_rows: dict[str, tuple[str, str, str]] = {}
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
        table_rows[fid] = (sev, cat, posted)

    section_ids = set(SECTION_F_RE.findall(body))
    expected_here = {fid for fid, (_s, _c, posted) in table_rows.items() if posted == "here"}
    for fid in sorted(expected_here - section_ids):
        errors.append(f"{fid}: Posted=here requires a '#### {fid}' section in body")
    for fid in sorted(section_ids - expected_here):
        errors.append(f"{fid}: '#### {fid}' section present but Posted is not 'here'")

    comments = payload.get("comments", [])
    if not isinstance(comments, list):
        errors.append("comments must be a list")
        return errors

    inline_ids: set[str] = set()
    for idx, item in enumerate(comments, start=1):
        if not isinstance(item, dict):
            errors.append(f"comments[{idx}]: expected object")
            continue
        for key in ("path", "line", "side", "body"):
            if key not in item:
                errors.append(f"comments[{idx}]: missing '{key}'")
        cbody = item.get("body")
        if not isinstance(cbody, str) or not cbody.strip():
            errors.append(f"comments[{idx}]: body must be non-empty")
            continue
        if _has_unclosed_fence(cbody):
            errors.append(f"comments[{idx}]: unclosed fenced code block")
        if PLACEHOLDER_RE.search(cbody):
            errors.append(f"comments[{idx}]: contains unresolved placeholder")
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

    return errors


def _post_review(pr_number: int, payload_path: Path) -> int:
    res = subprocess.run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/RLinf/RUABench/pulls/{pr_number}/reviews",
            "--input",
            str(payload_path),
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise SystemExit(f"error: gh api failed: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    print(data.get("html_url", "posted"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template", help="print main-comment Markdown skeleton")
    p_lint = sub.add_parser("lint", help="validate a review JSON payload")
    p_lint.add_argument("--pr", type=int, help="PR number (informational)")
    p_lint.add_argument("file", type=Path, help="path to review JSON file")
    p_post = sub.add_parser("post", help="lint and post a review JSON payload")
    p_post.add_argument("--pr", type=int, required=True, help="PR number")
    p_post.add_argument("file", type=Path, help="path to review JSON file")

    args = parser.parse_args(argv)
    if args.cmd == "template":
        sys.stdout.write(TEMPLATE)
        return 0

    payload = json.loads(args.file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("error: review JSON root must be an object")
    errors = lint_payload(payload)
    if errors:
        for err in errors:
            print(f"[E] {err}")
        print(f"summary: {len(errors)} error(s)")
        return 1
    print("summary: 0 error(s)")
    if args.cmd == "post":
        return _post_review(args.pr, args.file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
