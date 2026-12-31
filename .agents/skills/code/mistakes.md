# Mistakes agents make in RUABench code

Check this list before reporting a code change as done.

## Packaging and lazy imports

- Importing `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, or `carb` at module top level, breaking `ruabench list`, `--dry-run`, and CPU CI.
- Adding a `.yaml`, `.json`, `.cpp`, or `.sh` resource under `ruabench/` or `policy/` without matching `[tool.setuptools.package-data]` in `pyproject.toml` (passes in editable checkout, fails in wheel/sdist).
- Writing tests that read files via relative `Path("...")` against `Path.cwd()`, which fails when `test_distribution.sh` executes pytest from a temporary directory with `python -I`.
- Adding a Python directory under `ruabench/` or `policy/` without `__init__.py`.

## Design and contracts

- Adding task-ID, robot-name, or policy-name branches in `ruabench/core/`, `ruabench/env/`, or `ruabench/runner/` instead of putting the difference in `ruabench/task/`, `ruabench/configs/`, or `policy/`.
- Changing observation keys, action units, default timing, or result schemas silently without checking downstream policy adapters and recording migration notes.
- Stacking defensive `hasattr(self, ...)` or `getattr(obj, "field", default)` guards on RUABench's own classes so incomplete mocks or partial initialization do not fail.
- Leaving unused flags, fields, compatibility shims, or `TODO(agent)` placeholders behind.

## Verification and comparability

- Treating a passing 5-step `gpu_smoke.py` run as proof of task success or real-time performance.
- Changing physics, contact, grasping, success predicates, or scoring without comparing before and after on matching seed, layout, robot, hardware, and concurrency.
- Reporting "tests passed" without listing exact commands, hardware/environment, skipped checks, and failures.
- Adding `print()` debugging statements in runtime modules under `ruabench/` or `policy/`.
