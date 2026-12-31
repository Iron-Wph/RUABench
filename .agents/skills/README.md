# Project skills

This directory is the single source for RUABench's project skills. Codex, Cursor, and Gemini CLI discover `.agents/skills/` directly (and [`.gemini/settings.json`](../../.gemini/settings.json) instructs Gemini CLI to load [AGENTS.md](../../AGENTS.md)). Claude Code discovers the same skills through the directory symlink `.claude/skills -> ../.agents/skills`, and `CLAUDE.md` symlinks to [AGENTS.md](../../AGENTS.md). Edit skills only here and give each skill a folder whose name matches the `name` in its `SKILL.md`.

## Area skills and workflow skills

An area skill owns part of the repository. It tells an agent what to read before editing those files and checks the change afterwards, so the same rules apply while writing and reviewing code.

| Skill | Owns |
|---|---|
| [code](code/SKILL.md) | code, tests, scripts, packaging, and CI: `ruabench/`, `policy/`, `tests/`, `scripts/`, `.github/`, `pyproject.toml`, `.pre-commit-config.yaml`, any `.py` or `.sh` file |
| [runtime](runtime/SKILL.md) | runtime, env, runner, and policy adapters: `ruabench/env/`, `ruabench/runner/`, `policy/` |
| [docs](docs/SKILL.md) | `README.md`, `README.zh-CN.md`, `CONTRIBUTING.md`, `CONTRIBUTING.zh-CN.md`, `docs/`, `scripts/skydive/README.md`, `scripts/skydive/README.zh-CN.md` |
| [tasks](tasks/SKILL.md) | `ruabench/task/`, `ruabench/configs/`, `ruabench/core/{task_contract,clock,language,layout}.py` |

A workflow skill acts on a pull request and reuses the area skills.

| Skill | Does |
|---|---|
| [create-pr](create-pr/SKILL.md) | writes and lints a PR title and description against `.github/PULL_REQUEST_TEMPLATE.md` |
| [review-pr](review-pr/SKILL.md) | reviews a PR (or selected local diff), runs area checks, and posts a review only when asked |

## The area skill contract

Every area skill follows the same shape so `route.py`, `create-pr`, and `review-pr` work with any of them without special cases.

- **`paths:`** in the frontmatter is a YAML block list of globs relative to the repository root (`*` stays in one directory, `**` spans directories; quote patterns starting with `*`). Claude Code and Cursor load the skill when working on matching files, and `route.py` reads the same list. Codex and Gemini CLI ignore this extra field.
- **`ci_triggers:`** (optional) is a YAML block list of globs outside `paths:` that trigger the area's `--ci` static gate when no file in `paths:` changed.
- **`description`** opens with the files and action, because clients truncate long descriptions from the end.
- **Write** lists what to read before editing and links to canonical rules.
- **Check** is `check.py`, invoked as `python3 .agents/skills/<area>/check.py [--base REF] [--all-lines] [--ci] [FILE ...]`. With no file arguments it checks files differing from the merge base of `--base` (including uncommitted and untracked files). Every `check.py` is strictly read-only by default; pass an explicit flag such as `--fix` when rewriting files. Line findings count only on added lines unless `--all-lines` is passed.
- **Verify** (optional) documents offline checks or GPU smoke runs.

## Findings

Checks print one finding per line, most severe first, then a summary line:

```text
<severity> <path>[:<line>] <rule>: <message>
```

Severity scale shared across checks and PR reviews:

- **critical**: wrong results, crash, data loss, broken existing path or package build, or invalid syntax/config.
- **major**: violation of an area rule, broken contract, missing parity/test/package-data entry, or unrunnable workflow. It must be resolved before merge.
- **minor**: local cleanup such as wording, style, or a narrow warning. It should be improved but does not block.

A check exits 1 when it reports any critical or major finding. If a step cannot run due to a missing optional tool, it prints `skipped:` and the reason.

## Route a change

[route.py](route.py) maps changed files to owning areas and runs their checks:

```bash
python3 .agents/skills/route.py list          # touched areas, SKILL.md to read, and files
python3 .agents/skills/route.py check         # run each touched area's check
python3 .agents/skills/route.py check --ci    # also run every area's repo-wide CI gate
```

Both take `--base REF`. Unowned files are listed as unrouted. Skills load from the checkout containing `route.py`, while the repository under check is the current working directory.

## Add a skill

Create `.agents/skills/<name>/SKILL.md` (`.claude/skills/<name>` resolves automatically through the directory symlink), update the tables here and in [AGENTS.md](../../AGENTS.md), and add offline CPU tests under `.agents/skills/tests/`. Set `sys.dont_write_bytecode = True` before importing sibling helpers so `.agents/skills/` stays free of `__pycache__/`. An area skill must also declare `paths:` and ship `check.py` built on `route.check_parser`, `route.select`, and `route.report`.

## If a skill is not recognized

Clients discover skills at session start, so restart the client after adding or renaming one. Any agent can also read `SKILL.md` directly by path and follow it.
