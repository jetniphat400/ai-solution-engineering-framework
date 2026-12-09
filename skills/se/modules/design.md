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
- Standard lane: no gate and no approve line; continue straight to the plan stage.
- Controlled lane: print `To approve, type exactly: /se approve G2` and stop; the plan then goes to G3.
