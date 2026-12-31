---
name: docs
description: "RUABench bilingual Markdown documentation (README.md, README.zh-CN.md, CONTRIBUTING.md, CONTRIBUTING.zh-CN.md, docs/, scripts/skydive/README*.md): write, edit, or check paired English and Chinese Markdown pages. Reuses .github/scripts/check_readmes.py and checks EN/ZH parity (existence, edits, headings, code fences), relative links, TODO markers, paragraph length, and writing style."
paths:
  - README.md
  - README.zh-CN.md
  - CONTRIBUTING.md
  - CONTRIBUTING.zh-CN.md
  - docs/**
  - scripts/skydive/README.md
  - scripts/skydive/README.zh-CN.md
ci_triggers:
  - "ruabench/**/*.py"
  - "policy/**/*.py"
---

# Docs

RUABench documentation uses paired English and Simplified Chinese Markdown files. Rules live in [rules/base.md](rules/base.md), [rules/english.md](rules/english.md), [rules/chinese.md](rules/chinese.md), [rules/glossary.md](rules/glossary.md), and [rules/mistakes.md](rules/mistakes.md).

## Write

1. Check facts against the code before editing: commands, CLI flags, task IDs, paths, asset variables, and defaults.
2. Read [rules/base.md](rules/base.md), [rules/glossary.md](rules/glossary.md), and the language file for each language you edit.
3. Update English and Chinese pairs together (`README.md` / `README.zh-CN.md`, `CONTRIBUTING.md` / `CONTRIBUTING.zh-CN.md`, `scripts/skydive/README.md` / `scripts/skydive/README.zh-CN.md`, and `docs/en/**` / `docs/zh/**` when present). Write Chinese natively instead of translating English sentence by sentence.
4. Keep relative links valid and keep external `RLinf/misc` image URLs pinned to a 40-character commit SHA (`.github/scripts/check_readmes.py`).
5. Review [rules/mistakes.md](rules/mistakes.md), then run the check below.

## Check

```bash
python3 .agents/skills/docs/check.py              # changed docs against main
python3 .agents/skills/docs/check.py --ci         # repo-wide README, link, and parity gate
python3 .agents/skills/docs/check.py FILE ...
```

Line findings count only on added lines unless `--all-lines` is passed.

| Rule | Severity | Reports |
|---|---|---|
| `docs/readme` | major | `.github/scripts/check_readmes.py` fails on root README language links, local images, theme pairs, or pinned `RLinf/misc` image URLs |
| `docs/parity` | major or minor | a paired EN/ZH file missing its counterpart (major), or changed while its counterpart was not (minor) |
| `docs/heading-parity` | minor | paired EN/ZH files edited in the diff whose heading-level sequences (`#`, `##`, `###`) disagree |
| `docs/fence-parity` | minor | paired EN/ZH files edited in the diff whose fenced code block counts disagree |
| `docs/link` | major | a broken relative Markdown link or link escaping the repository |
| `docs/no-todo` | major | an added `TODO`, `TBD`, or `FIXME` marker outside fenced code blocks |
| `docs/long-paragraph` | minor | an added prose paragraph exceeding 140 English words or 300 Chinese characters |
| `docs/en-style` | minor | filler or hype words flagged by [rules/english.md](rules/english.md) |
| `docs/zh-style` | minor | `您`, `「」`, `值得注意的是`, `不是……而是……`, or missing spaces between Chinese and English or digits ([rules/chinese.md](rules/chinese.md)) |

Review what a script cannot check:

- [ ] Commands match the actual CLI (`ruabench list`, `run`, `eval`, `metrics`) and can be copied and run as written.
- [ ] English and Chinese pairs match on sections, commands, flags, task IDs, and numbers, while each reads naturally in its own language.
- [ ] Descriptions clearly separate a 5-step GPU smoke check from full-episode task success or real-time metrics.
- [ ] New assets document source, version, and license, and no private paths or credentials appear in docs.
