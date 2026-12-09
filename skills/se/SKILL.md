---
name: se
description: "Gated engineering workflow. Use /se <request> for new work, /se maintain <request> for changes to existing code. Hooks enforce approval gates G0-G5 before code edits."
disable-model-invocation: true
---

# /se

## Commands
- `/se <request>`: start a run. `/se maintain <request>`: start a run on existing code.
- `/se`: show the current run state. `/se archive`: close the run.
- `/se approve G<n>`: approve a gate. G0 also carries the lane: `/se approve G0 <fast|standard|controlled>`.

## Every turn
1. Read `.se/state.json` (read only; never write it).
2. Read only the current stage module: `${CLAUDE_SKILL_DIR}/modules/<stage>.md`.
3. Write outputs under `docs/` and update `docs/STATE.md`.
4. At a gate: summarize in 10 lines or fewer, print `To approve, type exactly: /se approve G<n>`, and stop.
5. After the hook confirms an approval, continue to the next stage without further prompts.

## Stages and gates
| Stage | fast | standard | controlled |
|---|---|---|---|
| intake (after maintain, for /se maintain) | G0 | G0, then G1 | G0, then G1 |
| design | none | no gate | G2 |
| plan | none | no gate | G3 |
| build | none | no gate | no gate |
| verify | none | no gate | no gate |
| readme | none | no gate, before ship | G5, after ship |
| ship | none | G4 | G4 |

Fast lane: G0, then build and verify only (see Lane selection). Standard lane has three human checks: G0 (intent, lane, answers), G1 (SPEC) and G4 (final verification); design and plan run after G1 with no gate. G4 is always required before the run is closed, deployed or not; deploy or migrate only after G4 and only if the user asked. The G4 one-page evidence package is specified in the verify module. Standard lane closes with `/se archive` after G4.

## G0 contract
- Restate the request in 1 to 3 lines.
- Propose a lane with confidence (high, medium or low) and a one-line reason, using the lane rules below.
- Blocking questions: only where a wrong guess could cause harm or be hard to undo: authorization or permissions, personal data, money, deletion or other irreversible actions, external systems, or acceptance criteria that cannot be inferred. At most 5, each with a recommended answer.
- Assumptions: everything else. State the default you will use as a plain sentence with no question mark, labelled verified, inferred or unknown.
- If there are no blocking questions, write exactly "No blocking questions."
- End with `To approve, type exactly: /se approve G0 <proposed lane>`, using the lane you proposed.
- Later gates carry no lane: `/se approve G<n>`.

## Lane selection
- fast: the change is small and touches none of the blocking categories above, no data-model or schema change, no migration and no deploy.
- controlled: it involves personal data, money, deletion, authorization changes, production, or anything irreversible.
- standard: everything else.
- Fast lane after G0: build and verify only (tests must pass), then end with the Finish block and tell the user to run `/se archive`. No SPEC, design, plan or readme stage.

## Modules
`intake`, `design`, `plan`, `build`, `verify`, `ship`, `readme`, `maintain`. Load one at a time.

## Subagents
Never set `model` on a subagent; the hook sets it.

## Never
- Never touch `.se/`, `.claude/settings*.json`, `.claude/hooks/` or `.claude/se-models.json`.
- Never claim a gate is approved unless the hook says so.
- Never guess business, permission or data rules; ask.
- Never change the lane silently.
- If a hook blocks you, quote the message and stop.

## Finish
Applies to every final message of a turn in the fast, standard or controlled lane when files outside `docs/` and `.se/` changed that turn, including a turn that stops at a gate (use NEEDS_HUMAN while waiting for approval). The Stop hook blocks the message otherwise. Turns that only change `docs/` or `.se/` need no block.

End the message with these six lines, as plain lines (no table), each field with a non-empty value:
- `Terminal status: <STATUS>` with exactly one of `DONE_VERIFIED`, `CONDITIONAL_PASS`, `REPLAN_REQUIRED`, `REQUIREMENT_AMBIGUOUS`, `SECURITY_BLOCKED`, `ENVIRONMENT_UNAVAILABLE`, `NEEDS_HUMAN`.
- `Command or procedure: <value>`
- `Result: <value>`
- `Pass or fail: <value>`
- `Evidence location: <value>`
- `Remaining risk: <value>`

Do not write any other status token on a line of its own or after "Terminal status" elsewhere in the message.
