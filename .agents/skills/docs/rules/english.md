# Writing English

Write like one engineer explaining RUABench to another: direct, concrete, and readable on the first pass. These rules apply to Markdown docs, PR descriptions, review comments, and commit messages.

## Voice

- Use plain English, present tense, and active voice ("The runner steps the simulator", not "The simulator is stepped by the runner").
- Address the reader as "you" and use imperative instructions ("Run `python -m ruabench list`", "Set `RUABENCH_USD_ASSETS`").
- Lead with what changed or what the reader gets, then give the step or evidence.
- Reserve "may" and "might" for genuine uncertainty.

## Words to cut

- Fillers: `simply`, `just`, `easily`, `obviously`, `basically`, `it is worth noting`, `please note`, `importantly`.
- Hype or machine phrasing: `seamlessly`, `powerful`, `robust`, `comprehensive`, `cutting-edge`, `state-of-the-art`, `leverage`, `crucial`, `pivotal`, `delve`, `showcase`, `unlock`, `empower`.
- Wordy frames: write `to` instead of `in order to`, `can` instead of `is able to` or `allows you to`.
- Time words that drift: avoid `currently`, `new`, `now`, or `recently` when a version or direct behavior statement works.

## Constructions to avoid

- Negative-contrast framing ("not A, not B, but C") when you can state directly what something does.
- Trailing benefit clauses ("..., ensuring reliable execution"). State the concrete result or remove it.
- Announcement sentences ("In this section, we will..."). Start directly with the content.
- Keeping paragraphs hard-wrapped in PR descriptions and review comments; use one line per paragraph for GitHub Markdown rendering.
