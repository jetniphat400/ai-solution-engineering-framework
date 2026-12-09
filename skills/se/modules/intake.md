# Stage: intake

- Do the G0 contract from SKILL.md. Stop at G0 and wait for the hook to confirm.
- After G0 (fast lane): no SPEC, design, plan, readme or ship stage. Write a failing test first, make the change, run the test commands from `AGENTS.md` (tests must pass), then end with the Finish block from SKILL.md and tell the user to run `/se archive`.
- After G0 (standard, controlled): use the headings already in `docs/SPEC.md`; if the file is missing, create it with the same headings.
- Fill `docs/SPEC.md`:
  - each requirement gets at least one testable acceptance criterion
  - Out of scope: list what is excluded
  - ASVS level L1, L2 or L3, with the reason
  - PDPA: yes or no, with the reason; if yes, list the personal data fields
- Mark every unresolved item "unknown" and ask; do not fill it with a guess.
- Update `docs/STATE.md`: Request, Lane, Stage, Open questions.
- Summarize SPEC in 10 lines or fewer.
- Print `To approve, type exactly: /se approve G1` and stop.
