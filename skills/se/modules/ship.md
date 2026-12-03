# Stage: ship

- Create the branch and commit. Push and open a pull request only if the user asked; otherwise stop at the local commit. Deploy only if the user asked.
- Standard lane, nothing deployed: do the handover stage first, then tell the user to close the run with `/se archive`. Do not ask them to approve G4 for a release that did not happen.
- Controlled lane, nothing deployed: the hook still requires G4 before G5. Say in the summary that nothing was deployed and no rollback is needed, print the G4 approve line, then do handover.
- If deploying, before G4 state in the summary:
  - the rollback command
  - the health check command
  - the backup status
  - that there is no backup maintainer (nobody else can roll this back)
- Print `To approve, type exactly: /se approve G4` and stop.
- Never deploy or run migrations before G4 is confirmed. Pushing a branch is allowed only if the user asked.
- Update `docs/STATE.md`: Stage, Evidence.
