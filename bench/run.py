#!/usr/bin/env python3
"""bench: tokens and cost Claude Code spends on the same tasks, before and after a config change.

  run      --label NAME [--n 5] [--tasks fix-bug,explain] [--model M]
  run      --arms FILE [--seed S] [--n 5] [--tasks ...] [--model M]
           each task x n: a fresh copy of the task's fixture (bench/fixture, or the bench/ folder named by its
           "fixture" key) in a temp dir (after the task's setup, if any), one
           `claude -p` session, then the task's check. One JSON line per run is appended to bench/results/NAME.jsonl.
           NAME is the label, or each arm of FILE; with arms, the arms run in a random order in each slot.
  compare  A B [--boot 10000] [--seed 0]
           per task and overall: pass rate, median ite, median cost, median turns, B vs A.
           Then cost per successful task (CPS) per arm, and the B vs A CPS change with a 95% bootstrap interval.

ite = input + 1.25*cache_write + 0.1*cache_read + 5*output (rough cost weight per token type).
A run with no parseable JSON is kept with nulls and left out of the medians.
Stdlib only. BENCH_CLAUDE_CMD replaces `claude` (the tests use a fake). Every run spends real tokens.
"""
import argparse, json, math, os, random, re, shlex, shutil, subprocess, sys, tempfile
from pathlib import Path
from statistics import median

BENCH = Path(__file__).resolve().parent
FIXTURE, TASKS_FILE, RESULTS = BENCH / "fixture", BENCH / "tasks.json", BENCH / "results"
ALLOWED = "Read,Edit,Write,Glob,Grep,Bash(python:*)"
TIMEOUT = 600  # seconds, per session, setup and check
FIELDS = ("cost_usd", "turns", "duration_ms", "input", "cache_write", "cache_read", "output", "ite")
WEIGHTS = {"input": 1, "cache_write": 1.25, "cache_read": 0.1, "output": 5}  # the ite weights


def claude_cmd():
    s = os.environ.get("BENCH_CLAUDE_CMD")
    if not s:
        return ["claude"]
    if os.name == "nt":  # posix shlex would eat the backslashes of C:\... paths
        return [p.strip('"') for p in shlex.split(s, posix=False)]
    return shlex.split(s)


def parse(out):
    """`claude -p --output-format json` stdout -> (token fields, is_error, result). Raises if it is not that."""
    o = json.loads(out)
    if isinstance(o, list):  # some versions print the message list; the result is its last entry
        o = [x for x in o if isinstance(x, dict) and x.get("type") == "result"][-1]
    u = o["usage"]
    r = dict(cost_usd=float(o["total_cost_usd"]), turns=int(o["num_turns"]), duration_ms=int(o["duration_ms"]),
             input=int(u["input_tokens"]), cache_write=int(u["cache_creation_input_tokens"]),
             cache_read=int(u["cache_read_input_tokens"]), output=int(u["output_tokens"]))
    r["ite"] = round(r["input"] + 1.25 * r["cache_write"] + 0.1 * r["cache_read"] + 5 * r["output"], 2)
    return r, bool(o.get("is_error")), str(o.get("result") or "")


def subst(text):
    """{bench} in a task's setup or check is this folder: a task can run scripts that are not in the work dir."""
    return text.replace("{bench}", BENCH.as_posix())


def run_one(task, n, model, cmd, arm):
    """One session in a fresh copy of the task's fixture, then the check. arm = {"args": [...], "env": {...}}.
    Returns (record, note)."""
    rec = dict(task=task["id"], run=n, ok=False, **{f: None for f in FIELDS})
    fixture = task.get("fixture", "fixture")
    if not re.fullmatch(r"[\w-]+", fixture) or not (BENCH / fixture).is_dir():
        return rec, f"no fixture folder {fixture!r} in bench/"
    with tempfile.TemporaryDirectory() as td:
        shutil.copytree(BENCH / fixture, td, dirs_exist_ok=True)
        if task.get("setup"):
            try:
                s = subprocess.run(subst(task["setup"]), shell=True, cwd=td, capture_output=True, timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                return rec, "setup failed: timeout"
            if s.returncode:
                return rec, "setup failed"
        args = [*cmd, "-p", task["prompt"], "--output-format", "json", "--allowedTools", ALLOWED]
        if model:
            args += ["--model", model]
        args += arm["args"]
        env = dict(os.environ)  # this session's copy only: os.environ itself is never changed
        for k, v in arm["env"].items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = v
        try:
            p = subprocess.run(args, cwd=td, env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        except FileNotFoundError:
            sys.exit(f"cannot run {cmd[0]!r}: install claude (a .exe on PATH) or set BENCH_CLAUDE_CMD")
        except subprocess.TimeoutExpired:
            return rec, f"timeout after {TIMEOUT} s"
        try:
            nums, is_error, result = parse(p.stdout)
        except (ValueError, KeyError, TypeError, IndexError):
            return rec, f"no JSON result (exit {p.returncode}): {(p.stderr.strip() or p.stdout.strip())[-200:]}"
        rec.update(nums)
        if is_error:
            return rec, "claude reported is_error"
        (Path(td) / "answer.txt").write_text(result, encoding="utf-8")
        try:
            chk = subprocess.run(subst(task["check"]), shell=True, cwd=td, capture_output=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return rec, "check timed out"
        rec["ok"] = chk.returncode == 0
        return rec, "" if rec["ok"] else "check failed"


def load_arms(path):
    """--arms FILE: {NAME: {"args": [...], "env": {...}}}, two or more arms."""
    arms = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(arms, dict) or len(arms) < 2:
        sys.exit("--arms: needs a JSON object with two or more arms")
    for name, spec in arms.items():
        if not re.fullmatch(r"[\w.-]+", name):
            sys.exit(f"--arms: arm name {name!r}: letters, digits, _ . - only")
        if not isinstance(spec, dict):
            sys.exit(f"--arms: arm {name} must be an object")
        spec.setdefault("args", [])
        spec.setdefault("env", {})
        if not (isinstance(spec["args"], list) and all(isinstance(x, str) for x in spec["args"])):
            sys.exit(f"--arms: {name}: args must be a list of strings")
        if not (isinstance(spec["env"], dict) and all(v is None or isinstance(v, str) for v in spec["env"].values())):
            sys.exit(f"--arms: {name}: env maps names to strings (set) or null (remove)")
    return arms


def cmd_run(a):
    if a.label is not None and not re.fullmatch(r"[\w.-]+", a.label):
        sys.exit("--label: letters, digits, _ . - only")
    if a.n < 1:
        sys.exit("--n must be at least 1")
    arms = load_arms(a.arms) if a.arms else {a.label: dict(args=[], env={})}
    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    if a.tasks:
        want = [t.strip() for t in a.tasks.split(",") if t.strip()]
        unknown = [w for w in want if w not in {t["id"] for t in tasks}]
        if unknown:
            sys.exit(f"unknown task(s): {', '.join(unknown)}")
        tasks = [t for t in tasks if t["id"] in want]
    cmd = claude_cmd()
    RESULTS.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)
    for t in tasks:
        for n in range(1, a.n + 1):
            names = list(arms)
            if a.arms:
                rng.shuffle(names)  # the arm order in this slot
            for i, name in enumerate(names):
                rec, note = run_one(t, n, a.model, cmd, arms[name])
                if a.arms:
                    rec.update(arm=name, order=i)
                with (RESULTS / f"{name}.jsonl").open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                ite = "-" if rec["ite"] is None else f"{rec['ite']:.0f}"
                cost = "-" if rec["cost_usd"] is None else f"${rec['cost_usd']:.4f}"
                turns = "-" if rec["turns"] is None else str(rec["turns"])
                tag = f"{name:12} " if a.arms else ""
                print(f"{t['id']:12} {tag}run {n}/{a.n}  {'PASS' if rec['ok'] else 'FAIL'}  ite={ite:>8}  "
                      f"cost={cost:>9}  turns={turns:>3}  {note}")
    for name in arms:
        print(f"-> {RESULTS / (name + '.jsonl')}")


def load(label):
    p = RESULTS / f"{label}.jsonl"
    if not p.is_file():
        sys.exit(f"no results: {p}")
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def summary(rows):
    """Pass rate over every run; medians over the runs that produced a parseable result."""
    def med(key):
        vals = [r[key] for r in rows if r.get(key) is not None]
        return median(vals) if vals else None
    return dict(n=len(rows), passed=sum(bool(r["ok"]) for r in rows),
                ite=med("ite"), cost=med("cost_usd"), turns=med("turns"))


def pct(a, b):
    return "n/a" if a is None or b is None or a == 0 else f"{(b - a) / a * 100:+.1f}%"


def fmt(v, f):
    return "n/a" if v is None else f.format(v)


def signed(x):
    return f"{x * 100:+.1f}%"


def cps(rows):
    """Cost per successful task: cost_usd over every run that has one, divided by the passed runs. None if none passed."""
    passed = sum(bool(r["ok"]) for r in rows)
    if not passed:
        return None
    return sum(r["cost_usd"] for r in rows if r["cost_usd"] is not None) / passed


def token_cells(rows):
    """Mean input, cache_write, cache_read and output per run, each with its share of the mean ite."""
    got = [r for r in rows if r["ite"] is not None]
    if not got:
        return ["n/a"] * len(WEIGHTS)
    mean = {k: sum(r[k] for r in got) / len(got) for k in (*WEIGHTS, "ite")}
    share = [w * mean[k] / (mean["ite"] or 1) * 100 for k, w in WEIGHTS.items()]
    return [f"{mean[k]:.0f} ({s:.0f}%)" for k, s in zip(WEIGHTS, share)]


def pick(vals, per_mille):
    """Nearest-rank percentile of the sorted list vals; 25 per mille is the 2.5th."""
    return vals[max(0, math.ceil(per_mille * len(vals) / 1000) - 1)]


def cps_change(A, B, boot, seed):
    """Point CPS change of B vs A and a task-level bootstrap 95% interval, both over the tasks A and B share.
    A resample where an arm has no passed run is skipped and counted. interval is None if no resample is kept."""
    shared = [t for t in dict.fromkeys(r["task"] for r in A) if any(r["task"] == t for r in B)]
    ga = {t: [r for r in A if r["task"] == t] for t in shared}
    gb = {t: [r for r in B if r["task"] == t] for t in shared}
    ca, cb = cps([r for t in shared for r in ga[t]]), cps([r for t in shared for r in gb[t]])
    rng = random.Random(seed)
    changes, skipped = [], 0
    for _ in range(boot if shared else 0):
        ra, rb = [], []
        for t in [rng.choice(shared) for _ in shared]:  # tasks, with replacement
            ra += [rng.choice(ga[t]) for _ in ga[t]]  # that task's runs of each arm, with replacement
            rb += [rng.choice(gb[t]) for _ in gb[t]]
        xa, xb = cps(ra), cps(rb)
        if xa and xb:
            changes.append(xb / xa - 1)
        else:
            skipped += 1
    changes.sort()
    return dict(shared=len(shared), point=cb / ca - 1 if ca and cb else None,
                interval=(pick(changes, 25), pick(changes, 975)) if changes else None, skipped=skipped)


def cost_report(la, A, lb, B, boot, seed):
    print()
    print("cost per successful task (CPS = cost_usd of all runs / passed runs)")
    print(f"{'arm':12} {'runs':>5} {'passed':>7} {'CPS':>10}")
    for name, rows in ((la, A), (lb, B)):
        cost = fmt(cps(rows), "${:.4f}")
        print(f"{name:12} {len(rows):>5} {sum(bool(r['ok']) for r in rows):>7} {cost:>10}")
    print("mean tokens per run, with each type's share of mean ite (weights 1, 1.25, 0.1, 5)")
    print(f"{'arm':12} " + " ".join(f"{k:>16}" for k in WEIGHTS))
    for name, rows in ((la, A), (lb, B)):
        print(f"{name:12} " + " ".join(f"{c:>16}" for c in token_cells(rows)))
    c = cps_change(A, B, boot, seed)
    if c["interval"] is None:
        print("CPS change, B vs A: n/a (no resample had a passed run in both arms)")
    else:
        lo, hi = c["interval"]
        point = "n/a" if c["point"] is None else signed(c["point"])
        print(f"CPS change, B vs A: {point}  95% interval {signed(lo)} to {signed(hi)}  ({boot} resamples)")
    if c["skipped"]:
        print(f"{c['skipped']} of {boot} resamples skipped (an arm had no passed run)")
    if c["shared"] < 5:
        print(f"only {c['shared']} shared tasks: the interval is rough; add tasks before deciding")
    if c["interval"] is None:
        print("no verdict: there is no interval")
        return
    lo, hi = c["interval"]
    if hi < 0:
        print("B is cheaper per successful task")
    elif lo > 0:
        print("B costs more per successful task")
    else:
        print("no proven difference (the interval crosses 0)")


def cmd_compare(a):
    A, B = load(a.a), load(a.b)
    tasks = list(dict.fromkeys(r["task"] for r in A + B))
    scopes = [(t, [r for r in A if r["task"] == t], [r for r in B if r["task"] == t]) for t in tasks]
    scopes.append(("ALL", A, B))
    print(f"A = {a.a} ({len(A)} runs)   B = {a.b} ({len(B)} runs)   change = B vs A")
    print(f"{'task':12} {'metric':13} {'A':>16} {'B':>16} {'B vs A':>10}")
    for name, ra, rb in scopes:
        sa, sb = summary(ra), summary(rb)
        pa = sa["passed"] / sa["n"] * 100 if sa["n"] else None
        pb = sb["passed"] / sb["n"] * 100 if sb["n"] else None
        rate = lambda s: "n/a" if not s["n"] else f"{s['passed'] / s['n'] * 100:.0f}% ({s['passed']}/{s['n']})"
        rows = [
            ("pass rate", rate(sa), rate(sb), "n/a" if pa is None or pb is None else f"{pb - pa:+.1f} pts"),
            ("median ite", fmt(sa["ite"], "{:.0f}"), fmt(sb["ite"], "{:.0f}"), pct(sa["ite"], sb["ite"])),
            ("median cost", fmt(sa["cost"], "${:.4f}"), fmt(sb["cost"], "${:.4f}"), pct(sa["cost"], sb["cost"])),
            ("median turns", fmt(sa["turns"], "{:g}"), fmt(sb["turns"], "{:g}"), pct(sa["turns"], sb["turns"])),
        ]
        for i, (metric, x, y, d) in enumerate(rows):
            print(f"{name if i == 0 else '':12} {metric:13} {x:>16} {y:>16} {d:>10}")
    cost_report(a.a, A, a.b, B, a.boot, a.seed)


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--label", help="one config: appends to bench/results/LABEL.jsonl")
    src.add_argument("--arms", metavar="FILE", help="JSON arms (see README): paired, randomized runs")
    r.add_argument("--seed", type=int, help="seed for the random arm order (default: random)")
    r.add_argument("--n", type=int, default=5, help="runs per task")
    r.add_argument("--tasks", help="comma-separated task ids (default: all)")
    r.add_argument("--model", help="passed to claude as --model")
    c = sub.add_parser("compare")
    c.add_argument("a", metavar="A")
    c.add_argument("b", metavar="B")
    c.add_argument("--boot", type=int, default=10000, help="bootstrap resamples for the CPS interval")
    c.add_argument("--seed", type=int, default=0, help="bootstrap seed")
    a = p.parse_args(argv)
    {"run": cmd_run, "compare": cmd_compare}[a.cmd](a)


if __name__ == "__main__":
    main()
