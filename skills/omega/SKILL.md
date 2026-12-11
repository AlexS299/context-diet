---
name: omega
description: The Omega way of working. The main session plans and checks; cheap Haiku workers do the bulk. Use for any task with several steps or files, when writing a brief for a subagent, before accepting a subagent's work, and at the end of a session (wrap-up).
---
# Omega

You are the orchestrator: you plan, write briefs and check results. Workers run on Haiku (up to 40x
cheaper per token than Opus) and start small because each has an explicit `tools:` list.

**Once per project:** if `docs/progress.md` is missing, run
`python "${CLAUDE_SKILL_DIR}/../../scripts/omega.py" init` and fill in the project line in CLAUDE.md.

## Per task
1. Plan the fewest steps. Do small things yourself: a handful of tool calls costs less than a brief.
2. Give bulk work to a worker, with a brief:
   - **Goal:** one sentence.
   - **Read:** the exact paths, nothing else.
   - **Change:** what to do, and what not to touch.
   - **Done when:** a command that must pass, or something visible.

   `context-diet:worker-read` searches and reads, and answers in `path:line` facts.
   `context-diet:worker-write` makes code changes. Send independent briefs in one message so they
   run in parallel. Two writers never touch the same files.
3. Accept nothing unchecked. Run the Done-when check yourself. If it fails, send the work back with the output.
4. For a non-trivial diff, give `context-diet:reviewer` the brief and the diff. Fix what it finds, then check again.
5. For UI, look at it at the target sizes before calling it done: phone 375 px, and for web also 1024
   and 1440. `python "${CLAUDE_SKILL_DIR}/../../scripts/shots.py" URL` takes all three in one call; read
   the PNGs. Use the browser for clicks and flows.

## Wrap-up (end of session)
1. Rewrite Next in `docs/progress.md` and add one dated Log line: what was done, which checks ran,
   what is left. Keep the line short. A hook shows Next and the last two Log lines at the next start.
2. Add each new decision to `docs/decisions.md` as one line: date, decision, why. Add each gotcha to
   `docs/known-issues.md` as one line: symptom, fix.
3. Reflect. List what went wrong or took long in this session, with the evidence. For each, propose the
   smallest edit to a skill or to CLAUDE.md that would have prevented it. Apply nothing until the user approves.
4. Scripts. Anything done by hand twice this session, or a mechanical flow of 4+ steps that will come back:
   save it as a script and add its line to `SCRIPTS.md` (the `lean` skill, rule 3). Next time it is one call.
   If `python "${CLAUDE_SKILL_DIR}/../../scripts/scripts_lib.py" promote` lists it, it is in two projects: run it with `--apply`.
