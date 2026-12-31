# Mistakes agents make in RUABench code

Check this list before reporting a code change as done.

## Packaging, paths, and lazy imports

- Importing `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, or `carb` at module top level, breaking `ruabench list`, `--dry-run`, and CPU CI.
- Adding a `.yaml`, `.json`, `.cpp`, or `.sh` resource under `ruabench/` or `policy/` without matching `[tool.setuptools.package-data]` in `pyproject.toml` (passes in editable checkout, fails in `wheel`/`sdist`).
- Using `Path(__file__).resolve().parents[N]` (`N >= 3`), nested `os.path.dirname`, or `PYTHONPATH` mutations that break when installed in `site-packages`.
- Writing tests in `tests/` that read `Path("ruabench/...")` relative to `Path.cwd()`, which fails when `test_distribution.sh` executes `python -I -m pytest` from a temporary directory.
- Adding a Python directory under `ruabench/` or `policy/` without `__init__.py`.

## Real RUABench bugs to remember

- **Renamed downstream adapter names** (`#17`): `policy/vla/pi05_wave01/server.py` referenced stale `rbench_cuda` after the adapter package was renamed to `ruabench_cuda`. Always grep all consumers across `policy/` and `ruabench/` after a rename.
- **Installer missing sandbox binary verification** (`#13`): `scripts/install.sh` provisioned an RPent revision that required `nono` without installing or smoke-testing the worker binary. When bumping a pinned runtime dependency, verify the actual runtime path it executes.
- **Evaluation layout loading mismatch** (`#22`): `--suite` failed to consume the directory layout produced by `scripts/download_layouts.sh`. Verify producer scripts and consumer flags together end to end.
- **Physics-dependent initial poses** (`#28`): in `B-TOOLBOX-01`, pliers stayed upright under offline settling yet tipped 86–91° under realtime collider packs. Verify initial contact geometry under both offline and realtime colliders.

## Design and contracts

- Adding task-ID, robot-name, or policy-name branches in `ruabench/core/`, `ruabench/env/`, or `ruabench/runner/` instead of putting the difference in `ruabench/task/`, `ruabench/configs/`, or `policy/`.
- Changing observation keys, action units, default timing, or result schemas silently without checking downstream policy adapters and recording migration notes.
- Stacking defensive `hasattr(self, ...)` / `getattr(obj, "field", default)` guards, `sys._getframe` tricks, `type(x).__name__` string checks, or cross-module `other._attr` access instead of fixing ownership or the interface.
- Leaving unused flags, fields, compatibility shims, or `TODO(agent)` placeholders behind.

## Verification and comparability

- Treating a passing 5-step `gpu_smoke.py` run as proof of task success or real-time performance.
- Changing physics, contact, grasping, success predicates, or scoring without comparing before and after on matching seed, layout, robot, hardware, and concurrency.
- Reporting "tests passed" without listing exact commands, hardware/environment, skipped checks, and failures.
- Adding `print()` debugging statements in runtime modules under `ruabench/` or `policy/`.
