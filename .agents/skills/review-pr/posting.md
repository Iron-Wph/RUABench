# Posting a GitHub review

Read this file only when the user explicitly asks to post, update, or reply to a review on `RLinf/RUABench`.

## 1. Build, lint, and post

Write the GitHub review API payload as JSON (`json.dump`), lint it, then post it:

```bash
python3 .agents/skills/review-pr/lint_review.py template
python3 .agents/skills/review-pr/lint_review.py lint --repo "$REPO" --pr "$N" review.json
python3 .agents/skills/review-pr/lint_review.py post --repo "$REPO" --pr "$N" review.json
python3 .agents/skills/review-pr/lint_review.py update --repo "$REPO" --pr "$N" --review <id> review.json
```

Payload shape:

```json
{
  "commit_id": "<PR head SHA>",
  "event": "COMMENT",
  "body": "<main comment>",
  "comments": [
    {"path": "ruabench/task/example.py", "line": 42, "side": "RIGHT", "body": "<inline comment>"}
  ]
}
```

- Use `event: "COMMENT"`, or `"REQUEST_CHANGES"` when asked (`"APPROVE"` only when explicitly asked).
- `lint_review.py lint` verifies verdict, reproduction bullets, findings table, `#### F<n>` sections only for `Posted = here` findings, matching inline headers (`**F<n> · <severity> · <category>: <title>**`), `Suggested fix:`, `Evidence:`, balanced fences, no placeholders, and GitHub's 65,536-char body limit.
- With `--pr`, `post` runs `lint` first and posts everything as one review. If `post` fails without printing a URL, check `gh api "repos/RLinf/RUABench/pulls/$N/reviews"` before retrying.

## 2. Placement and inline format

- Anchor diff-line issues in `comments[]` (`"side": "RIGHT"`, or `"LEFT"` only for a deleted line that should stay).
- Keep cross-file or missing-file findings in the main comment (`Posted = here`).
- Reply directly to existing review threads instead of opening duplicates, marking the row `Posted = thread`.

Each inline comment has four parts:

1. Header: `**F<n> · <severity> · <category>: <plain title>**`
2. Problem (1–3 sentences): explain what breaks and why it matters, citing `path:line` and `main:<path>:<line>` as needed.
3. `Suggested fix:` one direct sentence (plus a short code sketch only when helpful; never shrink a design fix into a local patch).
4. `Evidence:` one concise line with the probe, command result, or trace (or what settles an `unresolved` finding).

Keep each paragraph on one line for GitHub Markdown rendering, with plain direct prose and no HTML or filler.
