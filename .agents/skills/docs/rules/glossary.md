# EN / ZH glossary

Keep terms consistent across RUABench English and Simplified Chinese documentation. Code identifiers, CLI flags, environment variables, filenames, and task IDs stay untranslated.

| English | Chinese | Notes |
|---|---|---|
| episode | episode（或“回合”，全文统一） | Do not mix with step / trial |
| step / physics step | 仿真步 / 物理步 | State unit when comparing timing |
| embodiment | 机器人形态 / 本体（全文统一） | Identifiers like `arx5_dual` stay untranslated |
| offline mode | offline 模式 | Simulation time does not track wall-clock inference latency |
| realtime mode | realtime 模式 | Simulation time tracks wall-clock inference latency |
| dwell time | 驻留时间 / dwell | Keep exact config key `required_dwell_s` in code font |
| smoke check (5-step) | 五步启动检查 | Avoid claiming it verifies task success or real-time speed |
| layout | layout / 布局 | Public evaluation suite layout downloaded via `scripts/download_layouts.sh` |
| workcell | 工位 / workcell | Scene arrangement under `assets/scenes/workcells/` |
| catalogue | 任务目录（`catalogue.json`） | Canonical registry of `1..N` tasks |
| policy adapter | 策略适配器 | Code under `policy/{vla,wam,agent}/` |
| observation | 观测 | Preserve exact keys when referencing schemas |
| success criterion / predicate | 成功判定条件 | Distinguish from policy self-reported completion |
