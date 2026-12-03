# Stage: verify

- Run the backend and frontend test commands from `AGENTS.md` (a `[COMMAND]` placeholder means stop and ask); record the output summary.
- For an app, exercise the running app with the bundled `/verify` or `/run` skill; record what you saw.
- Spawn `independent-reviewer` on the diff against the BASE commit in `docs/STATE.md`, and against the SPEC acceptance criteria. Do not set `model`.
- Collect findings as Must, Should and Nice, plus a "not checked" list.
- Any Must blocks completion: fix it, re-run the tests, re-run the review.
- Write the results to `docs/STATE.md` under Evidence.
- Standard lane: continue to ship. Controlled lane: continue to ship, then handover.
- Do not claim DONE_VERIFIED without the evidence above.
