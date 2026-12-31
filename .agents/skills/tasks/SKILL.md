---
name: tasks
description: "RUABench tasks, catalogue, and configs (ruabench/task/, ruabench/configs/, ruabench/core/{task_contract,clock,language,layout}.py): read before adding or editing a task, config, success predicate, or timing rule, then run offline checks and driver preflight. Verifies catalogue.json numbering, task.yaml/language.yaml alignment, defaults config refs, parameter ranges, AST class definitions, source_task_id links, and YAML placeholders without Isaac Sim."
paths:
  - ruabench/task/**
  - ruabench/configs/**
  - ruabench/core/task_contract.py
  - ruabench/core/clock.py
  - ruabench/core/language.py
  - ruabench/core/layout.py
---

# Tasks and Configs

Every benchmark task connects four pieces: `ruabench/task/catalogue.json`, its implementation under `ruabench/task/family/`, `task.yaml`, and sibling `language.yaml` under `ruabench/task/config/`. Packaging coverage for YAML/JSON files is checked by [code](../code/SKILL.md) (`code/package-data`), and success/physics audits follow [audit_checklist.md](audit_checklist.md).

## Write

1. Start from the closest current entry on `main`, such as `C-TR-01` (`ruabench/task/config/target_selection/pick_parcel_single/`).
2. Keep `catalogue.json` numbers contiguous (`1..N`), `task_id` values unique, `config` pointing to `task.yaml`, and `class` formatted as `module.path:ClassName`. When registering a dedicated embodiment variant, set `source_task_id` to an existing catalogue entry and check shared variants.
3. Align `language.yaml` (`description` and `instructions`), sampled objects, and success criteria so they refer to the same target and goal.
4. Check `defaults.realtime_rendering` and `defaults.robot` paths resolve under `ruabench/configs/`, and keep `*_range` ordered `[min, max]` with positive dwell durations.
5. Verify initial object poses under both offline and realtime colliders (for example, `#28` caught pliers tipping 86–91° under realtime colliders in `B-TOOLBOX-01`).
6. Document comparability impacts using [audit_checklist.md](audit_checklist.md) whenever physics, contact, grasping, success criteria, scoring, or real-time deadlines change.

## Check

```bash
python3 .agents/skills/tasks/check.py             # changed task/config files + catalogue
python3 .agents/skills/tasks/check.py --ci        # full repo-wide catalogue + defaults + range gate
python3 .agents/skills/tasks/check.py FILE ...
```

When `PyYAML` is unavailable in the active Python, `check.py` prints `skipped:` for full YAML parsing and still validates `catalogue.json`, file existence, AST class definitions, `source_task_id`, and placeholders.

| Rule | Severity | Reports |
|---|---|---|
| `tasks/catalogue` | critical or major | invalid `catalogue.json` JSON/schema, duplicate or non-contiguous `number`, duplicate `task_id`, missing `task.yaml`, missing `language.yaml`, missing class module, or missing class definition in AST |
| `tasks/source-task` | major | `source_task_id` referencing an unknown `task_id` |
| `tasks/yaml-syntax` | critical | changed `.yaml` or `.yml` file that fails `yaml.safe_load` |
| `tasks/task-config` | major | `task.yaml` `task_id` mismatch against its `catalogue.json` entry |
| `tasks/defaults-ref` | major | non-`scene` `defaults.*` YAML reference in `task.yaml` missing under `ruabench/configs/` |
| `tasks/param-range` | major | inverted `[min, max]` `*_range` (`min > max`) or non-positive `*dwell*` value in `task.yaml` |
| `tasks/language` | major | `language.yaml` missing non-empty `description` or non-empty `instructions` entries |
| `tasks/placeholder` | major | added `/path/to/` or `TODO`/`TBD`/`FIXME` placeholders inside task or config YAML files |

## Verify

Use [driver.py](driver.py) for read-only catalogue inspection and exact command previews (no Isaac Sim required):

```bash
python3 .agents/skills/tasks/driver.py list
python3 .agents/skills/tasks/driver.py show C-TR-01
python3 .agents/skills/tasks/driver.py dry-run C-TR-01
python3 .agents/skills/tasks/driver.py check-config C-TR-01
python3 .agents/skills/tasks/driver.py smoke-cmd --sha "$REVIEWED_SHA"
```

Pass `--run` to `dry-run` or `check-config` only inside an environment with `ruabench` installed (`check-config` also needs `RUABENCH_USD_ASSETS`). For simulation changes on an allocated GPU host (`.github/scripts/README.md`), run the printed `gpu_smoke.py` command. A passing 5-step smoke verifies startup, rendering evidence, and cleanup only; report full-episode success outcomes and real-time timing intervals separately.
