# Stage: build

- First action: record the BASE commit (current HEAD) in `docs/STATE.md`.
- Work one task at a time, in the order of `docs/PLAN.md`, respecting blocked-by.
- Per task:
  - write a failing test first; for a bug, write a failing reproduction command
  - run it and confirm it fails for the expected reason
  - write the code
  - run the test commands listed in `AGENTS.md` and confirm they pass; if a command is still a `[COMMAND]` placeholder, stop and ask
- Stay inside the plan: touch only the files the task lists.
- Any out-of-plan change goes to `docs/STATE.md` under Decisions and is raised at the next gate.
- Never weaken a test to make it pass.
- After each task update `docs/STATE.md`: Done, Next.
- When every task is done, move to the verify stage.
