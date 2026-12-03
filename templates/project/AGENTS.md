# Project instructions

## Commands
Replace every placeholder before starting work.

- Install: `[COMMAND]`
- Run: `[COMMAND]`
- Test backend: `[COMMAND]`
- Test frontend: `[COMMAND]`
- Lint: `[COMMAND]`

## Boundaries
Always:
- Write a failing test before code.
- Validate input at every trust boundary and use parameterized queries.
- Read configuration from environment variables or a config file; use named constants.
- Update `docs/STATE.md` as work progresses.

Ask first:
- New dependency, new service or new external system.
- Database schema change, data deletion or any irreversible action.
- Anything touching login, permissions, money or personal data.
- Changes outside the approved plan.

Never:
- Commit secrets, tokens or `.env` files.
- Edit `.se/`, `.claude/settings*.json`, `.claude/hooks/` or `.claude/se-models.json`.
- Weaken or delete a test to make a check pass.
- Guess business, permission or data rules.

## Architecture decisions
Hard-to-reverse decisions live in `docs/adr/`. Read them before changing structure.

## Data safety (PDPA)
- List the personal data this project stores in `docs/SPEC.md` (field, purpose, retention).
- Do not log personal data. Do not copy production data into tests or fixtures.
- Deleting or exporting personal data needs an explicit approval.

## Tests
- Backend: `[PATH OR PATTERN]`. Frontend: `[PATH OR PATTERN]`.
- Every acceptance criterion in `docs/SPEC.md` has at least one test.

## Conventions
[LIST HUMAN-APPROVED RULES: NAMING, LAYOUT, STYLE. LEAVE EMPTY IF NONE.]

## Gotchas
[LIST SURPRISES THAT COST TIME: ODD SETUP STEPS, FLAKY TESTS, TRAPS.]

## Docs
- `docs/STATE.md`: current run state.
- `docs/SPEC.md`: requirements and acceptance criteria.
- `docs/PLAN.md`: tasks and seams.
- `docs/adr/`: decision records.

## Workflow
Use `/se <request>` for any non-trivial work. Approve each gate by typing the exact line the agent prints. Close a finished run with `/se archive`.

## Completion status
End with exactly one status and the evidence supporting it:

- `DONE_VERIFIED`
- `CONDITIONAL_PASS`
- `REPLAN_REQUIRED`
- `REQUIREMENT_AMBIGUOUS`
- `SECURITY_BLOCKED`
- `ENVIRONMENT_UNAVAILABLE`
- `NEEDS_HUMAN`
