---
name: review-pr
description: "Reviews a RUABench pull request, re-review, or local diff for correctness, comparability, design, and reuse: runs preflight consumer analysis and area checks (code, runtime, docs, tasks), supports --repo, diff-hunk validation, golden_bugs.json, and reports concise deduplicated findings with evidence."
---

# Review a PR

Produce one concise, deduplicated review matching `lint_review.py template` plus `### Inline comments` and `## Check summary (not posted)`. Never edit or push the PR branch; post to GitHub only when the user asks ([posting.md](posting.md)). For an explicitly requested local diff review, compare against `origin/main` and stop before posting.

Area checks live in [code](../code/SKILL.md), [runtime](../runtime/SKILL.md), [docs](../docs/SKILL.md), and [tasks](../tasks/SKILL.md). Read [code/patterns.md](../code/patterns.md) and [reference.md](reference.md) before step 2.

## 1. Set up

Cross-reference against `RLinf/RUABench:main` (or pass `--repo Iron-Wph/RUABench` when reviewing a fork PR):

```bash
N=<PR number>
REPO=RLinf/RUABench
REMOTE=$(git remote -v | awk '/github\.com[:\/]RLinf\/RUABench(\.git)? \(fetch\)/ {print $1; exit}')
git fetch "$REMOTE" main "pull/$N/head:pr-$N"
BASE="$REMOTE/main"; PR_HEAD="pr-$N"
SKILLS="$(git rev-parse --show-toplevel)/.agents/skills"

gh pr view "$N" --repo "$REPO" --json title,body,author,headRefOid,commits,files
gh pr checks "$N" --repo "$REPO"
git log --oneline "$BASE..$PR_HEAD"
git diff --stat "$BASE...$PR_HEAD"
```

Check out `$PR_HEAD` in a separate worktree for automated checks and verification. On Round 2+ re-reviews, inspect earlier reviews and open inline threads first, verify every claimed fix directly in code, keep carried-forward open threads as `Posted = thread`, and list resolved earlier findings in the verdict.

## 2. Read the code for design first

Before script output narrows focus, inspect the PR goal, diff stat, closest `main` siblings (`git log "$BASE" -- <dir>`), and changed product files:

- **Core, env, runner, policy**: single scope, clean lifecycle/cleanup ownership, no task-ID/robot-name/policy-name branches in shared code, lazy simulator imports, explicit types instead of string heuristics, preserved observation/action/timing contracts.
- **Tasks and configs**: aligned `catalogue.json`, `task.yaml`, `language.yaml`, implementation, and shared embodiment variants (`source_task_id`); explicit comparability evidence using [tasks/audit_checklist.md](../tasks/audit_checklist.md) for physics, contact, grasping, success-criteria, scoring, or deadline changes.
- **Packaging, CI, and docs**: `pyproject.toml` `[tool.setuptools.package-data]` sync, wheel/sdist safety outside the source tree, EN/ZH Markdown parity, copyable commands, and clear separation between 5-step smoke and full-episode results.

## 3. Run preflight, area checks, and CI audit

In the PR worktree, run (on Round 2+ re-reviews, pass `--since <last_reviewed_sha>` to `preflight.py`):

```bash
python3 "$SKILLS/review-pr/preflight.py" --base "$BASE"
python3 "$SKILLS/route.py" list --base "$BASE"
python3 "$SKILLS/route.py" check --ci --base "$BASE"
python3 -I "$SKILLS/create-pr/lint_pr.py" lint --repo "$REPO" --pr "$N"
```

For an unpushed local branch, pass `--title` and `--body-file` to `lint_pr.py`.

Check CI logs (`gh pr checks "$N" --repo "$REPO"`). When a PR adds or changes a user-facing workflow and host hardware/assets are available, delegate reproduction to a **fresh read-only agent (never a fork)** following only user docs without opening `ruabench/` or `policy/` source files; keep bounded startup checks distinct from full-episode success. On Round 2+ re-reviews, if a module appears in `churn_hotspots` or accumulates a second round of patches inside earlier fixes, pause local patching and propose a root-cause design simplification.

## 4. Check beyond the diff

Use [reference.md](reference.md) across five axes:

1. **Untouched consumers**: audit `preflight.py`'s `untouched_consumers` (symbols, CLI flags, `RUABENCH_*` env vars) and grep `ruabench/`, `policy/`, `tests/`, `scripts/`, `.github/`, and docs.
2. **Parallel paths and defaults**: check offline vs realtime, single vs parallel runner, single vs dual embodiments, policy adapters, and EN/ZH docs.
3. **Host assumptions and failure paths**: no Isaac Sim installed, `python -I` outside repo root, missing `RUABENCH_USD_ASSETS`, subprocess crash during render/planner startup, idempotent teardown.
4. **Repo-wide claims**: verify claims such as "all tasks updated" or "behavior unchanged" with a script instead of sampling.
5. **Checker coverage**: verify CI scripts, `package-data` globs, and skill checks still match any renamed paths or schemas.

## 5. Verify findings and pick root-cause fixes

Drop speculative candidates below 80% confidence. Group related symptoms in the same module into one `design` finding rather than posting stacked local patches.

- **Status**: `confirmed`, `unresolved` (needs missing hardware/assets/intent — state what settles it), or `dismissed` (omit silently).
- **Severity**: per [README.md § Findings](../README.md#findings).
- **Categories** (ordered within severity): `correctness`, `design`, `reuse`, `tests`, `docs`, `docs-style`, `style`.

## 6. Report and post

Run `python3 "$SKILLS/review-pr/lint_review.py" template` for the main comment, followed by `### Inline comments` and `## Check summary (not posted)`. Stop before posting unless the user asks to post, update, or reply on GitHub ([posting.md](posting.md)). When editing this skill or its failure catalog, run `python3 "$SKILLS/review-pr/eval_review.py" validate`.
