# RUABench code and design patterns

These patterns keep RUABench fast to test on CPU, safe to package as `ruabench-robotics`, and comparable across benchmark revisions.

## Generalize; do not special-case

Shared runtime code (`ruabench/core/`, `ruabench/env/`, `ruabench/runner/`) should operate on task, robot, and policy contracts rather than branching on specific task IDs, embodiment names, or model names. Put task-specific geometry, sampling, and success criteria under `ruabench/task/`, robot defaults under `ruabench/configs/robots/`, and policy protocol glue under `policy/`.

Example: dedicated robot entries in `ruabench/task/catalogue.json` declare `source_task_id` and `embodiment` so `ruabench/task/registry.py` (`source_task_id`, `task_for_embodiment`) routes variants declaratively instead of branching on task IDs inside the runner.

## Preserve behavior and comparability

Trace callers across offline and realtime evaluation, CLI (`ruabench list`, `run`, `eval`, `metrics`), parallel runners, and policy adapters (`policy/vla/`, `policy/wam/`, `policy/agent/`) before changing an interface or default. Keep observation fields, action units, clock coupling, and saved result schemas stable unless the PR explicitly names the breaking change and migration path. Any change affecting contact, grasping, success criteria, scoring, or real-time limits needs a before/after comparison under matching seed, layout, robot, hardware, and concurrency.

## Keep simulator imports lazy

CPU CI runners, wheel/sdist tests, `ruabench list`, and `--dry-run` do not have Isaac Sim installed. Import `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, and `carb` inside the function or branch that runs simulation or planning. Do not add top-level imports of these packages under `ruabench/` or `policy/`.

## Keep package data explicit

`pyproject.toml` sets `include-package-data = false`. Every `.yaml`, `.yml`, `.json`, `.cpp`, or `.sh` resource read at runtime from `ruabench/` or `policy/` must match `[tool.setuptools.package-data]` (for example, `ruabench.core.native` declares `["*.cpp"]` and `ruabench.task` declares `["catalogue.json", "config/*/*/*.yaml", "shared/clutter/*.yaml"]`). Validate packaging from outside the checkout with `.github/scripts/test_distribution.sh`.

## Clear ownership and no unnecessary protection code

Give each subprocess, render worker, socket, and temp directory one owner with deterministic cleanup on both success and startup failure. Validate external inputs (CLI flags, YAML configs, network/endpoint payloads) once at the owning boundary. Inside RUABench, trust established contracts instead of adding `hasattr` or 3-arg `getattr(..., default)` probes on internal objects, inspecting call frames, mutating `PYTHONPATH`, or reaching into another object's `_private` attributes.

## Explicit structures over heuristics

Use config fields, enums, dataclasses, and registry lookups instead of parsing error strings, matching `type(x).__name__`, or sniffing `inspect.signature` parameter names. Keep public APIs minimal and hide internal tuning knobs behind sensible defaults.

## Code style and logging

- Match `pyproject.toml`: Python 3.11 syntax, line length 100, Ruff checks `E`, `F`, `I`, `W`, `RUF013`, and `UP006`.
- Avoid adding `print()` in runtime modules under `ruabench/` or `policy/`; reserve stdout printing for CLI entry points (`ruabench/runner/cli.py`, `ruabench/runner/__main__.py`) and `if __name__ == "__main__":` blocks.
- Keep comments short and concrete: document contracts, physical units, frame conventions, tolerances, and non-obvious invariants (as in `ruabench/task/config/target_selection/pick_parcel_single/task.yaml`, which records exact cavity dimensions and tolerances). Leave fix history in commit messages and PR descriptions.

## Offline tests

- Keep tests runnable on CPU without Isaac Sim or downloaded USD assets unless the test specifically targets GPU smoke.
- Remember `.github/scripts/test_distribution.sh` runs `python -I -m pytest ... "$root/tests"` from a temporary directory outside the repository root. Resolve repo files via `Path(__file__).resolve()`, as `tests/test_catalogue.py` uses `registry.task_config_path(...)` and `tmp_path` rather than relative `Path("...")`.
- Prefer real objects and temp fixtures over mock-heavy wiring. Never weaken product code or existing assertions just to make a test pass.
