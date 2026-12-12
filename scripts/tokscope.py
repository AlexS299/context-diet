#!/usr/bin/env python3
"""tokscope: where your Claude Code tokens go, and what a leaner setup would have saved.

Reads the transcripts Claude Code already keeps on your machine (~/.claude/projects/**/*.jsonl).
Nothing is sent anywhere. Output is totals only: no prompts, file paths or project names
unless you ask for them (--projects, --names).

  python tokscope.py                         last 30 days: spend, context, simulated savings
  python tokscope.py --days 90 --json        same, machine-readable
  python tokscope.py --baseline 40000 --cap 150000      what-if with your own numbers
  python tokscope.py compare 2026-12-11 --days 14       measured: 14 days before vs after a change
  python tokscope.py card --out my-diet.png  a shareable card (numbers only; 1200 x 630 PNG, or .svg)
  python tokscope.py card --since 2026-12-11 --days 14  the same card, before and after a change
  python tokscope.py savings --write         the diet's saving per prompt, for the statusline

Money is "API-equivalent": what the same tokens cost at Anthropic's list prices.
On a subscription you don't pay this, but it is proportional to how fast you hit your limits.
"""
import argparse
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict, namedtuple
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context_audit import cfg_dir, read  # noqa: E402
from shots import find_browser  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# $ per million tokens: input, output, cache read. Cache writes are 1.25x input (5 min) or 2x (1 h).
# Anthropic list prices as of 2026-11. First substring match wins, so the specific names come first.
PRICES = [
    ("fable-5-2", 8, 40, 0.20), ("mythos-5-2", 8, 40, 0.20),
    ("fable-5-1", 10, 50, 0.25), ("mythos-5-1", 10, 50, 0.25),
    ("fable-5", 10, 50, 1.00), ("mythos-5", 10, 50, 1.00),
    ("opus-5-5", 4, 20, 0.20), ("opus-5", 5, 25, 0.50),
    ("opus-4-1", 15, 75, 1.50), ("opus-4-2025", 15, 75, 1.50), ("opus-4", 5, 25, 0.50),
    ("sonnet-5-5", 2, 10, 0.10), ("sonnet-5", 2, 10, 0.20), ("sonnet", 3, 15, 0.30),
    ("haiku-5-5", 0.10, 0.50, 0.01), ("haiku", 1, 5, 0.10),
]
HAIKU55_LONG = (0.50, 2.50, 0.05)  # Haiku 5.5 prompts over 100k tokens

Call = namedtuple("Call", "t model sess sub proj inp cw5 cw1 cr out")
Call.ctx = property(lambda c: c.inp + c.cw5 + c.cw1 + c.cr)


def price(model, ctx):
    for key, i, o, r in PRICES:
        if key in model:
            return HAIKU55_LONG if key == "haiku-5-5" and ctx > 100_000 else (i, o, r)
    return None


def cost(p, inp, cw5, cw1, cr, out):
    if not p:
        return 0.0
    i, o, r = p
    return (inp * i + cw5 * 1.25 * i + cw1 * 2 * i + cr * r + out * o) / 1e6


def call_cost(c):
    return cost(price(c.model, c.ctx), c.inp, c.cw5, c.cw1, c.cr, c.out)


def parse_ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def prompt_text(d):
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return c if isinstance(c, str) else ""


def load(cfg, since, until):
    """Read every transcript touched since `since`; keep calls with since <= t < until."""
    D = dict(calls=[], prompts=[], bounds=defaultdict(list), summaries=[], nobase=set())
    seen = set()
    root = cfg / "projects"
    paths = [(p, False) for p in root.glob("*/*.jsonl")] + [(p, True) for p in root.glob("*/*/subagents/*.jsonl")]
    # oldest file first, so an original owns its message ids and a --resume copy is the one marked; glob order differs by OS
    paths.sort(key=lambda x: (x[0].stat().st_mtime, str(x[0])))
    for path, sub in paths:
        try:
            if path.stat().st_mtime < since:
                continue
            fh = open(path, "rb")
        except OSError:
            continue
        sess, proj, first = str(path), path.parts[-4 if sub else -2], True
        with fh:
            for raw in fh:
                if b'"type":"assistant"' in raw and b'"usage"' in raw:
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    m = d.get("message") or {}
                    u, mid = m.get("usage"), m.get("id")
                    if not isinstance(u, dict) or not mid:
                        continue
                    t = parse_ts(d.get("timestamp", ""))
                    key = sess + ("#side" if d.get("isSidechain") and not sub else "")
                    if mid in seen or t is None or t < since:
                        if first:  # history copied by --resume, or a session that began before the window
                            D["nobase"].add(key)
                        first = False
                        continue
                    seen.add(mid)
                    first = False
                    if t >= until:
                        continue
                    cw = u.get("cache_creation_input_tokens") or 0
                    cw1 = min(cw, (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0)
                    D["calls"].append(Call(t, m.get("model") or "", key, sub or key != sess, proj,
                                           u.get("input_tokens") or 0, cw - cw1, cw1,
                                           u.get("cache_read_input_tokens") or 0, u.get("output_tokens") or 0))
                elif b"compact_boundary" in raw:
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    t = parse_ts(d.get("timestamp", ""))
                    if d.get("subtype") == "compact_boundary" and t and since <= t < until:
                        D["bounds"][sess].append(t)
                elif not sub and b'"type":"user"' in raw and b'"tool_result"' not in raw:
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    t = parse_ts(d.get("timestamp", ""))
                    if not t or not since <= t < until or d.get("isMeta"):
                        continue
                    text = prompt_text(d)
                    if d.get("isCompactSummary"):
                        D["summaries"].append(len(text) / 3.5)
                    elif text.strip() and not text.lstrip().startswith("<"):
                        D["prompts"].append(t)
    return D


def sessions(calls):
    S = defaultdict(list)
    for c in calls:
        S[c.sess].append(c)
    for cs in S.values():
        cs.sort(key=lambda c: c.t)
    return S


def med(xs, default=0):
    return statistics.median(xs) if xs else default


def calibrate(D, S, base):
    """Post-compaction context = baseline + K; the summary itself is ~`summary` output tokens."""
    ks = []
    for sess, ts in D["bounds"].items():
        cs, b = S.get(sess), base.get(sess)
        if not cs or not b:
            continue
        for t in ts:
            nxt = next((c for c in cs if c.t > t), None)
            if nxt:
                ks.append(nxt.ctx - b)
    k = med(ks, None) if len(ks) >= 5 else None
    return dict(k=int(min(max(k, 10_000), 120_000)) if k else 42_000, k_samples=len(ks),
                summary=int(med(D["summaries"], 8000)), rehydrate=11_000)


def simulate(cs, base, B, C, cal):
    """Re-price one session as if its fixed baseline were B and it auto-compacted at C.
    Upper bound: assumes the work and its quality would not change."""
    D = max(0, base - B) if B else 0
    newbase, K, R = base - D, cal["k"], cal["rehydrate"]
    cw_all = sum(c.cw5 + c.cw1 for c in cs)
    f1 = sum(c.cw1 for c in cs) / cw_all if cw_all else 0
    total, sim, prev, rehyd, compactions = 0.0, 0, None, 0, 0
    for c in cs:
        act = c.ctx
        if prev is None:
            sim = act - D
        elif act >= prev:
            sim += act - prev
        else:  # the real session compacted or was cleared here: follow it
            sim = min(sim, act - D)
        prev = act
        if rehyd:  # after a compaction the model re-reads some files it had already seen
            step = min(rehyd, R // 10)
            sim, rehyd = sim + step, rehyd - step
        fresh = False
        if C and sim > C and sim - (newbase + K) > 20_000:
            total += cost(price(c.model, sim), 0, 0, 0, sim, cal["summary"])
            sim, rehyd, fresh, compactions = newbase + K, R, True, compactions + 1
        sim = max(sim, c.inp)
        cw = c.cw5 + c.cw1
        if fresh:
            cw2 = sim - newbase - c.inp
        elif act and cw > act / 2:  # a cold cache rebuild rewrites the whole (smaller) context
            cw2 = cw * sim // act
        else:
            cw2 = cw
        cw2 = max(0, min(cw2, sim - c.inp))
        f = c.cw1 / cw if cw else f1  # keep this call's 5 min / 1 h mix
        total += cost(price(c.model, sim), c.inp, cw2 * (1 - f), cw2 * f, sim - c.inp - cw2, c.out)
    return total, compactions


def analyze(D, B=50_000, C=200_000, B_sub=25_000):
    calls = D["calls"]
    S = sessions(calls)
    base = {s: cs[0].ctx for s, cs in S.items() if s not in D["nobase"]}
    main = {s: cs for s, cs in S.items() if not cs[0].sub}
    subs = {s: cs for s, cs in S.items() if cs[0].sub}
    cal = calibrate(D, S, base)

    def spend(cs):
        return sum(call_cost(c) for c in cs)

    tot = spend(calls)
    parts = defaultdict(float)
    by_model = defaultdict(float)
    for c in calls:
        p = price(c.model, c.ctx)
        if not p:
            continue
        i, o, r = p
        parts["cache_read"] += c.cr * r / 1e6
        parts["cache_write"] += (c.cw5 * 1.25 + c.cw1 * 2) * i / 1e6
        parts["output"] += c.out * o / 1e6
        parts["input"] += c.inp * i / 1e6
        by_model[next((k for k, *_ in PRICES if k in c.model), "?")] += call_cost(c)

    mcalls = [c for cs in main.values() for c in cs]
    mspend = spend(mcalls) or 1e-9
    rebuild = gaps = gaps_big = 0.0
    for cs in main.values():
        for a, b in zip(cs, cs[1:]):
            if b.cw5 + b.cw1 > b.ctx / 2 and b.ctx > 20_000:
                rebuild += call_cost(b)
            if b.t - a.t > 3600:
                gaps += 1
                gaps_big += b.ctx >= 200_000
    month = defaultdict(list)
    for s, cs in main.items():
        if s in base:
            month[datetime.fromtimestamp(cs[0].t, timezone.utc).strftime("%Y-%m")].append(base[s])
    lens = sorted(len(cs) for cs in main.values())

    def sim_set(group, b, c):
        s, n = 0.0, 0
        for k, cs in group.items():
            v, m = simulate(cs, base.get(k, med([base[x] for x in group if x in base], cs[0].ctx)), b, c, cal)
            s, n = s + v, n + m
        return s, n

    msp = spend(mcalls)
    ssp = spend([c for cs in subs.values() for c in cs])
    sims = {}
    for name, b, c in (("diet", B, None), ("cap", None, C), ("diet+cap", B, C)):
        v, n = sim_set(main, b, c)
        sims[name] = dict(spend=v, saving=1 - v / msp if msp else 0, compactions=n)
    v, _ = sim_set(subs, B_sub, None)
    sims["subagents"] = dict(spend=v, saving=1 - v / ssp if ssp else 0)
    best = sims["diet+cap"]["spend"] + sims["subagents"]["spend"]
    # Omega: what the subagents' tokens would have cost on the main session's usual model
    top = Counter(c.model for c in mcalls).most_common(1)
    main_model = top[0][0] if top else ""
    at_main = sum(cost(price(main_model, c.ctx), c.inp, c.cw5, c.cw1, c.cr, c.out) for cs in subs.values() for c in cs)
    base_main = [base[s] for s in main if s in base]
    return dict(
        sessions=len(main), subagent_runs=len(subs), calls=len(calls), prompts=len(D["prompts"]),
        spend=tot, spend_main=msp, spend_sub=ssp,
        parts={k: v / tot for k, v in parts.items()} if tot else {},
        by_model=dict(sorted(by_model.items(), key=lambda kv: -kv[1])),
        baseline=med(base_main), baseline_p90=sorted(base_main)[int(0.9 * (len(base_main) - 1))] if base_main else 0,
        baseline_sub=med([base[s] for s in subs if s in base]),
        baseline_by_month={m: int(med(v)) for m, v in sorted(month.items())},
        avg_context=sum(c.ctx for c in mcalls) / len(mcalls) if mcalls else 0,
        share_over_200k=sum(call_cost(c) for c in mcalls if c.ctx > 200_000) / mspend,
        share_over_400k=sum(call_cost(c) for c in mcalls if c.ctx > 400_000) / mspend,
        calls_per_session=dict(median=med(lens), p90=lens[int(len(lens) * 0.9)] if lens else 0, max=lens[-1] if lens else 0),
        rebuild_share=rebuild / mspend, idle_gaps=int(gaps), idle_gaps_200k=int(gaps_big),
        compactions=sum(len(v) for v in D["bounds"].values()), calibration=cal,
        settings=dict(baseline=B, cap=C, baseline_sub=B_sub),
        delegation=dict(main_model=main_model, spend=ssp, at_main_model=at_main),
        sims=sims, total_saving=1 - best / tot if tot else 0,
    )


def safe_window(baseline):
    """Auto-compact window for a fixed baseline: + 150k (36k post-compact extra, 33k compact buffer, 80k room), up to 50k."""
    return max(200_000, math.ceil((int(baseline) + 150_000) / 50_000) * 50_000)


def fixed_baseline(cfg, days=14):
    """Fixed baseline per call of the user's heavier main sessions (90th percentile) in the last `days`; None without data.
    The window must fit the heavy projects, not the median: a light median (short `claude -p` runs) hides a 133k project."""
    now = time.time()
    return analyze(load(cfg, now - days * 86400, now + 60))["baseline_p90"] or None


# ---------- output ----------

def k(n):
    return f"{n / 1000:,.0f}k"


def usd(x):
    return f"${x:,.0f}" if x >= 100 else f"${x:,.2f}"


def bar(frac, width=22):
    return "█" * round(frac * width)


def advice(r):
    out = []
    w = r.get("auto_window")
    if isinstance(w, int) and r["baseline_p90"] and w < safe_window(r["baseline_p90"]):
        need = safe_window(r["baseline_p90"])
        out.append(f"Auto-compact window {k(w)} is too small for your heavier sessions ({k(r['baseline_p90'])} baseline): it will "
                   f"compact over and over. Set it to {k(need)}: python scripts/context_audit.py setup --force --no-statusline --window {need}")
    if r["baseline"] > 60_000:
        out.append(f"Fixed baseline is {k(r['baseline'])} per call. Run: python scripts/context_audit.py plan")
    if r["calls_per_session"]["p90"] > 200 or r["share_over_200k"] > 0.4:
        out.append("Long sessions dominate. After the diet, run: python scripts/context_audit.py setup (auto-compact sized to your baseline).")
    if r["rebuild_share"] > 0.05:
        out.append(f"Cold cache rebuilds are {r['rebuild_share']:.0%} of spend. Install the statusline; finish or compact before a break.")
    if r["baseline_sub"] > 40_000:
        out.append(f"Subagents start at {k(r['baseline_sub'])}. Give each agent a `tools:` list (agents/worker-*.md).")
    return out or ["Nothing big to fix. Nice."]


def report(r, days):
    p, s = r["parts"], r["sims"]
    L = [f"tokscope · last {days} days · {r['sessions']} sessions · {r['subagent_runs']} subagent runs · {r['calls']:,} API calls",
         "",
         f"Spend (API-equivalent)         {usd(r['spend'])}   main {usd(r['spend_main'])} · subagents {usd(r['spend_sub'])}"]
    for key, label in (("cache_read", "re-reading context (cache)"), ("cache_write", "writing context to cache"),
                       ("output", "model output"), ("input", "uncached input")):
        L.append(f"  {label:<28} {p.get(key, 0):>4.0%}  {bar(p.get(key, 0))}")
    L.append("  by model: " + " · ".join(f"{m} {usd(v)}" for m, v in list(r["by_model"].items())[:4]))
    dg = r["delegation"]
    if dg["spend"] > 0 and dg["at_main_model"] > dg["spend"]:
        L.append(f"  subagent work: {usd(dg['spend'])} on its own models; the same tokens on {dg['main_model']}: {usd(dg['at_main_model'])}")
    trend = list(r["baseline_by_month"].items())
    L += ["", "Context",
          f"  fixed baseline per call (median)   {k(r['baseline'])}   subagents {k(r['baseline_sub'])}"
          + (f"   ({trend[0][0]} {k(trend[0][1])} -> {trend[-1][0]} {k(trend[-1][1])})" if len(trend) > 1 else ""),
          f"  average context per call           {k(r['avg_context'])}",
          f"  spend on calls over 200k / 400k    {r['share_over_200k']:.0%} / {r['share_over_400k']:.0%}",
          f"  calls per session                  median {r['calls_per_session']['median']:.0f} · p90 {r['calls_per_session']['p90']}",
          f"  cold cache rebuilds                {r['rebuild_share']:.0%} of main spend · {r['idle_gaps']} breaks over 1 h",
          f"  compactions                        {r['compactions']} · after one: baseline + {k(r['calibration']['k'])}",
          "", "Simulated on these same calls (an upper bound: assumes the same work and quality)"]
    st = r["settings"]
    L += [f"  diet: baseline -> {k(st['baseline'])}                  {-s['diet']['saving']:+.0%} main",
          f"  diet + auto-compact at {k(st['cap'])}            {-s['diet+cap']['saving']:+.0%} main",
          f"  auto-compact at {k(st['cap'])} without the diet  {-s['cap']['saving']:+.0%} main"
          + ("   <- do the diet first" if s["cap"]["saving"] < s["diet+cap"]["saving"] / 2 else ""),
          f"  subagents: baseline -> {k(st['baseline_sub'])}             {-s['subagents']['saving']:+.0%} subagents",
          f"  all of it together                  {-r['total_saving']:+.0%}  ({usd(r['spend'] * r['total_saving'])} of {usd(r['spend'])})",
          "", "Next steps"]
    L += [f"  {i}. {a}" for i, a in enumerate(advice(r), 1)]
    return "\n".join(L)


def window_metrics(D, lo, hi):
    calls = [c for c in D["calls"] if lo <= c.t < hi]
    days = max((hi - lo) / 86400, 1e-9)
    prompts = sum(lo <= t < hi for t in D["prompts"])
    S = sessions(calls)
    main = [cs for s, cs in S.items() if not cs[0].sub and s not in D["nobase"]]
    mc = [c for cs in S.values() if not cs[0].sub for c in cs]
    sp = sum(call_cost(c) for c in calls)
    return {"days": days, "calls": len(calls), "prompts": prompts, "spend/day": sp / days,
            "spend/prompt": sp / prompts if prompts else 0,
            "baseline": med([cs[0].ctx for cs in main]), "avg context": sum(c.ctx for c in mc) / len(mc) if mc else 0,
            "calls/prompt": len(mc) / prompts if prompts else 0}


def before_after(cfg, cutover, days):
    """Window metrics for `days` before and after a change date: compare and the before/after card both use this."""
    cut = datetime.fromisoformat(cutover).replace(tzinfo=timezone.utc).timestamp() if "T" not in cutover \
        else parse_ts(cutover)
    lo, hi = cut - days * 86400, min(cut + days * 86400, time.time())
    D = load(cfg, lo, hi)
    return window_metrics(D, lo, cut), window_metrics(D, cut, hi)


def cmd_compare(a, cfg):
    A, B = before_after(cfg, a.cutover, a.days)
    if a.json:
        return print(json.dumps({"before": A, "after": B}, indent=2))
    print(f"before {a.cutover} ({A['days']:.0f} d) vs after ({B['days']:.1f} d)\n")
    print(f"  {'':<14}{'before':>12}{'after':>12}{'change':>9}")
    for key in ("spend/prompt", "spend/day", "baseline", "avg context", "calls/prompt", "prompts"):
        x, y = A[key], B[key]
        f = usd if key.startswith("spend") else (k if key in ("baseline", "avg context") else lambda v: f"{v:,.1f}")
        print(f"  {key:<14}{f(x):>12}{f(y):>12}{(y / x - 1 if x else 0):>+9.0%}")
    print("\n  spend/prompt is the fair number: it does not care how much you worked.")
    if B["days"] < 7:
        print(f"  Only {B['days']:.1f} days after the change so far; give it a week before trusting this.")


MIN_PROMPTS, MIN_DAYS = 50, 3  # fewer prompts or days after the diet is noise, not a result


def diet_cutover(cfg):
    """Epoch of the earliest diet manifest not restored (diet folders only, no -setup suffix); None if no diet.
    The folder name is the local time the diet ran (context_audit names it with datetime.now())."""
    arc = cfg / ".context-diet-archive"
    for name in sorted(m.parent.name for m in arc.glob("*/manifest.json")):
        if not re.fullmatch(r"\d{8}-\d{6}", name):
            continue
        try:
            man = json.loads((arc / name / "manifest.json").read_text(encoding="utf-8"))
            at = datetime.strptime(name, "%Y%m%d-%H%M%S").timestamp()
        except (OSError, ValueError):
            continue
        if isinstance(man, dict) and not man.get("restored"):
            return at
    return None


def savings(cfg, since=None):
    """Spend per prompt: the 14 days before the cutover vs the last 7 days (never before it). Same math as compare."""
    now = time.time()
    cut = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() if since else diet_cutover(cfg)
    if cut is None:
        return dict(status="no-diet", pct=None, prompts_after=0, cutover=None, computed_at=int(now))
    day = since or datetime.fromtimestamp(cut).strftime("%Y-%m-%d")
    lo = cut - 14 * 86400
    D = load(cfg, lo, now)
    before, after = window_metrics(D, lo, cut), window_metrics(D, max(cut, now - 7 * 86400), now)
    n, pct = after["prompts"], None
    if n >= MIN_PROMPTS and now - cut >= MIN_DAYS * 86400 and before["spend/prompt"]:
        pct = round(100 * (after["spend/prompt"] / before["spend/prompt"] - 1), 1)
    return dict(status="ok" if pct is not None else "measuring", pct=pct, prompts_after=n,
                cutover=day, computed_at=int(now))


def savings_line(r):
    if r["status"] == "no-diet":
        return "no diet yet"
    if r["status"] == "measuring":
        return (f"measuring: {r['prompts_after']} prompts after the diet of {r['cutover']} "
                f"(a result needs {MIN_PROMPTS} prompts and {MIN_DAYS} days)")
    p = round(r["pct"])
    return f"diet {'−' if p < 0 else '+'}{abs(p)}%/prompt since {r['cutover']} ({r['prompts_after']} prompts after)"


def cmd_savings(a, cfg):
    r = savings(cfg, a.since)
    if a.write:  # temp file + replace: the statusline may read the file at any moment
        out = cfg / "context-diet" / "savings.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(r, indent=1), encoding="utf-8")
        os.replace(tmp, out)
    print(savings_line(r))


def cmd_card_compare(a, cfg):
    A, B = before_after(cfg, a.since, a.days)
    if not B["calls"]:
        sys.exit(f"no Claude Code calls in the {a.days} days after {a.since}, so there is no after to show yet")
    if not A["calls"]:
        sys.exit(f"no Claude Code calls in the {a.days} days before {a.since}, so there is nothing to compare")
    from card import THEMES, compare_card  # noqa: E402
    return write_card(compare_card(A, B), a.out, THEMES["dark"]["bg"])


def shot_cmd(browser, page, png, profile):
    """Headless Chrome/Edge command: screenshot `page` at exactly 1200 x 630 into `png`, with its own profile."""
    return [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
            f"--user-data-dir={profile}", "--virtual-time-budget=4000",
            "--window-size=1200,630", f"--screenshot={png}", page]


def write_card(svg, out, bg):
    """NAME.png: the card as a 1200 x 630 screenshot. No Chrome or Edge: NAME.svg instead, and a line saying why."""
    if not str(out).lower().endswith(".png"):
        Path(out).write_text(svg, encoding="utf-8")
        return print(f"wrote {out}")
    browser = find_browser()
    if not browser:
        out = str(Path(out).with_suffix(".svg"))
        Path(out).write_text(svg, encoding="utf-8")
        return print(f"wrote {out}: no Chrome or Edge found, so no PNG (set CHROME_PATH to one)")
    png = Path(out).resolve()
    png.unlink(missing_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="tokscope-card-"))
    try:
        (tmp / "card.svg").write_text(svg, encoding="utf-8")
        (tmp / "card.html").write_text(
            f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;overflow:hidden;background:{bg}}}'
            f'img{{display:block}}</style><img src="card.svg" width="1200" height="630">', encoding="utf-8")
        (tmp / "profile").mkdir()
        try:
            subprocess.run(shot_cmd(browser, (tmp / "card.html").as_uri(), png, tmp / "profile"),
                           capture_output=True, timeout=90)
        except (OSError, subprocess.TimeoutExpired):
            pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not png.is_file():
        sys.exit(f"{browser} made no image; try CHROME_PATH=<browser> or --out NAME.svg")
    return print(f"wrote {out}")


def project_table(D, names):
    S = defaultdict(float)
    for c in D["calls"]:
        S[c.proj] += call_cost(c)
    tot = sum(S.values()) or 1
    for p, v in sorted(S.items(), key=lambda kv: -kv[1])[:15]:
        label = p if names else "p-" + hashlib.sha1(p.encode()).hexdigest()[:6]
        print(f"  {label:<40} {usd(v):>10} {v / tot:>5.0%}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", nargs="?", default="report", choices=["report", "compare", "card", "savings"])
    ap.add_argument("cutover", nargs="?", help="compare: the date of the change, YYYY-MM-DD")
    ap.add_argument("--days", type=int, default=None, help="window (default 30; compare: 14 each side)")
    ap.add_argument("--baseline", type=int, default=50_000, help="what-if fixed context per call")
    ap.add_argument("--cap", type=int, default=200_000, help="what-if auto-compact window")
    ap.add_argument("--sub-baseline", type=int, default=25_000)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--projects", action="store_true", help="spend per project (hashed names)")
    ap.add_argument("--names", action="store_true", help="with --projects: show real folder names")
    ap.add_argument("--out", default="tokscope-card.svg", help="card: output file, NAME.png (1200 x 630) or NAME.svg")
    ap.add_argument("--since", default=None, help="card, savings: the date of a change, YYYY-MM-DD")
    ap.add_argument("--write", action="store_true", help="savings: save the result for the statusline")
    a = ap.parse_args(argv)
    cfg = cfg_dir()
    if a.cmd == "compare":
        if not a.cutover:
            sys.exit("usage: tokscope.py compare YYYY-MM-DD [--days 14]")
        a.days = a.days or 14
        return cmd_compare(a, cfg)
    if a.cmd == "savings":
        return cmd_savings(a, cfg)
    if a.cmd == "card" and a.since:
        a.days = a.days or 14
        return cmd_card_compare(a, cfg)
    a.days = a.days or 30
    now = time.time()
    D = load(cfg, now - a.days * 86400, now + 60)
    if not D["calls"]:
        sys.exit(f"no Claude Code transcripts in the last {a.days} days under {cfg / 'projects'}")
    r = analyze(D, a.baseline, a.cap, a.sub_baseline)
    r["auto_window"] = json.loads(read(cfg / "settings.json") or "{}").get("autoCompactWindow")
    if a.cmd == "card":
        from card import THEMES, render  # noqa: E402
        return write_card(render(r, a.days), a.out, THEMES["dark"]["bg"])
    if a.json:
        return print(json.dumps(r, indent=2, default=float))
    print(report(r, a.days))
    if a.projects:
        print("\nBy project")
        project_table(D, a.names)


if __name__ == "__main__":
    main()
