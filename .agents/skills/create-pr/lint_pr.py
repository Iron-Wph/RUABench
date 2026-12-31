#!/usr/bin/env python3
"""Lint a RUABench PR title and body against CONTRIBUTING.md and PULL_REQUEST_TEMPLATE.md.

Subcommands::

    lint      --pr N | --title T [--body-file F]   check a PR or draft
    fix       --pr N | --body-file F               emit a de-indented body
    template                                       print the repository PR template

Exit code is 1 when any ERROR is reported, 0 otherwise (warnings pass).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import textwrap
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

sys.dont_write_bytecode = True

ALLOWED_TYPES = (
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "test",
    "chore",
    "perf",
    "build",
    "ci",
    "revert",
)
VAGUE_SCOPES = frozenset(
    {
        "new",
        "update",
        "updates",
        "change",
        "changes",
        "misc",
        "various",
        "code",
        "main",
        "all",
        "general",
        "tmp",
        "temp",
        "wip",
        "pr",
    }
)
TEMPLATE_SECTIONS = (
    ("Description", True),
    ("Types of Changes", False),
    ("Testing", False),
    ("Manual Verification", False),
    ("Checklist", True),
)
TITLE_DESC_MAX = 72
DESCRIPTION_MAX_WORDS = 250

TITLE_RE = re.compile(r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!?): (?P<desc>.+)$")
SCOPE_RE = re.compile(r"^[a-z0-9_-]+(?:,[a-z0-9_-]+)*$")
NON_ASCII_RE = re.compile(r"[^\x20-\x7e]")
ISSUE_SUFFIX_RE = re.compile(r"\(#\d+\)\s*$")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HEADING_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<hashes>#{1,6})\s+(?P<text>.*?)\s*:?\s*$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
CHECKED_RE = re.compile(r"^\s*[-*]\s*\[[xX]\]")
UNCHECKED_RE = re.compile(r"^\s*[-*]\s*\[\s*\]")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
PAST_TENSE_IMPERATIVE = {
    "added": "add",
    "fixed": "fix",
    "updated": "update",
    "removed": "remove",
    "changed": "change",
    "refactored": "refactor",
    "implemented": "implement",
    "supported": "support",
    "improved": "improve",
    "aligned": "align",
}

_REPO_ROOT = Path(__file__).resolve().parents[3]
_TEMPLATE_REL_PATH = Path(".github") / "PULL_REQUEST_TEMPLATE.md"


@dataclass
class Finding:
    level: str  # "ERROR" | "WARN"
    where: str  # "title" | "body"
    code: str
    message: str
    fix: str = ""


@dataclass
class Section:
    name: str
    start: int
    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return COMMENT_RE.sub("", "\n".join(self.lines)).strip()

    @property
    def is_empty(self) -> bool:
        return not self.text


def _fence_mask_with_state(lines: Iterable[str]) -> tuple[list[bool], bool]:
    mask: list[bool] = []
    fence = ""
    for line in lines:
        m = FENCE_RE.match(line)
        if not fence:
            if m:
                fence = m.group(1)
                mask.append(True)
            else:
                mask.append(False)
        else:
            mask.append(True)
            if (
                m
                and m.group(1)[0] == fence[0]
                and len(m.group(1)) >= len(fence)
                and not m.group(2).strip()
            ):
                fence = ""
    return mask, bool(fence)


def _strip_comments_outside_fences(text: str) -> str:
    lines = text.splitlines(keepends=True)
    in_code, _ = _fence_mask_with_state(ln.rstrip("\r\n") for ln in lines)
    chunks: list[str] = []
    prose: list[str] = []
    for line, code in zip(lines, in_code):
        if code:
            if prose:
                chunks.append(COMMENT_RE.sub("", "".join(prose)))
                prose = []
            chunks.append(line)
        else:
            prose.append(line)
    if prose:
        chunks.append(COMMENT_RE.sub("", "".join(prose)))
    return "".join(chunks)


def _split_sections(body: str) -> list[Section]:
    lines = body.splitlines()
    in_code, _ = _fence_mask_with_state(lines)
    sections: list[Section] = []
    for idx, line in enumerate(lines):
        if in_code[idx]:
            if sections:
                sections[-1].lines.append(line)
            continue
        m = HEADING_RE.match(line)
        if m and len(m.group("hashes")) <= 2:
            sections.append(Section(name=m.group("text").strip(), start=idx))
        elif sections:
            sections[-1].lines.append(line)
    return sections


def _norm_key(name: str) -> str:
    return name.lower().rstrip(":?").strip()


def _detect_uniform_indent(lines: list[str]) -> int:
    in_code, _ = _fence_mask_with_state(lines)
    indents: list[int] = []
    for line, code in zip(lines, in_code):
        if code or not line.strip():
            continue
        stripped = line.lstrip(" ")
        if stripped.startswith("#") or stripped.startswith("|") or stripped.startswith(">"):
            indents.append(len(line) - len(stripped))
    if not indents:
        return 0
    common = min(indents)
    return common if common >= 2 else 0


def lint_title(title: str) -> list[Finding]:
    """Validate a Conventional Commits PR title."""
    findings: list[Finding] = []
    cleaned = title.strip()
    if not cleaned:
        return [Finding("ERROR", "title", "title-empty", "PR title is empty")]
    m = TITLE_RE.match(cleaned)
    if not m:
        return [
            Finding(
                "ERROR",
                "title",
                "title-format",
                "title must match '<type>(<scope>): <description>'",
                "Example: 'fix(task): align instruction with sampled parcel'",
            )
        ]
    commit_type = m.group("type")
    scope = m.group("scope")
    desc = m.group("desc")

    if commit_type != commit_type.lower():
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-type-case",
                f"type '{commit_type}' must be lowercase",
            )
        )
    elif commit_type not in ALLOWED_TYPES:
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-type",
                f"unknown type '{commit_type}'; allowed: {', '.join(ALLOWED_TYPES)}",
            )
        )

    if scope is not None:
        if not scope or not SCOPE_RE.match(scope):
            findings.append(
                Finding(
                    "ERROR",
                    "title",
                    "title-scope",
                    f"scope '{scope}' must match lowercase [a-z0-9_-] (comma-separated allowed)",
                )
            )
        elif scope in VAGUE_SCOPES:
            findings.append(
                Finding(
                    "WARN",
                    "title",
                    "title-scope-vague",
                    f"scope '{scope}' is vague; name the touched component or omit the scope",
                )
            )

    if ISSUE_SUFFIX_RE.search(desc):
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-pr-suffix",
                "remove trailing '(#NNN)'; GitHub appends the PR number on squash-merge",
            )
        )
    if len(desc) > TITLE_DESC_MAX:
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-length",
                f"description after ': ' is {len(desc)} chars (max {TITLE_DESC_MAX})",
            )
        )
    if NON_ASCII_RE.search(desc):
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-ascii",
                "title description must use plain printable ASCII",
            )
        )
    if not desc[0].islower():
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-case",
                "description after ': ' must start with a lowercase letter",
            )
        )
    if desc.endswith("."):
        findings.append(
            Finding(
                "ERROR",
                "title",
                "title-period",
                "description must not end with a trailing period",
            )
        )
    first_word = desc.split()[0].lower()
    if first_word in PAST_TENSE_IMPERATIVE:
        findings.append(
            Finding(
                "WARN",
                "title",
                "title-imperative",
                f"use imperative '{PAST_TENSE_IMPERATIVE[first_word]}' instead of '{first_word}'",
            )
        )
    return findings


def lint_body(body: str, *, docs_only: bool = False) -> list[Finding]:
    """Validate a PR body against `.github/PULL_REQUEST_TEMPLATE.md`."""
    findings: list[Finding] = []
    if not body.strip():
        return [Finding("ERROR", "body", "body-empty", "PR body is empty")]

    lines = body.splitlines()
    in_code, unclosed_fence = _fence_mask_with_state(lines)
    if unclosed_fence:
        findings.append(
            Finding("ERROR", "body", "body-fence", "unclosed fenced code block in PR body")
        )

    indent = _detect_uniform_indent(lines)
    if indent:
        findings.append(
            Finding(
                "ERROR",
                "body",
                "body-indented",
                f"PR body has a uniform leading indent of {indent} spaces",
                "Run 'lint_pr.py fix' to strip paste indentation",
            )
        )

    prose_outside = _strip_comments_outside_fences(body)
    if COMMENT_RE.search(body) and prose_outside != body:
        # Warn when HTML comments appear outside code fences.
        in_code_full, _ = _fence_mask_with_state(lines)
        for line, code in zip(lines, in_code_full):
            if not code and "<!--" in line:
                findings.append(
                    Finding(
                        "WARN",
                        "body",
                        "body-comments",
                        "remove leftover HTML template comments from PR body",
                    )
                )
                break

    for line, code in zip(lines, in_code):
        if code:
            continue
        m = HEADING_RE.match(line)
        if m and len(m.group("hashes")) <= 2:
            break
        if COMMENT_RE.sub("", line).strip():
            findings.append(
                Finding(
                    "ERROR",
                    "body",
                    "body-preamble",
                    "text appears before the first template heading; move it into Description",
                )
            )
            break

    sections = _split_sections(body)
    by_key = {_norm_key(sec.name): sec for sec in sections}
    expected_keys = [_norm_key(name) for name, _ in TEMPLATE_SECTIONS]
    present_order = [
        _norm_key(sec.name) for sec in sections if _norm_key(sec.name) in expected_keys
    ]
    if present_order != [k for k in expected_keys if k in present_order]:
        findings.append(
            Finding(
                "WARN",
                "body",
                "section-order",
                "template headings are out of order",
            )
        )

    for name, required in TEMPLATE_SECTIONS:
        key = _norm_key(name)
        sec = by_key.get(key)
        if sec is None:
            findings.append(
                Finding(
                    "ERROR",
                    "body",
                    "section-missing",
                    f"missing template heading '## {name}'",
                )
            )
            continue
        if required and sec.is_empty:
            findings.append(
                Finding(
                    "ERROR",
                    "body",
                    "section-empty",
                    f"required section '## {name}' is empty",
                )
            )

    desc = by_key.get("description")
    if desc is not None and not desc.is_empty:
        words = len(desc.text.split())
        if words > DESCRIPTION_MAX_WORDS:
            findings.append(
                Finding(
                    "WARN",
                    "body",
                    "description-length",
                    f"Description has {words} words (guideline <= {DESCRIPTION_MAX_WORDS})",
                )
            )

    testing = by_key.get("testing")
    if testing is not None and testing.is_empty and not docs_only:
        findings.append(
            Finding(
                "WARN",
                "body",
                "testing-empty",
                "Testing section is empty; list commands and results (or pass --docs-only)",
            )
        )

    checklist = by_key.get("checklist")
    if checklist is not None and not checklist.is_empty:
        checked = sum(1 for ln in checklist.lines if CHECKED_RE.match(ln))
        unchecked = sum(1 for ln in checklist.lines if UNCHECKED_RE.match(ln))
        if unchecked and checked == 0:
            findings.append(
                Finding(
                    "ERROR",
                    "body",
                    "checkbox-unticked",
                    "Checklist has no ticked boxes",
                )
            )

    # Detect hard-wrapped prose lines inside regular paragraphs.
    for sec in sections:
        if _norm_key(sec.name) in ("checklist", "types of changes"):
            continue
        sec_text = _strip_comments_outside_fences("\n".join(sec.lines))
        sec_lines = sec_text.splitlines()
        sec_code, _ = _fence_mask_with_state(sec_lines)
        consecutive = 0
        for line, code in zip(sec_lines, sec_code):
            stripped = line.strip()
            if (
                code
                or not stripped
                or stripped.startswith(("#", "|", ">", "<"))
                or LIST_RE.match(line)
            ):
                consecutive = 0
                continue
            consecutive += 1
            if consecutive == 2:
                findings.append(
                    Finding(
                        "WARN",
                        "body",
                        "body-hardwrap",
                        f"hard-wrapped prose in '## {sec.name}'; keep one line per paragraph",
                        "Run 'lint_pr.py fix --unwrap' to join wrapped lines",
                    )
                )
                break

    return findings


def fix_body(body: str, *, unwrap: bool = False) -> str:
    """Strip uniform paste indentation and HTML comments outside fences; optionally unwrap prose."""
    cleaned = _strip_comments_outside_fences(body)
    lines = cleaned.splitlines()
    indent = _detect_uniform_indent(lines)
    if indent:
        in_code, _ = _fence_mask_with_state(lines)
        lines = [
            ln[indent:] if (not code and ln.startswith(" " * indent)) else ln
            for ln, code in zip(lines, in_code)
        ]
    else:
        lines = textwrap.dedent("\n".join(lines)).splitlines()

    if unwrap:
        in_code, _ = _fence_mask_with_state(lines)
        out: list[str] = []
        para: list[str] = []
        for line, code in zip(lines, in_code):
            stripped = line.strip()
            if (
                code
                or not stripped
                or stripped.startswith(("#", "|", ">", "<"))
                or LIST_RE.match(line)
            ):
                if para:
                    out.append(" ".join(para))
                    para = []
                out.append(line)
            else:
                para.append(stripped)
        if para:
            out.append(" ".join(para))
        lines = out

    return "\n".join(lines).strip() + "\n"


def load_template() -> str:
    """Read `.github/PULL_REQUEST_TEMPLATE.md` or return the fallback skeleton."""
    tpl = _REPO_ROOT / _TEMPLATE_REL_PATH
    if tpl.is_file():
        return tpl.read_text(encoding="utf-8")
    return "\n\n".join(f"## {name}" for name, _ in TEMPLATE_SECTIONS) + "\n"


def _fetch_pr(pr_number: int, *, repo: str | None = None) -> tuple[str, str]:
    cmd = ["gh", "pr", "view", str(pr_number)]
    if repo:
        cmd.extend(["--repo", repo])
    cmd.extend(["--json", "title,body"])
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        raise SystemExit(f"error: gh pr view {pr_number} failed: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    return data.get("title") or "", data.get("body") or ""


def _print_findings(findings: list[Finding], *, quiet: bool) -> int:
    errors = sum(1 for f in findings if f.level == "ERROR")
    warns = sum(1 for f in findings if f.level == "WARN")
    for f in findings:
        tag = "[E]" if f.level == "ERROR" else "[W]"
        print(f"{tag} {f.where}/{f.code}: {f.message}")
        if f.fix and not quiet:
            print(f"    fix: {f.fix}")
    print(f"summary: {errors} error(s), {warns} warning(s)")
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lint = sub.add_parser("lint", help="check a PR title and/or body")
    p_lint.add_argument("--pr", type=int, help="fetch title and body via gh pr view")
    p_lint.add_argument("--repo", help="target OWNER/REPO for --pr (e.g. Iron-Wph/RUABench)")
    p_lint.add_argument("--title", help="PR title string")
    p_lint.add_argument("--body-file", type=Path, help="path to Markdown PR body file")
    p_lint.add_argument(
        "--docs-only",
        action="store_true",
        help="suppress warning when Testing section is empty",
    )
    p_lint.add_argument("--quiet", action="store_true", help="omit suggested fix hints")

    p_fix = sub.add_parser("fix", help="emit a cleaned PR body to stdout")
    p_fix.add_argument("--pr", type=int, help="fetch body via gh pr view")
    p_fix.add_argument("--repo", help="target OWNER/REPO for --pr (e.g. Iron-Wph/RUABench)")
    p_fix.add_argument("--body-file", type=Path, help="path to Markdown PR body file")
    p_fix.add_argument(
        "--unwrap",
        action="store_true",
        help="join hard-wrapped paragraph lines into one line per paragraph",
    )

    sub.add_parser("template", help="print .github/PULL_REQUEST_TEMPLATE.md")

    args = parser.parse_args(argv)
    if args.cmd == "template":
        sys.stdout.write(load_template())
        return 0

    if args.cmd == "fix":
        if args.pr is not None:
            _t, body = _fetch_pr(args.pr, repo=args.repo)
        elif args.body_file is not None:
            body = args.body_file.read_text(encoding="utf-8")
        else:
            raise SystemExit("error: pass --pr N or --body-file PATH")
        sys.stdout.write(fix_body(body, unwrap=args.unwrap))
        return 0

    findings: list[Finding] = []
    title: str | None = args.title
    body: str | None = None
    if args.pr is not None:
        title, body = _fetch_pr(args.pr, repo=args.repo)
    if args.body_file is not None:
        body = args.body_file.read_text(encoding="utf-8")
    if title is None and body is None:
        raise SystemExit("error: pass --pr N, --title TITLE, or --body-file PATH")
    if title is not None:
        findings.extend(lint_title(title))
    if body is not None:
        findings.extend(lint_body(body, docs_only=args.docs_only))
    return _print_findings(findings, quiet=args.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
