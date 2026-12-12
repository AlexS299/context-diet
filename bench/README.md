# bench

Measures what Claude Code spends on fixed tasks in a tiny fixture project, to compare two setups (a config, a flag, a tool). Method: the paper "Token Reduction Is Not Cost Reduction": paired, randomized arms, and cost per successful task.
Compare cost per successful task, not tokens: a tool can cut tokens and still raise cost.

Tasks (tasks.json): fix-bug, add-feature, explain on `calc.py`, and find-in-log: `setup` writes `app.log` (3000 lines, one request failed with E42), and the answer must be that request id.
- `setup` (optional) runs in the fresh copy before claude. Non-zero exit: the run is recorded as failed ("setup failed") and claude is not called.
- `{bench}` in `setup` and `check` is this folder, so a task can run scripts that are not copied into the work dir.

Each run spends real tokens: 4 tasks x 5 runs = 20 sessions per label or arm (`--n`, `--tasks`, `--model` change that). Every session starts in a fresh copy of `bench/fixture`; the check decides pass or fail. Records append to `bench/results/NAME.jsonl` (gitignored).

## One config (--label)
    python bench/run.py run --label before
    python bench/run.py compare before after

## Arms (--arms FILE, paired and randomized)
    {"base": {"args": [], "env": {}},
     "lean": {"args": ["--settings", "C:/cfg/lean.json"], "env": {"SOME_VAR": null}}}
    python bench/run.py run --arms arms.json --n 5 --seed 1

For each task and n, the arms run one after another in a random order (drawn from --seed), each in a fresh copy. Pairing and random order cancel drift (server load, time of day, cache state) that would look like a tool effect. `args` are appended to that arm's claude command line. `env`: a string sets the variable, null removes it, in that session only. Use absolute paths in `args`: sessions run in a temp copy. Each record has "arm" and "order".

## Compare
    python bench/run.py compare A B [--boot 10000] [--seed 0]

Per task and overall: pass rate, median ite, cost, turns, and B vs A. Then, per arm: CPS = cost_usd of all runs / passed runs, and mean tokens per run with each type's share of ite.
B vs A: the CPS change with a 95% interval from a bootstrap. Each resample draws the shared tasks, then each task's runs of both arms, with replacement. Verdict, one of:
- B is cheaper per successful task (interval below 0)
- B costs more per successful task (interval above 0)
- no proven difference (the interval crosses 0)

Under 5 shared tasks the interval is rough: add tasks before deciding.

`ite` = input + 1.25 x cache writes + 0.1 x cache reads + 5 x output tokens.
Set `BENCH_CLAUDE_CMD` to use another binary. On Windows, `claude` must be an .exe on PATH.
