# Common documentation mistakes

Check these items before running `python3 .agents/skills/docs/check.py`:

- Editing `README.md` or `CONTRIBUTING.md` without updating the paired `.zh-CN.md` file (or vice versa).
- Translating English clauses word-for-word into Chinese, leaving redundant “当……时”, “进行”, or “不是……而是……”.
- Adding unpinned `RLinf/misc` image URLs (missing 40-char commit SHA) or redirecting `github.com/.../raw/` links.
- Leaving `/path/to/` examples mixed into copyable commands without clearly labeling placeholders or environment variables.
- Referring to a passing 5-step `gpu_smoke.py` run as task success or real-time performance evidence.
- Leaving `TODO`, `TBD`, or `FIXME` markers in published docs.
- Dropping a heading level or code block from only one language of a paired page.
- Using informal shorthand or filler words (`simply`, `just`, `easily`, `值得注意的是`, `您`, `「」`).
