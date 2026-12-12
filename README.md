<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
    <img src="assets/banner-light.svg" alt="context-diet: measure where your Claude Code tokens go, cut what loads on every call, keep the quality" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/AlexS299/context-diet/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/AlexS299/context-diet/actions/workflows/tests.yml/badge.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <img alt="no dependencies" src="https://img.shields.io/badge/dependencies-none-2ea44f">
  <img alt="Claude Code plugin" src="https://img.shields.io/badge/Claude%20Code-plugin-d97757">
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  &nbsp;·&nbsp; <a href="README.he.md">עברית</a>
</p>

**Most of what Claude Code costs is not the answers. It is re-reading the same context on every call.**

Every API call sends the whole context again: the system prompt, the description of every skill,
agent and tool you have installed, and the whole conversation so far. The prompt cache makes each
re-read cheap, but you pay for it on every call, and a long session makes hundreds of calls.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/spend-dark.svg">
  <img src="assets/spend-light.svg" alt="Where the spend goes: 57% re-reading the context, 28% writing it to the cache, 14% model output" width="640">
</picture>

So the levers are **how big the context is** and **how many calls carry it**, not shorter answers.
context-diet measures both on your own transcripts, trims what you never use (reversibly), stops
long sessions from snowballing, and gives Claude a way of working, **Omega**: the expensive model plans
and checks, and cheap Haiku workers do the bulk. All in one plugin.

## Quick start

```bash
git clone https://github.com/AlexS299/context-diet && cd context-diet
python scripts/tokscope.py                        # 1. where your tokens go, and what each fix would save
python scripts/context_audit.py plan              # 2. what loads on every call vs. what you used in 60 days
python scripts/context_audit.py apply plan.json   # 3. archive the unused (nothing is deleted)
python scripts/context_audit.py setup             # 4. auto-compact sized to your baseline + the lean statusline
python scripts/omega.py init ~/code/my-project    # 5. per project: the Omega rules + progress docs
```

Then, inside Claude Code, add the skills, the hooks and the cheap workers:

```
/plugin marketplace add AlexS299/context-diet
/plugin install context-diet@context-diet
```

Start a new session afterwards: Claude Code reads these lists only when a session starts.
Updates don't arrive on their own: Claude Code auto-updates only Anthropic's official marketplaces. In your first session after installing, Claude asks once whether to turn auto-update on for context-diet and does it if you say yes. You can also turn it on in `/plugin` → Marketplaces → context-diet → Enable auto-update, or update by hand with `/plugin marketplace update context-diet`. The scripts in your clone update with `git pull`.
Undo anything with `python scripts/context_audit.py restore`, or bring back one item with `restore --only <name>`.
Python 3.9+, standard library only, no network calls. Windows, macOS and Linux.

## What's inside

| Piece | What it does | Why it matters |
|---|---|---|
| **`tokscope`** | Reads your local transcripts: spend by type and model, the fixed context per call, context size, session length, cold-cache rebuilds. Then it replays your own calls to show what each change would have saved. `compare DATE` measures before and after; `card` makes a shareable PNG: what each change would save, or with `--since DATE` your real before and after. | You can't cut what you don't measure. |
| **`context_audit`** | Lists every skill, agent, command and plugin that is described in every request, with its size and how often you used it. Archives the unused ones; `restore` puts them back byte for byte. Also reports the text each hook adds to your sessions, and flags the same text paid twice (report only). | The list grows quietly. Mine went from 39k to 141k tokens per call in seven months. |
| **`setup`** | Sets `autoCompactWindow` to your heavier sessions' fixed baseline + 150k (at least 200k) and installs the statusline. It refuses to run before the diet. `tokscope` warns when an existing window is too small. | Above a fat baseline, a compact window compacts again and again and saves nothing. |
| **statusline** | `Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 59m` and a warning before the cache goes cold. After the diet it adds `diet −38%/prompt`, measured on your own transcripts once there are 50 prompts and 3 days to measure. | 14% of my spend went on rebuilding a cache that had expired during a break. |
| **handoff hook** | Before a compaction and at session end it writes a note: recent prompts, files changed, open tasks. After a compaction it puts a short excerpt back. At the start of a session it shows the project's `docs/progress.md` Next and last two log lines (about 400 tokens). No LLM calls. | A compaction drops detail, and a new session shouldn't start from zero. |
| **`recall.py`** | Greps the session transcript, including the part from before the compaction. A short index first, then `--show L<n>` for the one line you need. | Get the exact line back instead of re-reading whole files. |
| **`lean` skill** | Seven working habits in under 30 lines: batch repeated actions, search before reading, delegate bulk reading, compact before a break. | The habits that keep the context small. |
| **`omega` skill, `omega.py init`** | The work method: plan, brief, delegate, check, review, and a wrap-up at session end that updates the docs and proposes skill edits for your approval. `init` adds the rules to a project's `CLAUDE.md` and creates `docs/progress.md`, `decisions.md` and `known-issues.md`. | Bulk work on a model that costs up to 40x less per token, and nothing is accepted until its check passes. |
| **`worker-read`, `worker-write`, `reviewer`** | Haiku agents with an explicit `tools:` list: one reads and answers in `path:line` facts, one makes a code change and runs its check, one reviews a diff against its brief. | Measured on my machine: an agent without `tools:` starts at 108k tokens, one with it at 17k. |
| **`repeats.py`** | Finds runs of browser, desktop and game-engine calls and tool sequences that repeat across sessions, with their cost. Shows tool names and command words only, unless you pass `--show`. `--draft N` turns a repeated sequence into a starting script. | Tells you which work to turn into a script. |
| **script hooks** | One names a saved script when your prompt matches its `SCRIPTS.md` line. The other nudges after four browser, desktop or Roblox calls in a row. | A script turns a 10-call flow into one call, every time after the first. |
| **`shots.py`** | Screenshots of a page at 375, 1024 and 1440 px in one call. | The kit's first saved script, for the UI check. |
| **`bench/`** | Four fixed tasks run as paired, shuffled arms (say, with and without a change), then cost per successful task with a 95% interval. | Prove it on your own machine instead of trusting mine, or a vendor's token count. |

## The work method: Omega

The tools above shrink the context. Omega decides who carries it.

- **The main session is the orchestrator.** It plans, writes briefs and checks results. Small things it does itself, because a brief costs more than a handful of tool calls.
- **Bulk work goes to Haiku workers** with a brief: *Goal*, *Read* (exact paths), *Change*, and *Done when* (a command that must pass, or something visible). Independent briefs run in parallel, and two writers never touch the same files.
- **Nothing is accepted unchecked.** The orchestrator runs the Done-when check itself. A non-trivial diff also goes to `reviewer`, and UI gets looked at in a browser at 375 px, plus 1024 and 1440 for web.
- **Memory between sessions** lives in three short files: `docs/progress.md`, `decisions.md` and `known-issues.md`. A hook shows Next and the last log lines at the start of a session, so nobody reads the docs whole. At the end, the wrap-up updates them and proposes skill edits, which you approve.

Why it saves: per token, Haiku 5.5 costs 1/40 of Opus 5.5, but only under 100k of context; above that it costs 5x more.
So a worker has to start small. With an explicit `tools:` list, my workers start at 17k tokens instead of 108k.
Measured on my last 30 days, the subagents' work cost $623 on Haiku and Sonnet. The same tokens on Opus 5.5 would
have cost $2,465. That's 4x, not 40x, because most of my workers started above 100k. The `tools:` lists fix that.

## Saving more over time: scripts are memory

The diet is a one-off. What keeps saving is not doing the same work twice:

1. **Find what repeats.** `python scripts/repeats.py` mines your transcripts for runs of browser, desktop and game-engine calls, and for tool sequences that come back across sessions, with what they cost. In my last 30 days: 769 runs of four or more such calls in a row, 8,973 calls, $556, 11% of the spend. The most expensive repeated sequence was a Roblox Studio check loop (run code, take a screenshot, run code) in 6 sessions. `--draft N` turns sequence N into a starting point: shell commands become a runnable draft script; browser, desktop and Studio calls get advice on merging them, with the calls themselves.
2. **Turn it into a script.** A mechanical task of four or more steps that could come back becomes a script that takes arguments and prints a short summary. It gets one line in `SCRIPTS.md`, with `Run:` and `Keys:` in the words you would use, in any language. The `lean` skill says when; the wrap-up asks at the end of every session.
3. **Recall it for free.** A hook matches each prompt against the `SCRIPTS.md` indexes (the project's and `~/.claude/context-diet/scripts/`) and names a script that fits. No match, no tokens. `scripts_lib.py list` shows every index, and `scripts_lib.py promote --apply` moves a script that turns up in two projects to the global library, so every project finds it.
4. **Catch it live.** On the 4th browser, desktop or Roblox call in a row, a hook tells Claude to batch the rest or script them.
5. **Check it worked:** `tokscope compare DATE`, or just the statusline.

The first script ships with the kit. `python scripts/shots.py URL` takes screenshots at 375, 1024 and 1440 px in one call: the UI check that used to take six to nine browser calls. Widths under 500 px go through an iframe of exactly that width, because headless Chrome won't lay a page out narrower.

For Roblox Studio, `scripts/roblox/studio_state.luau` does the same for my most expensive loop: run code, take a screenshot, run code, 340 times in 30 days. One `execute_luau` call returns the player, the camera, the UI problems it can find from the layout (text that doesn't fit, buttons under 44 px, things off screen) and the last errors and warnings. Take a screenshot only when that report can't answer. Set `CONFIG.devices` to a list of Device Simulator ids and the same call checks each device in turn, then puts yours back.

## The numbers (one developer, n = 1)

Seven months of my own Claude Code history: 230 days, about 76,000 API calls. Money is
API-equivalent (list prices); on a subscription it tracks how fast you reach your limits.

**Measured, last 30 days:** 171 sessions, 402 subagent runs, 47,595 API calls, $5.2k API-equivalent.

| Measure | Value |
|---|---|
| Fixed context per call, before any work | **135k** tokens (subagents: 112k) |
| Average context per call | **418k** tokens |
| Spend on calls with more than 200k of context | **89%** |
| Calls per session | median 38, 90th percentile 294 |
| Spend on rebuilding a cold cache | **14%** (216 breaks of over an hour) |
| Model output (thinking, tool calls and text) | 14% (the visible text alone was about 0.3%) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/baseline-dark.svg">
  <img src="assets/baseline-light.svg" alt="Fixed context per call by month: 39k in May, 141k in December" width="640">
</picture>

**Simulated on the same calls:**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/savings-dark.svg">
  <img src="assets/savings-light.svg" alt="Simulated saving: diet 16%, auto-compact alone 1%, diet plus auto-compact 45%, subagents 23%, all together 42%" width="640">
</picture>

Two things stand out. Shorter answers barely matter: the visible text was 0.3% of the spend.
And **order matters**: auto-compact without the diet saves almost nothing, because each compaction
lands back just under the window.
Over the full 230 days the same simulation gives −49%.

These are upper bounds. The simulation assumes the same work gets done with the same quality.
Measure your real before and after with `tokscope compare` and `bench/` (below).

## How the simulation works

`tokscope` replays every API call from your transcripts with its real token counts and prices them
at the current list price of its model, cache reads and writes included. Calls are de-duplicated by
message id, so resumed sessions are not counted twice.

- **Diet:** each call's context shrinks by the difference between your fixed context (the first call of the session) and the target.
- **Auto-compact:** when the context passes the window, it adds one compaction call: it reads the context and writes a summary sized like your real summaries. The context then drops to fixed context + K, where K is calibrated from your own compactions (mine: 50k). For the next 10 calls it adds ~11k of re-reads, for files the model opens again.
- **Cold rebuilds** that already happened are re-priced at the smaller size.

Full details and limits: [docs/METHOD.md](docs/METHOD.md).

## Measure your own before and after

```bash
python scripts/tokscope.py compare 2026-12-11 --days 14    # 14 days before vs. after the change
python bench/run.py run --arms arms.json --n 5             # e.g. base vs. lean, shuffled; spends real tokens
python bench/run.py compare base lean                      # cost per successful task, 95% interval, verdict
python scripts/tokscope.py card --out my-diet.png          # shareable PNG: what each change would save
python scripts/tokscope.py card --since 2026-12-11 --out after.png   # your real before and after
```

`tokscope compare` reports spend per prompt, so it doesn't matter how much you worked in each window. `arms.json` names each setup and its extra `claude` flags or environment; see [bench/README.md](bench/README.md).

<p align="center"><img src="assets/card.png" alt="Example share card" width="600"></p>

## Safe by design

- **Nothing is deleted.** Items move to `~/.claude/.context-diet-archive/<time>/` with a manifest after every step. `restore` checks hashes and never overwrites a file you changed later.
- **Nothing leaves your machine.** All reading is local. Output is totals only. Project names are hashed unless you pass `--names`, and the card has no dollar amounts and no project names.
- **Hooks can't break a session.** They always exit 0, time out after 10 s and read at most the last 16 MB of a transcript.
- **Respects `CLAUDE_CONFIG_DIR`.**

## Shipping a change

`python scripts/release.py "what changed" --bump minor --wait` runs the tests, scans every file and the commit message for keys, your home path, email addresses, UUIDs and the words in `~/.claude/context-diet/private-terms.txt` (a list that stays on your machine), bumps the version, commits, pushes, waits for CI and updates the installed plugin. `--dry-run` shows the plan and changes nothing. It works for any Claude Code plugin repo.

## FAQ

**Does a terse "caveman" answer style save money?** Hardly. Output was 14% of my spend, and the visible text
was about 0.3%: most of the output is thinking and tool calls. Keep a terse style if you like it, not for the bill.

**Will archiving break a skill I need?** The audit only archives what you haven't used in 60 days and
what isn't mentioned in your `CLAUDE.md` files or memory. If you need one back: `restore --only <name>`.

**Why not just `/compact` more often?** Every compaction rebuilds the context around the same fixed part.
If that part is 140k, a 200k window compacts every few calls. Shrink the fixed part first.

**I'm on a subscription. Does this matter?** Yes. Your limits are counted in the same tokens. The
dollars are an API-equivalent yardstick.

## What doesn't save money

Most token savers shrink what tools return or how the model writes. An independent study,
[Token Reduction Is Not Cost Reduction](https://arxiv.org/abs/2607.12161), measured three of them against plain
Claude Code: 2,908 runs, 103 tasks, 3 models, paired arms in fresh copies, the billed cost.

| Tool (version tested) | What it does | Billed cost vs. plain Claude Code (95% CI) |
|---|---|---|
| RTK 0.44.1 | Compresses Bash output through a hook | −2.7% (−5.6 to −0.1) |
| RTK with ML compression | The same, harder: tool output −38.4% | **+6.8%** (+2.8 to +11.3) |
| Headroom 0.27.0 | A proxy that compresses requests | **+48.4%** (+42.3 to +55.0) |

Why: cache writes (44.3%) and cache reads (35.4%) were most of the bill, and output was 10.4%. Tool-output
compression can reach only about 5% of it. Compression also changed what the agent did: more searches, tests and
turns. Tokens removed and money saved were barely related (r = 0.15). Shorter replies hit the same wall: in my
transcripts the visible reply text was 0.3% of spend. Caveats: one study, one agent, one provider; newer
versions of these tools may do better.

So context-diet works on the big part: the fixed context sent with every call and the length of the sessions
that carry it. Before you add any saver, including this one, run it as an arm in `bench/` and judge it by cost
per successful task, not by tokens removed. [ccusage](https://github.com/ccusage/ccusage) reports usage.

## License

[MIT](LICENSE). The numbers above come from one person's history (n = 1). Yours will differ: run `tokscope` and see.
