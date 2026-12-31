---
name: code
description: "RUABench code, tests, scripts, packaging, and CI (ruabench/, policy/, tests/, scripts/, .github/, pyproject.toml, .pre-commit-config.yaml, any .py or .sh file): read before editing, then run read-only checks. Covers RUABench design patterns (extension via registries and configs, optional simulator lazy imports, package-data sync, comparability, minimal defensive checks), AST hygiene checks, Ruff conventions, and offline test design."
paths:
  - ruabench/**
  - policy/**
  - tests/**
  - scripts/**
  - .github/**
  - pyproject.toml
  - .pre-commit-config.yaml
  - "**/*.py"
  - "**/*.sh"
---

# Code

RUABench's design patterns are in [patterns.md](patterns.md), and repository-wide rules live in [AGENTS.md](../../../AGENTS.md). Runtime/env/policy contracts live in [runtime](../runtime/SKILL.md), task catalogue rules live in [tasks](../tasks/SKILL.md), and bilingual documentation rules live in [docs](../docs/SKILL.md).

## Write

1. Find the closest current sibling on `main` (`git log <base> -- <dir>`) so new code follows current interfaces instead of legacy helpers.
2. Extend existing task, config, and policy boundaries instead of adding task-ID, robot-name, or policy-name branches to shared runtime code.
3. Read [patterns.md](patterns.md) for ownership, compatibility, lazy simulator imports, and test design.
4. Keep `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, and `carb` inside the functions or branches that need them so CLI listing, `--dry-run`, and CPU tests work without Isaac Sim.
5. Update `pyproject.toml` `[tool.setuptools.package-data]` whenever adding shipped `.yaml`, `.yml`, `.json`, `.cpp`, or `.sh` assets under `ruabench/` or `policy/`.
6. Review [mistakes.md](mistakes.md) before finishing, then run the check below and relevant offline tests.

## Check

```bash
python3 .agents/skills/code/check.py              # read-only checks on changed files
python3 .agents/skills/code/check.py --fix        # auto-fix via pre-commit or ruff --fix + format
python3 .agents/skills/code/check.py --ci         # repo-wide static checks (init, package-data, lazy imports)
python3 .agents/skills/code/check.py FILE ...
```

Findings use the shared format of [README.md](../README.md#findings):

| Rule | Severity | Reports |
|---|---|---|
| `code/pre-commit` | major | read-only `ruff check` or `ruff format --check` fails (or `pre-commit run --files` fails with `--fix`) |
| `code/init` | major | a directory under `ruabench/` or `policy/` with Python files and no `__init__.py` |
| `code/package-data` | major | a shipped `.yaml`, `.yml`, `.json`, `.cpp`, or `.sh` file under `ruabench/` or `policy/` not matched by `pyproject.toml` `[tool.setuptools.package-data]` |
| `code/lazy-import` | major | a module top-level import of `isaacsim`, `omni`, `pxr`, `isaaclab`, `curobo`, `warp`, or `carb` under `ruabench/` or `policy/` |
| `code/defensive-attr-probe` | major or minor | an added `hasattr` or 3-arg `getattr(..., default)` in `ruabench/` or `policy/` (`major` for `self`, `minor` otherwise — reserve for optional external or runtime-version APIs) |
| `code/frame-hack` | major | an added `sys._getframe`, `inspect.currentframe`, or `inspect.stack` call under `ruabench/` or `policy/` |
| `code/path-layout-hack` | major | an added `Path(__file__)...parents[N]` (`N >= 3`), nested `dirname`, `PYTHONPATH` mutation, or `site-packages` string check under `ruabench/` or `policy/` |
| `code/string-type-sniff` | minor | an added `type(x).__name__` or `__module__` comparison against a string literal |
| `code/signature-sniff` | minor | an added `inspect.signature(...)` call under `ruabench/` or `policy/` |
| `code/cross-private-access` | minor | an added read of another object's `_private` attribute across names (excluding `self`, `cls`, `super()`) |
| `code/no-print` | major | an added `print(...)` call in `ruabench/` or `policy/` outside `ruabench/runner/cli.py`, `ruabench/runner/__main__.py`, `if __name__ == "__main__":`, or `# noqa: T201` |
| `code/cwd-in-test` | minor | an added `Path("relative/...").read_text/open/exists` in `tests/`, which breaks when `test_distribution.sh` runs pytest from a temp dir |
| `code/shell-syntax` | critical | a changed `.sh` file that fails `bash -n` |
| `code/public-content` | major | `.github/scripts/check_public_content.py` fails when present in the checkout |

Review what a script cannot verify:

- [ ] No new task-ID, robot-name, or policy-name special cases leaked into shared runtime or runner modules.
- [ ] Observations, action units, timing constraints, defaults, and output schemas remain compatible, or the breaking change and migration path are documented.
- [ ] Every new function, flag, config key, or field has a real non-test caller, and changes stay focused on one scope.
- [ ] Offline tests exercise real behavior (not just mocks), pass outside the source tree (`test_distribution.sh` runs pytest with `python -I` from a temp dir), and fail without the fix.
- [ ] Comments explain contracts, invariants, and non-obvious physical or numerical assumptions without narrating mechanics or fix history.

## Verify

Run the CPU checks matching CI (`.github/scripts/README.md`):

```bash
uvx ruff@0.17.8 check .
uvx ruff@0.17.8 format --check .
uv build --python 3.11
bash .github/scripts/test_distribution.sh wheel
bash .github/scripts/test_distribution.sh sdist
bash .github/scripts/test_distribution.sh extras
```

Distinguish offline CPU checks and 5-step GPU smoke checks (`.github/scripts/gpu_smoke.py`) from full-episode task success or real-time benchmark metrics.
