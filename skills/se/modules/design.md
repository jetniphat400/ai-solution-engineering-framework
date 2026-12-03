# Stage: design

- Read `docs/SPEC.md` and the code the change touches.
- Write an ADR under `docs/adr/` only when all three hold:
  - the decision is hard to reverse
  - there are real alternatives
  - a future reader would be surprised by it
- Otherwise record the decision in one line in `docs/STATE.md` under Decisions.
- Add threat notes to `docs/PLAN.md`, sized to the ASVS level in SPEC (L1 short list, L3 full review).
- For each new screen, list these states: empty, loading, error, partial, ideal.
- Do not start code or tests.
- Standard lane: print no approve line here; continue straight to the plan stage and stop at G2 there.
- Controlled lane: stop at G2 for design, then write the plan for G3.
- Controlled lane only: print the approve line and stop.
