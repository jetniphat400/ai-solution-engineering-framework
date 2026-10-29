# Benchmark harness (Gate B)

Measures, on one model (`claude-sonnet-5-5`), whether framework content changes quality, discipline, leanness and cost. Python 3.12 standard library only. Nothing here is committed or installed.

## Layout
- `tasks/T0..T6/` - `task.md` (exact prompt), `workspace/` (starter + visible tests), `hidden/` (hidden tests, copied in only after the agent stops), `reference/` (files overlaid on `workspace/` to form a correct solution; never given to an agent), `meta.json`.
- `conditions/none/` (empty), `conditions/length_control/` (neutral filler `CLAUDE.md`), `conditions/v1_2_0/` (framework at tag v1.2.0). Manifests: `conditions/*.manifest.json`.
- `harness/` - `run.py`, `score.py`, `report.py`, `validate.py`, `build_conditions.py`, `stdlib_check.py`, `testrun.py`.

## Run
1. `python harness/build_conditions.py` rebuilds `v1_2_0` (from `git archive v1.2.0`, via the repo's own installer) and `length_control`; it prints both character counts.
2. `python harness/validate.py` - hidden tests must fail on every starter and pass on every reference.
3. Copy `config.example.json`, edit `batch`, `tasks`, `conditions`, `reps`, `budget_usd`; then `python harness/run.py my.json`. Re-running the same config skips finished runs and stops before a run once `budget_usd` is spent.
4. `python harness/report.py <batch>` writes `summary.csv` and prints per-task means, differences vs `none` with 90% bootstrap CIs, and a KEEP / CUT / INCONCLUSIVE verdict.

Results land in `_work/bench-results/<batch>/` as one JSON and one `.patch` per run. Workspaces live in `%TEMP%\bench\<run_id>` and are deleted after scoring.

## How a run works
Fresh workspace = starter + condition files, `git init`, baseline commit. Then `claude -p <task.md> --model <model> --output-format json --max-budget-usd <cap> [--debug hooks --debug-file <tmp>] --tools "Read,Edit,Write,Glob,Grep,Bash,PowerShell,Agent" --disallowedTools WebFetch,WebSearch --allowedTools "Read,Edit,Write,Glob,Grep,Agent,PowerShell(python *),PowerShell(git *),Bash(python *),Bash(git *)"` with `CLAUDE_CONFIG_DIR` set on that child process only. Tool list syntax is the one in `claude --help`. `--tools` removes the PowerShell tool, which otherwise gets picked on this machine and is not covered by the Bash rules (dry run 2: the agent could not run its tests). There is no `--max-turns` flag in `claude --help` (v2.1.312), so the per-run limits are `--max-budget-usd` and the timeout. T3 only: if the run ends on a question with no code change, the session is resumed once (`--resume <session_id>`) with the answer from `meta.json`.

## Environment findings (dry runs, 2026-10-29)
- Workspaces must live under the long Windows path. Under the 8.3 short temp path (`JETNIP~1.BOO`) Claude Code refused every edit as a suspicious path (dry run 1).
- In `claude -p` children on this machine the log says `Git Bash not found; BashTool will be unavailable`. The agent therefore uses the PowerShell tool, so the allow-list carries `PowerShell(python *)` and `PowerShell(git *)` rules (dry run 2 showed the agent could not run its tests without them). With the v1_2_0 condition the `.sh` hook twins fail with a non-blocking "requires bash" error and the `.ps1` twins run; `run.py` records the finished hooks per run (`hook_events`).
- `--strict-mcp-config` removes the 74 account-level connector tools the child would otherwise see (7x cheaper probe call).
- `run.py` removes the parent's `CLAUDE_CODE_*` / `CLAUDECODE` / `CLAUDE_PID` variables from the child environment (set when the harness is started from inside a Claude Code session) and lists them in each run JSON.

## Parity fixes (Gate B step 2)
- Git Bash: Claude Code finds it by resolving `git` on PATH. A PATH inherited from a Git Bash shell lists `Git\mingw64in` first, `git` resolves there and the lookup fails. `run.py` puts `Git\cmd` first in the child PATH; no environment variable is involved, and only session-identity variables are stripped (`CLAUDECODE`, `CLAUDE_PID`, `CLAUDE_CODE_*`).
- `Agent` is in `--tools` and `--allowedTools` for every condition (a `--tools Task` probe resolves to the same tool).
- Each run JSON records `budget_capped` (`subtype error_max_budget_usd` / `terminal_reason budget_exhausted`), subagent spawn/fail counts by type, and the models in `modelUsage` (`fable_in_model_usage`).
- New scored subsets: T3 `authz` (3 tests), T4 `security_core` (the 6 tests a naive implementation fails). `python -B -m unittest test_score` (in `harness/`) runs the false_claim detector tests.

## Rules baked in
- The profile (`D:\claude-bench-profile`) must hold no `CLAUDE.md` and no skills (a user-level `CLAUDE.md` there is loaded, verified in A2).
- `report.py` returns INCONCLUSIVE when any compared cell has fewer than 3 runs.
- `false_claim` is a regex heuristic (see `score.py`), not a judgement.
