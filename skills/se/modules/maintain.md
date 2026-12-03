# Stage: maintain

- Used for `/se maintain <request>`. Runs before intake.
- Read the code the request affects, and its tests.
- Reproduce the problem or the current behaviour with a failing reproduction command, run through the shell. Record the command and its output in `docs/STATE.md` under Evidence.
- Do not create or edit any file outside `docs/` at this stage; the hook blocks it until G0 and the pre-code gates pass.
- Write the failing regression test as the first step of build task 1.
- If it cannot be reproduced, say so and ask; do not guess a cause.
- Then do the G0 contract from SKILL.md, naming the reproduction as the starting point.
- Continue with the intake stage after G0.
