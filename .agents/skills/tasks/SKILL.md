---
name: tasks
description: "RUABench tasks, catalogue, and configs (ruabench/task/, ruabench/configs/, ruabench/core/{task_contract,clock,language,layout}.py): read before adding or editing a task, config, success predicate, or timing rule, then run offline checks. Verifies catalogue.json numbering, task.yaml/language.yaml alignment, AST class definitions, source_task_id links, and YAML placeholders without Isaac Sim."
paths:
  - ruabench/task/**
  - ruabench/configs/**
  - ruabench/core/task_contract.py
  - ruabench/core/clock.py
  - ruabench/core/language.py
  - ruabench/core/layout.py
---

# Tasks and Configs

Every benchmark task connects four pieces: `ruabench/task/catalogue.json`, its implementation under `ruabench/task/family/`, `task.yaml`, and sibling `language.yaml` under `ruabench/task/config/`. Packaging coverage for YAML/JSON files is checked by the [code](../code/SKILL.md) skill (`code/package-data`).

## Write

1. Start from the closest current entry on `main`, such as `C-TR-01` (`ruabench/task/config/target_selection/pick_parcel_single/`).
2. Keep `catalogue.json` numbers contiguous (`1..N`), `task_id` values unique, `config` pointing to `task.yaml`, and `class` formatted as `module.path:ClassName`. When registering a dedicated embodiment variant, set `source_task_id` to an existing catalogue entry and check shared variants.
3. Align `language.yaml` (`description` and `instructions`), sampled objects, and success criteria so they refer to the same target and goal.
4. Keep `pyproject.toml` `[tool.setuptools.package-data]` matching any new config directory or asset suffix.
5. Document comparability impacts when changing physics, contact, grasping, success criteria, scoring, or real-time deadlines.

## Check

```bash
python3 .agents/skills/tasks/check.py             # changed task/config files + catalogue
python3 .agents/skills/tasks/check.py --ci        # full repo-wide catalogue validation
python3 .agents/skills/tasks/check.py FILE ...
```

The checker runs offline without Isaac Sim. When `PyYAML` is unavailable in the active Python, it prints `skipped:` for full YAML parsing and still validates `catalogue.json`, file existence, AST class definitions, `source_task_id`, and placeholders.

| Rule | Severity | Reports |
|---|---|---|
| `tasks/catalogue` | critical or major | invalid `catalogue.json` JSON/schema, duplicate or non-contiguous `number`, duplicate `task_id`, missing `task.yaml`, missing `language.yaml`, missing class module, or missing class definition in AST |
| `tasks/source-task` | major | `source_task_id` referencing an unknown `task_id` |
| `tasks/yaml-syntax` | critical | changed `.yaml` or `.yml` file that fails `yaml.safe_load` |
| `tasks/task-config` | major | `task.yaml` `task_id` mismatch against its `catalogue.json` entry |
| `tasks/language` | major | `language.yaml` missing non-empty `description` or non-empty `instructions` entries |
| `tasks/placeholder` | major | added `/path/to/` or `TODO`/`TBD`/`FIXME` placeholders inside task or config YAML files |

Review what a script cannot verify:

- [ ] Instructions, sampled objects, and success conditions identify the exact same target and terminal outcome.
- [ ] All robot/embodiment variants sharing the implementation (`source_task_id`) were checked for regressions.
- [ ] Any physics, contact, grasping, scoring, or real-time-limit change includes before/after comparison notes with matching seed, layout, robot, hardware, and concurrency.
- [ ] New assets document source, version, and license, and no downloaded USD files or run outputs are committed.

## Verify

Offline checks without Isaac Sim:

```bash
python -m ruabench list
python -m ruabench eval vla pi05 --task C-TR-01 --scene warehouse --seed 42 \
  --mode offline --output runs/pick-parcel-offline --dry-run
python -m ruabench run --task C-TR-01 --check-config   # requires RUABENCH_USD_ASSETS
```

For simulation changes on an allocated GPU host (`.github/scripts/README.md`), run:

```bash
python .github/scripts/gpu_smoke.py --sha "$REVIEWED_SHA" --output outputs/smoke-01
```

A passing 5-step smoke verifies startup, rendering evidence, and cleanup only. Report full-episode success outcomes and real-time timing intervals separately.
