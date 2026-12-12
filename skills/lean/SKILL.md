---
name: lean
description: Token-lean working habits for Claude Code. Use when a session runs long (context over ~150k), before a break, before repeating a browser, desktop or game-engine action 4+ times, before a mechanical task that a saved script may already do, before reading a big file, PDF or log, and when delegating bulk reading.
---
# Lean

Most of the cost is not what you write. Every call re-reads the whole context, so cost grows
with context size times number of calls. Keep context small and sessions short. Never cut quality:
full answers, tests and checks stay. Cut repetition, not substance.

1. **One task, one session.** When a task is done, say so and suggest a new session or `/clear`.
   Before a long break with context over 150k, suggest `/compact` first: the prompt cache expires
   (5 min to 1 h) and the next message re-writes the whole context at full price.
2. **Batch repeated actions.** Four or more similar steps that don't depend on looking at the
   previous result go into one batch call (`browser_batch`, `computer_batch`, one `execute_luau`,
   or one Python script) that prints a summary of 30 lines or fewer. Steps that need the last
   screenshot stay step by step.
   Roblox Studio check: one `execute_luau` with the text of
   `${CLAUDE_SKILL_DIR}/../../scripts/roblox/studio_state.luau` (player, UI problems, last errors).
3. **Scripts are memory.** Before a mechanical task (a check, build, export, data fix, browser flow),
   look for a saved script: a hook suggests matches from `SCRIPTS.md`; else grep the project's
   `scripts/SCRIPTS.md` and `~/.claude/context-diet/scripts/SCRIPTS.md`. If one fits, run it. If you do
   a mechanical task of 4+ steps that could come back, write it as a script that takes arguments and
   prints 30 lines or fewer, then add one line to the index:
   ``- `name.py` — what it does. Run: `python path ARGS`. Keys: words the user would say (their languages)``.
   Project-only scripts go in `scripts/`; ones useful anywhere go in `~/.claude/context-diet/scripts/`.
4. **Search before you read.** Grep or Glob first, then Read with offset and limit. PDFs and logs:
   extract to text with a script, then grep. Don't read a file over ~2,000 lines whole.
5. **Delegate reading, keep judgment.** Wide searches and big files go to a cheap subagent
   (`context-diet:worker-read`) that returns `path:line` facts, not file dumps. Check what it returns.
6. **Effort:** high by default; xhigh or max for planning and hard bugs.
7. **After a compaction,** before re-reading files, pull the exact detail from before it:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/recall.py" "<word or regex>"` prints a short index;
   add `--show L<n>` for the full text of the one line you need.
   The handoff note (path given after compaction) lists recent prompts, files changed and open tasks.
8. **Measure, don't guess:** `python "${CLAUDE_SKILL_DIR}/../../scripts/tokscope.py"` shows where
   the tokens went and what each change would save. Judge any add-on by cost per successful task
   (`bench/run.py run --arms`), not by tokens removed: most of the bill is cache, not tool output.
