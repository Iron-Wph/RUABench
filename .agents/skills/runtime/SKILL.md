---
name: runtime
description: "RUABench runtime, environment, runner, and policy adapters (ruabench/env/, ruabench/runner/, policy/): read before modifying observation assembly, camera rendering, cuRobo planning, subprocess lifecycle, timing, or policy adapters, then run offline checks. Enforces silent-exception guards, lazy simulator imports, and subprocess timeouts."
paths:
  - ruabench/env/**
  - ruabench/runner/**
  - policy/**
---

# Runtime, Environment, and Policy Adapters

This skill covers the layers executing episodes and talking to policies: `ruabench/env/` (camera rendering, observation assembly, cuRobo planner, robot models, scene sync), `ruabench/runner/` (CLI, evaluation launcher, recording, rollout, parallel runner, VLA adapter), and `policy/` (`common/`, `vla/`, `wam/`, `agent/rpent/`).

## Write

1. Trace callers across offline and realtime modes, single and parallel runners, and affected policy adapters before changing observation keys, action units, timestamps, or defaults.
2. Keep render workers, cuRobo IPC subprocesses, sockets, and temp directories owned by one component with idempotent teardown on both normal exit and startup failure.
3. Preserve explicit failures: avoid bare `except:` or silent `except Exception: pass` blocks, and give external `subprocess.run` / `check_output` calls explicit `timeout=` limits so CI and workers do not hang.
4. Keep `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, and `carb` lazily imported inside functions or branches.
5. After renaming an external package or adapter contract (as in PR `#17`, `rbench_cuda` → `ruabench_cuda`), grep all of `policy/` and `ruabench/`.

## Check

```bash
python3 .agents/skills/runtime/check.py             # changed env/runner/policy files
python3 .agents/skills/runtime/check.py --ci        # repo-wide lazy-import check
python3 .agents/skills/runtime/check.py FILE ...
```

| Rule | Severity | Reports |
|---|---|---|
| `runtime/lazy-import` | major | top-level import of optional simulator packages (deduplicated with `code/lazy-import` in `route.py check`) |
| `runtime/no-bare-except` | major | added bare `except:` or silent `except Exception: pass/continue` |
| `runtime/subprocess-timeout` | minor | added `subprocess.run` / `check_output` / `check_call` without `timeout=` |

Review what a script cannot check:

- [ ] Observation keys, coordinate frames, units, and timestamps remain consistent across render workers, observation assembly, and policy adapters.
- [ ] Startup failure inside render workers, planner IPC, or policy servers cleans up earlier spawned subprocesses and releases sockets/GPU resources.
- [ ] Realtime mode still binds simulation time to wall-clock inference latency without altering offline mode defaults.
- [ ] Producer scripts (such as `scripts/download_layouts.sh`) and runner flags (`--suite`) match end to end (as in PR `#22`).
