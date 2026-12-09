# Stage: readme

- Update the project `README.md` (create it if missing). Do not write a user guide in another language or training material.
- Cover: what the system does, how to run it, how to test it, known limitations, what changed in this run.
- Take the run and test commands from `AGENTS.md` and the code; mark anything you cannot confirm "unknown". Do not invent commands.
- Take "what changed" from `docs/STATE.md` and the diff against the BASE commit.
- Put the open items from `docs/STATE.md` (Open questions, out-of-plan changes, "not checked") under known limitations.
- Record in `docs/STATE.md` under Evidence which README sections were updated.
- Standard lane: this stage runs before ship, so its result is part of the G4 evidence. Continue to the ship stage.
- Controlled lane: this stage runs after G4. Print `To approve, type exactly: /se approve G5` and stop.
- Then finish with one terminal status and the five-field evidence block.
