# How tokscope measures and simulates

## Data

Claude Code writes every session to `<config>/projects/<project>/<session>.jsonl` and every subagent run to
`<config>/projects/<project>/<session>/subagents/agent-*.jsonl` (`<config>` is `~/.claude` or `CLAUDE_CONFIG_DIR`).
Each assistant line carries the API `usage` of that call:

| field | meaning |
|---|---|
| `input_tokens` | uncached input |
| `cache_creation_input_tokens` | written to the prompt cache (split into `ephemeral_5m` / `ephemeral_1h`) |
| `cache_read_input_tokens` | read from the prompt cache |
| `output_tokens` | thinking, tool calls and text |

**Context of a call** = input + cache writes + cache reads.

**De-duplication.** One API response can span several lines (one per content block), and `--resume` copies
history into a new file. Calls are counted once per `message.id`, across all files.

**Fixed context ("baseline")** = the context of the first call of a session. That is everything sent before
any work: system prompt, tool, skill and agent listings, `CLAUDE.md` files, memory. Sessions whose first call
is a copy (resumed) or older than the window have no baseline.

**Cold rebuild** = a call (not the first of its session) where cache writes are more than half the context and
the context is over 20k: the cache had expired, so the whole context was written again.

**Prompts** = user lines that are real typed text (not tool results, not `isMeta`, not lines that start with a tag
such as `<command-name>` or `<task-notification>`, not compaction summaries). `compare` divides spend by prompts.

## Prices

List prices per million tokens, as of 2026-11, matched on the model name (see `PRICES` in `scripts/tokscope.py`).
Cache writes cost 1.25x input (5-minute TTL) or 2x input (1-hour TTL). Cache reads differ per model:
0.1x input for most models, 0.05x on Opus 5.5 and Sonnet 5.5, 0.025x on Fable 5.1/5.2. Haiku 5.5 prompts over
100k tokens use its higher tier. Calls with an unknown model are counted in tokens but priced at $0.

On a subscription you don't pay these dollars. They are an API-equivalent yardstick, and your limits are counted
in the same tokens.

## Simulation

Each session is replayed call by call with its real token counts, in order.

1. **Diet (target B).** `D = max(0, baseline − B)`. Every call's context is reduced by `D`.
2. **Auto-compact (window C).** The simulated context follows the real one: it grows by the same amount the real
   one grew, and when the real session compacted or was cleared, the simulated one drops with it. When the
   simulated context passes `C` (and there is at least 20k to compact), the simulation:
   - adds one compaction call that reads the context and writes a summary of `S` output tokens
     (`S` = median length of your real compaction summaries, default 8k);
   - sets the context to `baseline − D + K`. `K` is calibrated: the median, over your real compactions, of the
     first post-compaction context minus the session baseline (default 42k, used when fewer than 5 samples);
   - adds `R` = 11k tokens over the next 10 calls, for files the model reads again (default; measured on the
     author's history as the extra growth after a compaction).
   - The first call after the compaction writes the new non-fixed part to the cache.
3. **Re-pricing.** Each call keeps its real uncached input, output, and 5-minute/1-hour mix. Its cache writes stay
   the same (they are the new tokens of that turn), except that a cold rebuild scales with the smaller context.
   Everything else in the context is a cache read.
4. **Subagents** get the diet only (target 25k by default), no window.

Without changes (no diet, no window), the replay reproduces the real spend exactly; `tests/test_tokscope.py`
checks this.

## Limits (why it's an upper bound)

- It assumes the same work and the same quality. A compaction can lose detail and cost extra turns; the
  re-read allowance `R` covers some of that, not all. Measure the real effect with `tokscope compare` and `bench/`.
- It can't add calls the model would have made to look something up that the diet removed (a skill you archived
  but needed). `restore --only` exists for that.
- Prices change. Update `PRICES` when they do.
- Long-context premiums of older models are not modelled.
- Your numbers are yours. The README numbers are one developer's history (n = 1).
