#!/usr/bin/env python3
"""bench: tokens Claude Code spends on the same 3 tasks, before and after a config change.

  run      --label NAME [--n 5] [--tasks fix-bug,explain] [--model M]
           each task x n: a fresh copy of bench/fixture in a temp dir, one `claude -p` session,
           then the task's check. One JSON line per run is appended to bench/results/NAME.jsonl.
  compare  A B
           per task and overall: pass rate, median ite, median cost, median turns, B vs A.

ite = input + 1.25*cache_write + 0.1*cache_read + 5*output (rough cost weight per token type).
A run with no parseable JSON is kept with nulls and left out of the medians.
Stdlib only. BENCH_CLAUDE_CMD replaces `claude` (the tests use a fake). Every run spends real tokens.
"""
import argparse, json, os, re, shlex, shutil, subprocess, sys, tempfile
from pathlib import Path
from statistics import median

BENCH = Path(__file__).resolve().parent
FIXTURE, TASKS_FILE, RESULTS = BENCH / "fixture", BENCH / "tasks.json", BENCH / "results"
ALLOWED = "Read,Edit,Write,Glob,Grep,Bash(python:*)"
TIMEOUT = 600  # seconds, per session and per check
FIELDS = ("cost_usd", "turns", "duration_ms", "input", "cache_write", "cache_read", "output", "ite")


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


def run_one(task, n, model, cmd):
    """One session in a fresh copy of the fixture, then the check. Returns (record, note)."""
    rec = dict(task=task["id"], run=n, ok=False, **{f: None for f in FIELDS})
    with tempfile.TemporaryDirectory() as td:
        shutil.copytree(FIXTURE, td, dirs_exist_ok=True)
        args = [*cmd, "-p", task["prompt"], "--output-format", "json", "--allowedTools", ALLOWED]
        if model:
            args += ["--model", model]
        try:
            p = subprocess.run(args, cwd=td, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=TIMEOUT)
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
            chk = subprocess.run(task["check"], shell=True, cwd=td, capture_output=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return rec, "check timed out"
        rec["ok"] = chk.returncode == 0
        return rec, "" if rec["ok"] else "check failed"


def cmd_run(a):
    if not re.fullmatch(r"[\w.-]+", a.label):
        sys.exit("--label: letters, digits, _ . - only")
    if a.n < 1:
        sys.exit("--n must be at least 1")
    tasks = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    if a.tasks:
        want = [t.strip() for t in a.tasks.split(",") if t.strip()]
        unknown = [w for w in want if w not in {t["id"] for t in tasks}]
        if unknown:
            sys.exit(f"unknown task(s): {', '.join(unknown)}")
        tasks = [t for t in tasks if t["id"] in want]
    cmd = claude_cmd()
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{a.label}.jsonl"
    for t in tasks:
        for n in range(1, a.n + 1):
            rec, note = run_one(t, n, a.model, cmd)
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            ite = "-" if rec["ite"] is None else f"{rec['ite']:.0f}"
            cost = "-" if rec["cost_usd"] is None else f"${rec['cost_usd']:.4f}"
            turns = "-" if rec["turns"] is None else str(rec["turns"])
            print(f"{t['id']:12} run {n}/{a.n}  {'PASS' if rec['ok'] else 'FAIL'}  ite={ite:>8}  "
                  f"cost={cost:>9}  turns={turns:>3}  {note}")
    print(f"-> {out}")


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


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True, help="appends to bench/results/LABEL.jsonl")
    r.add_argument("--n", type=int, default=5, help="runs per task")
    r.add_argument("--tasks", help="comma-separated task ids (default: all)")
    r.add_argument("--model", help="passed to claude as --model")
    c = sub.add_parser("compare")
    c.add_argument("a", metavar="A")
    c.add_argument("b", metavar="B")
    a = p.parse_args(argv)
    {"run": cmd_run, "compare": cmd_compare}[a.cmd](a)


if __name__ == "__main__":
    main()
