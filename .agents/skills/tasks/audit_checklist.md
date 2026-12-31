# Physics, success-predicate, and comparability audit checklist

Use this template in the PR description or review whenever a change touches physics, contact, grasping, initial poses, success criteria, scoring, or real-time deadlines.

## 1. Change scope

- Affected task IDs (and any `source_task_id` / embodiment variants):
- Parameters or predicate logic changed:
- Whether prior leaderboard or layout results remain comparable (`yes` / `no`, and why):

## 2. Success-predicate verification

- **Positive cases**: target placed cleanly inside the valid region satisfies the predicate after physical settling and required dwell time (`required_dwell_s`).
- **Negative cases**: near-miss placements (wrong object, outside tolerance, hovering/unsettled, released early before dwell completes, or tipped orientation) fail the predicate.
- **Instruction alignment**: `language.yaml` (`description` and `instructions`), sampled objects, and the predicate all refer to the same target and goal.

## 3. Offline vs realtime collider check

- Check initial spawned poses and resting orientations under both offline and realtime collider packs (avoid unstable narrow-edge spawns that tip under realtime colliders, as in `B-TOOLBOX-01` / PR `#28`).

## 4. Before / after comparison table

Fill with identical `seed`, `layout`, `robot`, `hardware`, and `concurrency`:

| Task | Mode | Seed / Layout | Robot | Hardware / Concurrency | Before | After | Verdict |
|---|---|---|---|---|---|---|---|
| `<ID>` | `offline` / `realtime` | `<seed>` / `<layout>` | `<robot>` | `<GPU / N>` | `<metric>` | `<metric>` | `pass` / `changed` |

Keep 5-step `gpu_smoke.py` evidence separate from full-episode task success and real-time timing intervals.
