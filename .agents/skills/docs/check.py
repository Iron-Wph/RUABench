#!/usr/bin/env python3
"""Check RUABench bilingual Markdown documentation offline.

Usage::

    python3 .agents/skills/docs/check.py              # changed docs against main
    python3 .agents/skills/docs/check.py --ci         # repo-wide README, link, and parity gate
    python3 .agents/skills/docs/check.py FILE ...
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import route  # noqa: E402

LINK_RE = re.compile(r"(!?)\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^)\s]*)(?:\s+\"[^\"]*\")?\)")
TODO_RE = re.compile(r"\b(?:TODO|TBD|FIXME)\b")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
HEADING_RE = re.compile(r"^(#{1,6})\s+")
FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})")

EN_STYLE_RE = re.compile(
    r"\b("
    r"simply|just|easily|obviously|basically|seamlessly|cutting-edge|"
    r"state-of-the-art|leverage|pivotal|delve|showcase|unlock|empower|"
    r"it is worth noting|please note|in order to"
    r")\b",
    re.IGNORECASE,
)

ZH_HYPE_OR_TONE = (
    ("您", "use '你' or omit the subject"),
    ("「", "use Chinese curly quotes “”"),
    ("」", "use Chinese curly quotes “”"),
    ("值得注意的是", "cut filler and state the fact directly"),
    ("需要注意的是", "cut filler and state the fact directly"),
)
ZH_CONTRAST_RE = re.compile(r"(?:不是|并非).{1,30}而是")
ZH_EN_SPACING_RE = re.compile(r"[\u4e00-\u9fff][A-Za-z0-9]|[A-Za-z0-9][\u4e00-\u9fff]")

LONG_PARAGRAPH_EN_WORDS = 140
LONG_PARAGRAPH_ZH_CHARS = 300

EXACT_PAIRS = (
    ("README.md", "README.zh-CN.md"),
    ("CONTRIBUTING.md", "CONTRIBUTING.zh-CN.md"),
    ("scripts/skydive/README.md", "scripts/skydive/README.zh-CN.md"),
)


def _strip_fences_and_comments(text: str) -> list[str]:
    """Return lines with fenced code blocks and HTML comments blanked out."""
    lines = text.splitlines()
    masked: list[str] = []
    fence = ""
    in_comment = False
    for line in lines:
        stripped = line.lstrip()
        if not fence:
            m = FENCE_OPEN_RE.match(stripped)
            if m:
                fence = m.group(1)
                masked.append("")
                continue
        else:
            if stripped.startswith(fence[0] * len(fence)) and not stripped[len(fence) :].strip():
                fence = ""
            masked.append("")
            continue
        cleaned = line
        if in_comment:
            end = cleaned.find("-->")
            if end == -1:
                masked.append("")
                continue
            cleaned = cleaned[end + 3 :]
            in_comment = False
        while "<!--" in cleaned:
            start = cleaned.find("<!--")
            end = cleaned.find("-->", start + 4)
            if end == -1:
                cleaned = cleaned[:start]
                in_comment = True
                break
            cleaned = cleaned[:start] + cleaned[end + 3 :]
        masked.append(cleaned)
    return masked


def _doc_structure(text: str) -> tuple[list[int], int]:
    """Return ``(heading_levels, fenced_block_count)`` for a Markdown document."""
    headings: list[int] = []
    fences = 0
    fence = ""
    for line in text.splitlines():
        stripped = line.lstrip()
        if not fence:
            m = FENCE_OPEN_RE.match(stripped)
            if m:
                fence = m.group(1)
                fences += 1
                continue
            hm = HEADING_RE.match(line)
            if hm:
                headings.append(len(hm.group(1)))
        elif stripped.startswith(fence[0] * len(fence)) and not stripped[len(fence) :].strip():
            fence = ""
    return headings, fences


def _paired_path(rel: str) -> str | None:
    for en, zh in EXACT_PAIRS:
        if rel == en:
            return zh
        if rel == zh:
            return en
    if rel.startswith("docs/en/") and rel.endswith(".md"):
        return "docs/zh/" + rel[len("docs/en/") :]
    if rel.startswith("docs/zh/") and rel.endswith(".md"):
        return "docs/en/" + rel[len("docs/zh/") :]
    return None


def _all_doc_paths(root: Path) -> list[str]:
    found: set[str] = set()
    for pair in EXACT_PAIRS:
        for rel in pair:
            if (root / rel).is_file():
                found.add(rel)
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for path in docs_dir.rglob("*.md"):
            found.add(path.relative_to(root).as_posix())
    return sorted(found)


def check_readmes_script(root: Path | None = None) -> list[route.Finding]:
    """Run ``.github/scripts/check_readmes.py`` when present."""
    base = (root or route.REPO_ROOT).resolve()
    script = base / ".github" / "scripts" / "check_readmes.py"
    if not script.is_file() or not route.session_once(f"docs-readmes:{base}"):
        return []
    res = subprocess.run([sys.executable, str(script)], cwd=base, capture_output=True, text=True)
    if res.returncode == 0:
        return []
    findings: list[route.Finding] = []
    output = (res.stdout + "\n" + res.stderr).splitlines()
    for line in output:
        m = re.match(r"^([^:]+):(\d+): (.+)$", line.strip())
        if m:
            rel, raw_line, msg = m.groups()
            findings.append(route.Finding("major", rel, int(raw_line), "docs/readme", msg))
    if not findings:
        detail = (res.stderr.strip() or res.stdout.strip())[:300]
        findings.append(
            route.Finding(
                "major",
                "README.md",
                None,
                "docs/readme",
                detail or "check_readmes.py failed",
            )
        )
    return findings


def check_parity(
    paths: list[str],
    *,
    changed_set: frozenset[str] | None = None,
    check_structure: bool = False,
    root: Path | None = None,
) -> list[route.Finding]:
    """Check EN/ZH paired file existence, synchronized edits, and optional structural parity."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    seen_pairs: set[tuple[str, str]] = set()
    for rel in paths:
        partner = _paired_path(rel)
        if not partner:
            continue
        pair_key = tuple(sorted((rel, partner)))
        partner_path = base / partner
        if not partner_path.is_file():
            if pair_key not in seen_pairs:
                seen_pairs.add(pair_key)
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        None,
                        "docs/parity",
                        f"paired counterpart '{partner}' does not exist",
                    )
                )
            continue
        if changed_set is not None and rel in changed_set and partner not in changed_set:
            findings.append(
                route.Finding(
                    "minor",
                    rel,
                    None,
                    "docs/parity",
                    f"updated without paired counterpart '{partner}'",
                )
            )
        if check_structure and pair_key not in seen_pairs and (base / rel).is_file():
            seen_pairs.add(pair_key)
            h_a, f_a = _doc_structure((base / rel).read_text(encoding="utf-8"))
            h_b, f_b = _doc_structure(partner_path.read_text(encoding="utf-8"))
            if h_a != h_b:
                findings.append(
                    route.Finding(
                        "minor",
                        rel,
                        None,
                        "docs/heading-parity",
                        f"heading levels differ from '{partner}' ({len(h_a)} vs {len(h_b)})",
                    )
                )
            if f_a != f_b:
                findings.append(
                    route.Finding(
                        "minor",
                        rel,
                        None,
                        "docs/fence-parity",
                        f"fenced code block count differs from '{partner}' ({f_a} vs {f_b})",
                    )
                )
    return findings


def check_relative_links(paths: list[str], root: Path | None = None) -> list[route.Finding]:
    """Check relative Markdown links in the selected files."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    for rel in paths:
        file_path = base / rel
        if not file_path.is_file() or not rel.endswith(".md"):
            continue
        masked = _strip_fences_and_comments(file_path.read_text(encoding="utf-8"))
        for lineno, line in enumerate(masked, start=1):
            clean = INLINE_CODE_RE.sub("", line)
            for _is_img, raw_url in LINK_RE.findall(clean):
                url = raw_url.strip("<>")
                if not url:
                    continue
                parts = urlsplit(url)
                if parts.scheme or parts.netloc or not parts.path:
                    continue
                target = (file_path.parent / unquote(parts.path)).resolve()
                if not target.is_relative_to(base):
                    findings.append(
                        route.Finding(
                            "major",
                            rel,
                            lineno,
                            "docs/link",
                            f"relative link escapes repository: '{url}'",
                        )
                    )
                elif not target.exists():
                    findings.append(
                        route.Finding(
                            "major",
                            rel,
                            lineno,
                            "docs/link",
                            f"broken relative link target: '{url}'",
                        )
                    )
    return findings


def check_content_lines(
    paths: list[str],
    *,
    allowed_for: dict[str, frozenset[int] | None],
    root: Path | None = None,
) -> list[route.Finding]:
    """Check TODO markers, long paragraphs, and basic EN/ZH style rules on selected lines."""
    base = (root or route.REPO_ROOT).resolve()
    findings: list[route.Finding] = []
    for rel in paths:
        file_path = base / rel
        if not file_path.is_file() or not rel.endswith(".md"):
            continue
        allowed = allowed_for.get(rel)
        is_zh = ".zh" in Path(rel).name or rel.startswith("docs/zh/")
        masked = _strip_fences_and_comments(file_path.read_text(encoding="utf-8"))
        para_lines: list[tuple[int, str]] = []

        def _flush_para(buf: list[tuple[int, str]]) -> None:
            if not buf:
                return
            if allowed is not None and not any(ln in allowed for ln, _ in buf):
                return
            joined = " ".join(text for _, text in buf)
            start_line = buf[0][0]
            if is_zh:
                cjk_len = len(re.sub(r"\s+", "", joined))
                if cjk_len > LONG_PARAGRAPH_ZH_CHARS:
                    findings.append(
                        route.Finding(
                            "minor",
                            rel,
                            start_line,
                            "docs/long-paragraph",
                            f"Chinese paragraph has {cjk_len} chars (target <= {LONG_PARAGRAPH_ZH_CHARS})",
                        )
                    )
            else:
                words = len(joined.split())
                if words > LONG_PARAGRAPH_EN_WORDS:
                    findings.append(
                        route.Finding(
                            "minor",
                            rel,
                            start_line,
                            "docs/long-paragraph",
                            f"English paragraph has {words} words (target <= {LONG_PARAGRAPH_EN_WORDS})",
                        )
                    )

        for lineno, line in enumerate(masked, start=1):
            stripped = line.strip()
            if (
                not stripped
                or stripped.startswith(("#", "|", ">", "<", "-", "*", "+"))
                or re.match(r"^\d+[.)]\s", stripped)
            ):
                _flush_para(para_lines)
                para_lines = []
            else:
                para_lines.append((lineno, stripped))

            if allowed is not None and lineno not in allowed:
                continue
            clean = INLINE_CODE_RE.sub("", line)
            clean_no_links = LINK_RE.sub("", clean)
            if TODO_RE.search(clean_no_links):
                findings.append(
                    route.Finding(
                        "major",
                        rel,
                        lineno,
                        "docs/no-todo",
                        "unfinished TODO/TBD/FIXME marker in documentation",
                    )
                )
            if is_zh:
                for token, advice in ZH_HYPE_OR_TONE:
                    if token in clean_no_links:
                        findings.append(
                            route.Finding(
                                "minor",
                                rel,
                                lineno,
                                "docs/zh-style",
                                f"found '{token}'; {advice}",
                            )
                        )
                if ZH_CONTRAST_RE.search(clean_no_links):
                    findings.append(
                        route.Finding(
                            "minor",
                            rel,
                            lineno,
                            "docs/zh-style",
                            "avoid '不是/并非……而是……' contrast framing; state behavior directly",
                        )
                    )
                if ZH_EN_SPACING_RE.search(clean_no_links):
                    findings.append(
                        route.Finding(
                            "minor",
                            rel,
                            lineno,
                            "docs/zh-style",
                            "add a single space between Chinese text and ASCII letters or digits",
                        )
                    )
            else:
                m = EN_STYLE_RE.search(clean_no_links)
                if m:
                    findings.append(
                        route.Finding(
                            "minor",
                            rel,
                            lineno,
                            "docs/en-style",
                            f"cut or replace '{m.group(0)}' (see rules/english.md)",
                        )
                    )
        _flush_para(para_lines)
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = route.check_parser("Check RUABench bilingual Markdown documentation.")
    args = parser.parse_args(argv)
    findings: list[route.Finding] = []

    if args.ci:
        all_docs = _all_doc_paths(route.REPO_ROOT)
        findings.extend(check_readmes_script())
        findings.extend(check_parity(all_docs, changed_set=None, check_structure=False))
        findings.extend(check_relative_links(all_docs))
        return route.report("docs", findings)

    selection = route.select("docs", args)
    if not selection.changes:
        return route.report("docs", [])

    live_paths = [c.path for c in selection.changes if c.status != "D"]
    changed_set = frozenset(c.path for c in selection.changes)
    if any(p in ("README.md", "README.zh-CN.md") for p in live_paths):
        findings.extend(check_readmes_script())
    findings.extend(check_parity(live_paths, changed_set=changed_set, check_structure=True))
    findings.extend(check_relative_links(live_paths))
    allowed_for = {c.path: selection.lines(c) for c in selection.changes if c.status != "D"}
    findings.extend(check_content_lines(live_paths, allowed_for=allowed_for))
    return route.report("docs", findings)


if __name__ == "__main__":
    raise SystemExit(main())
