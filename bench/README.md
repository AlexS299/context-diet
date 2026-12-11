# bench

Measures the tokens Claude Code spends on 3 fixed tasks (fix-bug, add-feature, explain) in a tiny fixture project, so you can compare before and after a config change.
Before: `python bench/run.py run --label before`. After the change: `python bench/run.py run --label after`. Read it: `python bench/run.py compare before after`.

Each run spends real tokens: 3 tasks x 5 runs = 15 sessions per label (`--n`, `--tasks`, `--model` change that).
Every session starts in a fresh copy of `bench/fixture`; the task's check decides pass or fail. Results append to `bench/results/LABEL.jsonl` (gitignored).

`ite` = input + 1.25 x cache writes + 0.1 x cache reads + 5 x output tokens (a cost weight).

`compare` prints, per task and overall, the pass rate, median ite, median cost and median turns for A and B, and B vs A (% change; pass rate in points). Medians skip runs with no JSON. Compare labels made on the same machine, model and tasks only.

Set `BENCH_CLAUDE_CMD` to use another binary. On Windows, `claude` must be an .exe on PATH.
