# Shared documentation rules

These rules apply to every RUABench Markdown page (`README.md`, `README.zh-CN.md`, `CONTRIBUTING.md`, `CONTRIBUTING.zh-CN.md`, `scripts/skydive/README*.md`, and `docs/en/**` or `docs/zh/**` when present).

## Write about what the reader does

- Lead with the user outcome and copyable command, not internal module tours.
- Cite a source path, class, or flag only when the reader edits it, passes it, or needs it to locate behavior.
- Verify every CLI command, flag, task ID, environment variable, default, and file path against the code before writing.

## Keep EN and ZH aligned without literal translation

- Update paired English and Simplified Chinese pages in the same change.
- Match section structure, heading levels, fenced code blocks, commands, flags, task IDs, numbers, and links.
- Write Chinese natively from the section plan instead of translating English sentences clause by clause.

## Evidence and media

- Keep 5-step GPU smoke checks (`.github/scripts/gpu_smoke.py`) strictly separate from full-episode task success or real-time benchmark metrics.
- Host README media under `RLinf/misc` pinned to a 40-character commit SHA so `.github/scripts/check_readmes.py` passes offline.
- Never commit private paths, credentials, downloaded USD bundles, or run outputs.
- Read [english.md](english.md), [chinese.md](chinese.md), [glossary.md](glossary.md), and [mistakes.md](mistakes.md) before finalizing edits.
