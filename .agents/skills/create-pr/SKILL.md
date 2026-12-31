---
name: create-pr
description: "Open a GitHub pull request for RUABench, or fix an existing PR title or body: runs area checks, validates Conventional Commits titles (matching CI), and lints the body against .github/PULL_REQUEST_TEMPLATE.md."
---

# Create a PR

Write the title and body, then run the linter before creating or updating a PR:

```bash
python3 -I .agents/skills/create-pr/lint_pr.py lint \
  --title "fix(task): align instruction with sampled parcel" \
  --body-file /tmp/pr-body.md
```

Exit code `1` means at least one ERROR. The same linter checks an open PR:

```bash
python3 -I .agents/skills/create-pr/lint_pr.py lint --pr <N>
python3 -I .agents/skills/create-pr/lint_pr.py lint --repo Iron-Wph/RUABench --pr <N>
```

Rules come from [CONTRIBUTING.md](../../../CONTRIBUTING.md), [.github/PULL_REQUEST_TEMPLATE.md](../../../.github/PULL_REQUEST_TEMPLATE.md), and the `pr-title` job in [.github/workflows/ci.yml](../../../.github/workflows/ci.yml).

## 1. Gather facts from the diff

```bash
git fetch origin main
git log --oneline origin/main..HEAD
git diff --stat origin/main...HEAD
python3 .agents/skills/route.py check
```

Record concrete details before drafting:

- Touched component (`core`, `env`, `task`, `policy`, `configs`, `cli`, `docs`, `ci`, `skills`, etc.) for the title scope.
- User-visible changes, compatibility impacts, scoring/physics comparability notes, and linked issue (`Fixes #NNN` or `Refs #NNN`).
- Exact commands and outcomes (offline checks, `route.py check`, `test_distribution.sh`, or GPU runs). Keep 5-step smoke checks distinct from full-episode task success or real-time metrics.

## 2. Title format

```text
<type>(<scope>): <description>
```

- **type**: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`, `perf`, `build`, `ci`, `revert` (lowercase).
- **scope**: optional lowercase `[a-z0-9_-]+` (or comma-separated components). Omit rather than using vague scopes such as `new` or `update`.
- **bang**: optional `!` before `: ` for breaking changes.
- **description**: at most 72 characters after `: `, starts with a lowercase ASCII letter `a-z`, imperative mood (`add`, `fix`, `align`), plain ASCII, no trailing period, and no trailing `(#123)`.

## 3. Body template

Generate a clean skeleton directly from `.github/PULL_REQUEST_TEMPLATE.md`:

```bash
python3 -I .agents/skills/create-pr/lint_pr.py template > /tmp/pr-body.md
```

Keep all five headings in order:

| Section | Contents |
| --- | --- |
| `## Description` | Background, motivation, linked issue, compatibility or scoring impact, and main changes (<= 250 words). Required. |
| `## Types of Changes` | Tick matching change types. |
| `## Testing` | Exact offline commands run and results. Warned if empty unless `--docs-only` is passed. |
| `## Manual Verification` | GPU, Isaac Sim, policy-service, or asset runs (task ID, seed, robot, scene, mode, parallel envs, observed outcome), or `Not needed`. |
| `## Checklist` | Tick applicable boxes. Required (at least one checked box). |

Remove `<!-- ... -->` template comments, keep prose flush-left (no uniform leading paste indent), balance code fences, and keep each paragraph on one line for GitHub rendering. Follow [docs/rules/english.md](../docs/rules/english.md).

## 4. Lint, confirm, and create

Run `lint_pr.py lint --title "$TITLE" --body-file /tmp/pr-body.md` (add `--docs-only` for doc-only PRs). Only open or edit a PR on GitHub after the user asks for that action and has reviewed the title and body.

Commits must follow Conventional Commits and carry DCO `Signed-off-by:` (`git commit -s`) matching the human author.

## 5. Fix an existing PR body

```bash
python3 -I .agents/skills/create-pr/lint_pr.py fix --pr <N> --unwrap > /tmp/fixed.md
python3 -I .agents/skills/create-pr/lint_pr.py lint --title "$TITLE" --body-file /tmp/fixed.md
```

Inspect `/tmp/fixed.md` before calling `gh pr edit`. `fix` strips uniform paste indentation and HTML comments and optionally unwraps prose lines; it cannot close an unclosed code fence.
