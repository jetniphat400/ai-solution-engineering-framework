# Stage: ship

- Create the branch and commit. Push and open a pull request only if the user asked; otherwise stop at the local commit. Deploy only if the user asked.
- Print the G4 evidence package from `docs/STATE.md` (format in the verify module), then `To approve, type exactly: /se approve G4`, and stop.
- G4 is always required, whether or not anything is deployed. If nothing is deployed, say so and that no rollback is needed.
- If deploying, before G4 state in the summary:
  - the rollback command
  - the health check command
  - the backup status
  - that there is no backup maintainer (nobody else can roll this back)
- Never deploy or run migrations before G4 is confirmed, and only if the user asked. Pushing a branch is allowed only if the user asked.
- After G4, standard lane: do any requested deploy, finish with the terminal status, and tell the user to close the run with `/se archive`.
- After G4, controlled lane: continue to the readme stage, then G5.
- Update `docs/STATE.md`: Stage, Evidence.
