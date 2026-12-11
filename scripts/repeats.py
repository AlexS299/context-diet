#!/usr/bin/env python3
"""repeats: tool-call patterns worth one script or one batch call, and what they cost.

Reads the transcripts Claude Code keeps (~/.claude/projects/**/*.jsonl), like tokscope does.
Calls appear as signatures only: tool name, Bash's first two words, URL host, file extension.
Full commands, paths and URLs appear only with --show.

  python scripts/repeats.py                 last 30 days
  python scripts/repeats.py --days 90 --json
  python scripts/repeats.py --show          add the first 80 chars of each command, URL or path
  python scripts/repeats.py --draft 1 --out DIR   turn sequence 1 into a script draft (or batching advice)
"""
import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from itertools import groupby
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context_audit import cfg_dir  # noqa: E402
import tokscope as ts  # noqa: E402

BATCHABLE = re.compile(r"browser|computer|claude-in-chrome|Roblox_Studio|playwright", re.IGNORECASE)
MIN_SESSIONS = 3  # a sequence must appear in this many transcripts


def host(url):
    try:
        return urlsplit(url).hostname or "?"
    except ValueError:
        return "?"


WORD = re.compile(r"[A-Za-z][\w.+-]{0,30}")


def base(tok):
    """A path reduced to its last part, a URL to its host. Anything else that isn't a plain word
    (flags, KEY=value, long tokens that may be secrets) becomes "…"."""
    if "://" in tok:
        return host(tok)
    tok = tok.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return tok if WORD.fullmatch(tok) else "…"


def signature(name, inp, show):
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        raw = str(inp.get("command") or "")
        raw = re.sub(r"^\s*cd\s+(\"[^\"]*\"|'[^']*'|\S+)\s*(&&|;)\s*", "", raw)  # the command, not the folder
        sig = "Bash:" + " ".join(base(w) for w in raw.split()[:2])
    elif inp.get("url"):
        raw = str(inp["url"])
        sig = f"{name}:{host(raw)}"
    elif inp.get("file_path"):
        raw = str(inp["file_path"])
        ext = os.path.splitext(base(raw))[1]
        sig = f"{name}:{ext}" if ext else name
    else:
        return name
    return f"{sig} | {' '.join(raw[:80].split())}" if show else sig


def raw_input(inp):
    """What a draft keeps of a call's input: its command, code, URL or file; else the JSON, cut."""
    inp = inp if isinstance(inp, dict) else {}
    for key in ("command", "code", "url", "file_path"):
        if inp.get(key):
            return str(inp[key])
    return json.dumps(inp, ensure_ascii=False)[:300]


def message_cost(model, u):
    cw = u.get("cache_creation_input_tokens") or 0
    cw1 = min(cw, (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
    inp, cr, out = u.get("input_tokens") or 0, u.get("cache_read_input_tokens") or 0, u.get("output_tokens") or 0
    return ts.cost(ts.price(model, inp + cw + cr), inp, cw - cw1, cw1, cr, out)


def scan(cfg, since, show, keep=False):
    """Returns (cost of each message id, {transcript: [(message id, signature, batchable, time, call)]}).
    call is (tool name, raw_input) when keep is set, else None."""
    cost_of, calls, seen = {}, {}, set()
    root = cfg / "projects"
    paths = list(root.glob("*/*.jsonl")) + list(root.glob("*/*/subagents/*.jsonl"))
    for path in paths:
        try:
            if path.stat().st_mtime < since:
                continue
            fh = open(path, "rb")
        except OSError:
            continue
        recs = calls[str(path)] = []
        with fh:
            for raw in fh:
                # every assistant line with usage counts toward spend; only some carry tool_use
                if b'"type":"assistant"' not in raw or b'"usage"' not in raw:
                    continue
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                m = d.get("message") or {}
                mid, u = m.get("id"), m.get("usage")
                t = ts.parse_ts(d.get("timestamp", ""))
                if not mid or not isinstance(u, dict) or t is None or t < since:
                    continue
                if mid not in cost_of:  # one message id = one cost, however many lines repeat it
                    cost_of[mid] = message_cost(m.get("model") or "", u)
                if b'"tool_use"' not in raw:
                    continue
                for b in m.get("content") or []:
                    if not isinstance(b, dict) or b.get("type") != "tool_use":
                        continue
                    if b.get("id"):  # resumed sessions copy old lines: count each tool call once
                        if b["id"] in seen:
                            continue
                        seen.add(b["id"])
                    name, inp = b.get("name") or "", b.get("input")
                    recs.append((mid, signature(name, inp, show),
                                 bool(BATCHABLE.search(name)) and "batch" not in name.lower(),
                                 t, (name, raw_input(inp)) if keep else None))
    return cost_of, calls


def contains(big, small):
    n = len(small)
    return any(big[i:i + n] == small for i in range(len(big) - n + 1))


def analyze(cost_of, calls, days, min_run, top):
    spend = sum(cost_of.values())
    nb = Counter(mid for recs in calls.values() for mid, *_ in recs)  # a message's cost is split over its calls
    runs = dict(count=0, calls=0, cost=0.0)
    stats = {}  # n-gram -> [transcripts, occurrences, cost]
    for recs in calls.values():
        rows = [(sig, batch, cost_of[mid] / nb[mid]) for mid, sig, batch, *_ in recs]
        for batch, grp in groupby(rows, key=lambda r: r[1]):
            g = list(grp)
            if batch and len(g) >= min_run:
                runs["count"] += 1
                runs["calls"] += len(g)
                runs["cost"] += sum(r[2] for r in g)
        sigs, here = [r[0] for r in rows], set()
        for n in range(3, 7):
            for i in range(len(rows) - n + 1):
                key = tuple(sigs[i:i + n])
                if len(set(key)) < 2:  # one tool over and over is a run, reported above
                    continue
                s = stats.setdefault(key, [0, 0, 0.0])
                if key not in here:
                    here.add(key)
                    s[0] += 1
                s[1] += 1
                s[2] += sum(r[2] for r in rows[i:i + n])
    cands = sorted((kv for kv in stats.items() if kv[1][0] >= MIN_SESSIONS),
                   key=lambda kv: (-kv[1][2], -kv[1][0], kv[0]))
    picked = []
    for key, s in cands:
        if len(picked) == top:
            break
        if not any(contains(p, key) or contains(key, p) for p, _ in picked):  # one line per pattern
            picked.append((key, s))
    runs["share"] = runs["cost"] / spend if spend else 0.0
    return dict(days=days, spend=spend, runs=runs,
                sequences=[dict(seq=" -> ".join(k), sessions=s[0], occurrences=s[1], cost=s[2]) for k, s in picked])


def report(R, min_run, top):
    r = R["runs"]
    L = [f"repeats · last {R['days']} days · spend {ts.usd(R['spend'])} (API-equivalent)", "",
         f"Batchable runs: browser, computer, Studio or Playwright calls in a row, {min_run}+ long",
         f"  {r['count']} runs · {r['calls']} calls · {ts.usd(r['cost'])} · {r['share']:.1%} of spend",
         "",
         f"Repeated sequences: in {MIN_SESSIONS}+ transcripts, top {top} by cost, sub-sequences dropped"]
    L += [f"  {i}. {ts.usd(s['cost'])} · {s['sessions']} sessions · {s['occurrences']}x · {s['seq']}"
          for i, s in enumerate(R["sequences"], 1)]
    if not R["sequences"]:
        L.append("  none")
    return "\n".join(L)


SHELLS = ("Bash", "PowerShell")
DRAFT = '''#!/usr/bin/env python3
"""TODO: say what this does.

Drafted by repeats.py from a sequence repeated in __SESSIONS__ sessions. Review it and rename it
before use: it runs the exact commands of one past session.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

COMMANDS = [
__COMMANDS__]
LIMIT = 30  # output lines in total; each command shows at most TAIL of its last lines
TAIL = 8


def find_bash():
    """bash on PATH, but not the Windows WSL launcher in System32, which fails without a Linux install."""
    found = shutil.which("bash")
    if found and os.name == "nt" and "system32" in found.lower():
        found, git = None, shutil.which("git")
        for root in list(Path(git).resolve().parents)[1:3] if git else []:  # Git for Windows: <root>/bin/bash.exe
            if (root / "bin" / "bash.exe").is_file():
                return str(root / "bin" / "bash.exe")
    return found


def run(shell, command):
    if shell == "Bash":
        bash = find_bash()
        if bash:
            argv, use_shell = [bash, "-c", command], False
        else:
            argv, use_shell = command, True
    else:
        exe = shutil.which("powershell") or shutil.which("pwsh")
        if not exe:
            return None, ["no powershell or pwsh on PATH"]
        argv, use_shell = [exe, "-NoProfile", "-Command", command], False
    try:
        p = subprocess.run(argv, shell=use_shell, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
    except OSError as e:
        return None, [str(e)]
    return p.returncode, p.stdout.splitlines()


def main():
    n = len(COMMANDS)
    tail = min(TAIL, (LIMIT - 1 - n) // n)  # headers, tails and the last line stay within LIMIT
    for i, (shell, command) in enumerate(COMMANDS, 1):
        code, lines = run(shell, command)
        print(f"[{i}/{n}] {shell} exit {code}: {' '.join(command.split())[:60]}")
        for line in lines[-tail:]:
            print(line)
        if code != 0:
            print(f"stopped at step {i}")
            return 1
    print(f"all {n} steps ran")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def latest_run(calls, seq):
    """Calls (tool name, raw input) of the most recent occurrence of seq, the " -> " joined signatures."""
    found = []
    for recs in calls.values():
        for i in range(len(recs)):
            for n in range(3, 7):  # the lengths analyze() counts
                win = recs[i:i + n]
                if len(win) == n and " -> ".join(r[1] for r in win) == seq:
                    found.append((max(r[3] for r in win), [r[4] for r in win]))
    return max(found, key=lambda f: f[0])[1] if found else None


def draft(R, cfg, since, show, n, out):
    seqs = R["sequences"]
    if not 1 <= n <= len(seqs):
        print(f"--draft {n}: the report lists {len(seqs)} sequences", file=sys.stderr)
        sys.exit(2)
    s = seqs[n - 1]
    run = latest_run(scan(cfg, since, show, keep=True)[1], s["seq"])
    if run is None:
        sys.exit("that sequence is no longer in the transcripts; run the report again")
    if all(name in SHELLS for name, _ in run):
        return write_draft(n, s, run, out)
    names = [name for name, _ in run]
    L = [f"sequence {n} ({s['sessions']} sessions) has non-shell tools: no script written"]
    if any(re.search("browser|computer", nm, re.I) for nm in names):
        L.append("browser or computer calls -> send them as one browser_batch / computer_batch call")
    if any("luau" in nm.lower() for nm in names):
        L.append("execute_luau calls -> merge the code into one call that returns one summary")
        L.append("  for a Studio check (player, UI, errors): scripts/roblox/studio_state.luau does it in one call")
    L.append("raw inputs of the most recent occurrence:")
    L += [f"  {i}. {nm}: {' '.join(text.split())[:160]}" for i, (nm, text) in enumerate(run, 1)]
    print("\n".join(L))


def write_draft(n, s, run, out):
    cmds = "".join(f"    ({name!r}, {text!r}),\n" for name, text in run)
    body = DRAFT.replace("__SESSIONS__", str(s["sessions"])).replace("__COMMANDS__", cmds)
    path = Path(out, f"draft_{n}.py").resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:  # "x": never overwrite
            fh.write(body)
    except FileExistsError:
        sys.exit(f"{path} already exists; not overwriting")
    print(f"wrote {path}")
    print("contains your raw commands: review it before sharing")
    print(f"- `draft_{n}.py` — TODO what it does. Run: `python {path}`. Keys: TODO")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--min-run", type=int, default=4, help="shortest batchable run to count")
    ap.add_argument("--top", type=int, default=10, help="sequences to list")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--show", action="store_true", help="add the first 80 chars of each command, URL or path")
    ap.add_argument("--draft", type=int, metavar="N", help="turn sequence N of the report into a script draft")
    ap.add_argument("--out", default=".", metavar="DIR", help="where --draft writes draft_N.py (default: here)")
    a = ap.parse_args(argv)
    cfg = cfg_dir()
    since = time.time() - a.days * 86400
    cost_of, calls = scan(cfg, since, a.show)
    if not cost_of:
        sys.exit(f"no Claude Code transcripts in the last {a.days} days under {cfg / 'projects'}")
    R = analyze(cost_of, calls, a.days, a.min_run, a.top)
    if a.draft is not None:
        return draft(R, cfg, since, a.show, a.draft, a.out)
    if a.json:
        return print(json.dumps(R, indent=2))
    print(report(R, a.min_run, a.top))


if __name__ == "__main__":
    main()
