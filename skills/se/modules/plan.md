# Stage: plan

- Read `docs/SPEC.md` and the design notes.
- Fill `docs/PLAN.md`.
- Task 1 is a thin end-to-end tracer bullet through every layer touched.
- Every task lists:
  - files to create or change
  - backend tests
  - frontend tests
  - blocked-by (task numbers or "none")
- Agree the seams first: API contract, data shapes, module boundaries. Write them at the top of PLAN.
- Every SPEC acceptance criterion maps to at least one task.
- Keep tasks small enough to review on their own.
- Update `docs/STATE.md`: Stage, Next.
- Summarize in 10 lines or fewer.
- Standard lane: print `To approve, type exactly: /se approve G2` and stop.
- Controlled lane: print `To approve, type exactly: /se approve G3` and stop.
