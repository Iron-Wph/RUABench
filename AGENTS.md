# AGENTS.md

This file tells coding agents how to build, test, and change RUABench so that the result passes CI and review. `CLAUDE.md` is a symlink to it, and [`.gemini/settings.json`](.gemini/settings.json) loads it for Gemini CLI. Repository contribution rules live in [CONTRIBUTING.md](CONTRIBUTING.md), writing guidance lives in the docs skill rules (`.agents/skills/docs/rules/`), and step-by-step workflows live under `.agents/skills/`. When this file disagrees with the code, the code is right; fix this file in the same change.

RUABench evaluates time-sensitive robotic manipulation tasks in NVIDIA Isaac Sim and Isaac Lab. It binds simulation time to inference latency, runs offline and realtime evaluations against VLA, WAM, and agent policies, and packages the task definitions, configs, and runtime as `ruabench-robotics`.

## Working with a human submitter

- A human submits and answers for every change. Push, open or edit PRs and issues, and post review comments only when the user asks for that action and has seen the content.
- Before starting a fix or feature, search open PRs and issues for overlap (`gh pr list --repo RLinf/RUABench --search "<keywords>"`) and tell the user about conflicts.
- When a requirement is ambiguous or a constraint blocks the change, stop and ask. Do not leave `TODO(agent)` or similar placeholders in code; record known limitations in the PR description.
- Report exact commands, hardware, environment, failures, and skipped checks. Keep a 5-step GPU smoke check distinct from full-episode task success or real-time metrics.

## Setup and commands

Use Python 3.11 and `uv` for local checks (CI pins `ruff@0.17.8` and `pre-commit==4.6.2`):

```bash
uv venv --python 3.11 .venv-dev && source .venv-dev/bin/activate
uv pip install pre-commit==4.6.2
pre-commit install
```

Run lint, format, README, packaging, and distribution checks without Isaac Sim:

```bash
uvx ruff@0.17.8 check .
uvx ruff@0.17.8 format --check .
python3 .github/scripts/check_readmes.py
uv build --python 3.11
bash .github/scripts/test_distribution.sh wheel   # also: sdist, extras
```

Install editable for CLI, task, and config checks (no scene assets required for `--dry-run`):

```bash
uv pip install -e .
python -m ruabench list
python -m ruabench eval vla pi05 --task C-TR-01 --scene warehouse --seed 42 \
  --mode offline --output runs/pick-parcel-offline --dry-run
python -m ruabench run --task C-TR-01 --check-config   # needs RUABENCH_USD_ASSETS
```

Run GPU startup checks on an isolated clean checkout with allocated GPU and USD assets (`.github/scripts/README.md`):

```bash
source .venv-isaac/bin/activate
export REVIEWED_SHA=<40-char-commit-id> CUDA_VISIBLE_DEVICES=0 RUABENCH_USD_ASSETS=/path/to/assets
python .github/scripts/gpu_smoke.py --sha "$REVIEWED_SHA" --output outputs/smoke-01
```

Check touched areas through the skill router before reporting a change as done:

```bash
python3 .agents/skills/route.py list
python3 .agents/skills/route.py check
python3 .agents/skills/route.py check --ci
```

## Repository map

- `ruabench/core/` – shared config loading, clock, geometry, language, layout, resource paths, task contracts, types, WebSocket client, and native C++ helpers (`ruabench/core/native/`).
- `ruabench/env/` – simulation runtime, session, task env wrapper, world, camera rendering, observation assembly, motion planner (`curobo`), robot definitions, and scene loading.
- `ruabench/runner/` – CLI (`ruabench` entry point in `cli.py`), argument and config resolution, evaluation launcher, recording, rollout, parallel runner, scoring batch, interactive console, and VLA adapter.
- `ruabench/task/` – task base class, `catalogue.json`, `registry.py`, task implementations (`family/`), per-task configs (`config/`), and shared clutter/declarations (`shared/`).
- `ruabench/configs/` – default runtime, simulation, scene, devices, cuRobo, camera, rendering, and robot YAML configs.
- `policy/` – policy adapters and launch scripts (`common/`, `vla/`, `wam/`, `agent/rpent/`).
- `scripts/` – install, asset/layout download scripts, and the Skydive console (`scripts/skydive/`).
- `tests/` – offline CPU and distribution tests (`test_catalogue.py`, `test_readmes.py`, and others).
- `.agents/skills/` – shared agent skills, static checkers, and skill tests (`.agents/skills/tests/`).
- `.github/` – CI workflow (`workflows/ci.yml`), PR/issue templates, and check scripts (`check_readmes.py`, `test_distribution.sh`, `gpu_smoke.py`).

## Rules CI and reviewers enforce

- **Optional simulator dependencies.** Keep `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, and `carb` out of module top-level imports under `ruabench/` and `policy/`. Import them inside the function or branch that needs them so `ruabench list`, `--dry-run`, and CPU tests work without Isaac Sim.
- **Package data stays in sync.** `pyproject.toml` sets `include-package-data = false`. Every shipped `.yaml`, `.json`, `.cpp`, or `.sh` asset under `ruabench/` or `policy/` must match `[tool.setuptools.package-data]`, and `.github/scripts/test_distribution.sh` tests the built wheel and sdist outside the source tree.
- **Package layout and Ruff.** Every directory with Python files under `ruabench/` and `policy/` has an `__init__.py`. Code passes Ruff lint (`E`, `F`, `I`, `W`, `RUF013`, `UP006`, line length 100, Python 3.11) and `ruff format`.
- **Task consistency.** Task entries live in `ruabench/task/catalogue.json` with contiguous numbers `1..N`, unique `task_id`, valid `class` path, `task.yaml`, and sibling `language.yaml`. Keep instruction, sampled objects, success criteria, and shared embodiment variants aligned.
- **Comparability and compatibility.** Preserve policy observations, action units, timing, defaults, and output formats unless the change explicitly documents migration. For physics, contact, grasping, success-criteria, scoring, or real-time-limit changes, compare before and after with the same seed, layout, robot, hardware, and concurrency.
- **No defensive bloat or silent stubs.** Do not add `hasattr` or 3-arg `getattr(..., default)` probes on RUABench's own objects to appease incomplete mocks or partial init; reserve them for optional external or runtime-version APIs. Use explicit types and data structures instead of brittle string heuristics.
- **Assets and secrets.** Keep downloaded USD scenes, checkpoints, run outputs, credentials, and private paths out of git. Record source, version, and license when adding assets.
- **Comments and logging.** Keep comments concise and focused on contracts, invariants, and non-obvious physical/numerical reasons. Avoid adding `print()` calls in new runtime code under `ruabench/` or `policy/` outside CLI output (`ruabench/runner/cli.py`).

## Commits, PRs, and writing

- Use Conventional Commits (`<type>(<scope>): <description>`, optional `!` for breaking changes) and DCO sign-off (`git commit -s`) matching the human author's Git identity. The `commit-msg` hook enforces both locally via `commit-check`.
- PR titles keep the description after `: ` at most 72 characters, lowercase imperative, plain ASCII, with no trailing period. Use the `create-pr` skill to fill `.github/PULL_REQUEST_TEMPLATE.md` and run `python3 -I .agents/skills/create-pr/lint_pr.py lint --title "<title>" --body-file <body.md>`.
- Keep project writing plain and direct following [english.md](.agents/skills/docs/rules/english.md) and [chinese.md](.agents/skills/docs/rules/chinese.md). Update paired English and Chinese docs together, writing Chinese natively instead of translating sentence by sentence.

## Skills

Skills live in `.agents/skills/<name>/SKILL.md`, and `.claude/skills` symlinks to `../.agents/skills` ([.agents/skills/README.md](.agents/skills/README.md)). Read an area skill before editing files it owns.

| Files | Skill |
|---|---|
| Code, tests, scripts, packaging, and CI: `ruabench/`, `policy/`, `tests/`, `scripts/`, `.github/`, `pyproject.toml`, `.pre-commit-config.yaml`, any `.py` or `.sh` file | `code` |
| Runtime, env, runner, and policy adapters: `ruabench/env/`, `ruabench/runner/`, `policy/` | `runtime` |
| Docs: `README.md`, `README.zh-CN.md`, `CONTRIBUTING.md`, `CONTRIBUTING.zh-CN.md`, `docs/`, `scripts/skydive/README*.md` | `docs` |
| Tasks and configs: `ruabench/task/`, `ruabench/configs/`, `ruabench/core/{task_contract,clock,language,layout}.py` | `tasks` |

| Task | Skill |
|---|---|
| Open a PR, or fix a PR title or description | `create-pr` |
| Review a PR (or local diff), or post review comments when asked | `review-pr` |

Before reporting a change as done, run `python3 .agents/skills/route.py check` and fix every critical or major finding, or explain why it stays.

## Maintaining agent instructions

- This file loads on every agent request. Keep it under 200 lines and record only rules that apply across the repository.
- Put area-specific rules in `.agents/skills/<area>/` and keep canonical files only under `.agents/skills/` so Codex, Cursor, Claude Code (`.claude/skills`), and Gemini CLI (`.gemini/settings.json`) share the same source.
- Check every path, command, and symbol you add against the repository.
