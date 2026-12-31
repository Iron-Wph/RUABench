# RUABench PR review checklist

Checklist for steps 2–4 of [SKILL.md](SKILL.md), ordered by finding category. Cross-reference `main` via `git show "$BASE:<path>"` and cite `path:line` on `$PR_HEAD` (plus `main:path:line` when comparing against baseline).

## correctness

- [ ] **Physics, task logic, and boundaries**: off-by-one, wrong coordinate frame or unit, dwell/timer boundary, empty or missing optional config, first/last step, and reset determinism.
- [ ] **Timing and real-time clock**: inference latency binding, timeout handling, wall-clock vs simulation-time consistency, and parallel environment scheduling.
- [ ] **Lifecycle and cleanup**: orphaned render/cuRobo subprocesses on startup failure, non-idempotent close/stop, leaked sockets or temp directories.
- [ ] **Outcome semantics**: 5-step `gpu_smoke.py` checks startup, rendering evidence, and cleanup only; never treat smoke pass or clean exit as task success or real-time performance.
- [ ] **Compatibility**: observations, action units, defaults, CLI flags, and result schemas preserve contracts across offline/realtime modes and policy adapters (`vla/`, `wam/`, `agent/`).
- [ ] **Consumer sweep**: verify `preflight.py`'s `untouched_consumers` across `ruabench/`, `policy/`, `tests/`, `scripts/`, `.github/`, and docs.

## design

- [ ] **Contain special cases**: keep task-specific logic in `ruabench/task/`, robot settings in `ruabench/configs/`, and policy glue in `policy/`; avoid branching on task IDs or robot names in shared runtime code.
- [ ] **Optional dependencies**: no top-level imports of `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, or `carb` under `ruabench/` or `policy/`.
- [ ] **Root causes over patches**: avoid defensive `hasattr`/`getattr(..., default)` probes on internal objects, brittle string heuristics, unused flags, or extra retry branches papering over unclear ownership.
- [ ] **Single scope**: split unrelated subsystem changes into separate PRs.

## reuse

- [ ] Reuse existing config/registry/geometry/layout/timing helpers in `ruabench/core/` and shared fixtures in `ruabench/task/shared/`; cite `main:<path>:<line>` when pointing to an existing helper.

## tests

- [ ] Offline CPU tests fail without the change and pass when run via `python -I` from outside the source tree (`.github/scripts/test_distribution.sh`).
- [ ] New shipped `.yaml`, `.yml`, `.json`, `.cpp`, or `.sh` files match `pyproject.toml` `[tool.setuptools.package-data]`.
- [ ] Physics, contact, grasping, success-criteria, scoring, or real-time-limit changes report before/after comparison on matching seed, layout, robot, hardware, and concurrency.

## docs and docs-style

- [ ] Paired EN/ZH Markdown files update together with matching sections, commands, flags, task IDs, and numbers.
- [ ] Relative links resolve, `RLinf/misc` image URLs stay SHA-pinned, and writing follows [english.md](../docs/rules/english.md) and [chinese.md](../docs/rules/chinese.md).
- [ ] New assets document source, version, and license; no private paths, credentials, USD files, or run outputs enter git.

## style

- [ ] Ruff lint/format clean (`line-length = 100`, Python 3.11), `__init__.py` present, no added runtime `print()` outside CLI output, valid Conventional Commit subjects and DCO `Signed-off-by:`, and valid PR title/body (`lint_pr.py`).
