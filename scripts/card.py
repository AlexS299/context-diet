"""SVG figures for tokscope: the share card and the README charts. Stdlib only.

Numbers only, never names: nothing here reads prompts, paths or project names.
Colours: the dataviz reference palette, slots 1-3 (validated for colour-blind readers in
light and dark), system fonts, labels on every segment so colour never carries meaning alone.
"""
from html import escape

THEMES = {
    "light": dict(bg="#ffffff", ink="#191919", ink2="#666666", grid="#e7e7e7", axis="#c2c2c2",
                  s=("#257de0", "#f47230", "#00b894"), soft="#cce3fd"),
    "dark": dict(bg="#0d1117", ink="#efefef", ink2="#9c9c9c", grid="#30363d", axis="#474747",
                 s=("#338ced", "#e76624", "#00a888"), soft="#1b3a5c"),
}
SANS = "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
MONO = "ui-monospace,'SF Mono','Cascadia Code',Menlo,Consolas,monospace"
REPO = "github.com/AlexS299/context-diet"


def text(x, y, s, size, fill, weight=400, anchor="start", font=SANS, extra=""):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{font}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{escape(str(s))}</text>')


def svg(w, h, body, t, title):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" '
            f'aria-label="{escape(title)}"><title>{escape(title)}</title>'
            f'<rect width="{w}" height="{h}" rx="12" fill="{t["bg"]}"/>{body}</svg>\n')


def bar_path(x, y, w, h, left_round, right_round, r=4):
    """A bar with 4 px rounded corners only on the ends that are not joined to another segment."""
    rl, rr = (r if left_round else 0), (r if right_round else 0)
    w = max(w, rl + rr)
    return (f"M{x + rl},{y} H{x + w - rr} Q{x + w},{y} {x + w},{y + rr} V{y + h - rr} Q{x + w},{y + h} {x + w - rr},{y + h} "
            f"H{x + rl} Q{x},{y + h} {x},{y + h - rl} V{y + rl} Q{x},{y} {x + rl},{y} Z")


def spend_parts(parts):
    return [("re-reading the context", parts.get("cache_read", 0)),
            ("writing the cache", parts.get("cache_write", 0)),
            ("model output", parts.get("output", 0) + parts.get("input", 0))]


def stacked(parts, t, x, y, w, h=28, label_size=15):
    """100% stacked bar, 2 px surface gaps between segments, a label under each segment."""
    segs = spend_parts(parts)
    total = sum(v for _, v in segs) or 1
    out, cx, gap = [], x, 2
    for i, (name, v) in enumerate(segs):
        sw = w * v / total - (gap if i < len(segs) - 1 else 0)
        col = t["s"][i]
        out.append(f'<path d="{bar_path(cx, y, sw, h, i == 0, i == len(segs) - 1)}" fill="{col}">'
                   f'<title>{escape(name)}: {v:.0%}</title></path>')
        out.append(f'<rect x="{cx:.1f}" y="{y + h + 12}" width="10" height="10" rx="2" fill="{col}"/>')
        out.append(text(cx + 16, y + h + 22, f"{v:.0%}", label_size + 3, t["ink"], 700))
        out.append(text(cx, y + h + 44, name, label_size, t["ink2"]))
        cx += sw + gap
    return "".join(out)


W = 640  # README charts: 640 wide so text stays legible when GitHub shrinks them on a phone


def spend_chart(parts, t, title="Where the spend goes (API-equivalent, last 30 days)"):
    body = text(20, 34, title, 20, t["ink"], 600) + stacked(parts, t, 20, 54, W - 40, h=30, label_size=16)
    return svg(W, 150, body, t, title)


def savings_chart(r, t):
    s, st = r["sims"], r["settings"]
    k = lambda n: f"{n / 1000:.0f}k"  # noqa: E731
    rows = [(f"Diet: fixed context {k(r['baseline'])} → {k(st['baseline'])}", s["diet"]["saving"], "main"),
            (f"Auto-compact at {k(st['cap'])}, no diet", s["cap"]["saving"], "main"),
            (f"Diet + auto-compact at {k(st['cap'])}", s["diet+cap"]["saving"], "main"),
            (f"Subagents start at {k(st['baseline_sub'])}", s["subagents"]["saving"], "subagents"),
            ("All of it together", r["total_saving"], "all")]
    x0, bw, top, rh = 300, 260, 84, 46
    title = "Simulated saving on the same 30 days of calls"
    body = [text(20, 34, title, 20, t["ink"], 600),
            text(20, 58, "Upper bound: same work and quality assumed · one developer (n=1)", 15, t["ink2"])]
    body.append(f'<line x1="{x0}" y1="{top - 8}" x2="{x0}" y2="{top + rh * len(rows) - 10}" stroke="{t["axis"]}"/>')
    for i, (name, v, scope) in enumerate(rows):
        y = top + i * rh
        last = scope == "all"
        if last:
            body.append(f'<line x1="20" y1="{y - 6}" x2="{W - 20}" y2="{y - 6}" stroke="{t["grid"]}"/>')
        body.append(text(x0 - 12, y + 19, name, 16, t["ink"], 700 if last else 400, "end"))
        if scope == "subagents":
            body.append(text(x0 - 12, y + 35, "share of subagent spend", 13, t["ink2"], anchor="end"))
        bl = bw * max(v, 0) / 0.5
        if bl >= 1:
            body.append(f'<path d="{bar_path(x0, y + 5, bl, 18, False, True)}" fill="{t["s"][0]}">'
                        f'<title>{escape(name)}: {-v:+.0%}</title></path>')
        body.append(text(x0 + bl + 8, y + 20, f"{-v:+.0%}".replace("-", "−"), 17, t["ink"], 700))
    return svg(W, top + rh * len(rows), "".join(body), t, title)


def baseline_chart(by_month, t):
    """Columns: median fixed context per call, by month."""
    items = list(by_month.items())
    h, x0, base, top = 270, 52, 222, 80
    mx = max(v for _, v in items) * 1.15 or 1
    cw = (W - x0 - 20) / len(items)
    title = "Fixed context per call, before any work starts"
    body = [text(20, 34, title, 20, t["ink"], 600),
            text(20, 58, "Median first call of each session, by month, in tokens", 15, t["ink2"])]
    for g in (50_000, 100_000, 150_000):
        if g < mx:
            gy = base - (base - top) * g / mx
            body.append(f'<line x1="{x0}" y1="{gy:.1f}" x2="{W - 20}" y2="{gy:.1f}" stroke="{t["grid"]}"/>')
            body.append(text(x0 - 8, gy + 5, f"{g // 1000}k", 14, t["ink2"], anchor="end"))
    peak = max(v for _, v in items)
    for i, (m, v) in enumerate(items):
        bh = (base - top) * v / mx
        bx = x0 + i * cw + cw * 0.2
        body.append(f'<path d="{bar_path(bx, base - bh, cw * 0.6, bh, True, True)}" fill="{t["s"][0]}">'
                    f'<title>{m}: {v / 1000:.0f}k tokens</title></path>')
        body.append(f'<rect x="{bx:.1f}" y="{base - 4}" width="{cw * 0.6:.1f}" height="4" fill="{t["s"][0]}"/>')
        if i == 0 or v == peak:
            body.append(text(bx + cw * 0.3, base - bh - 8, f"{v / 1000:.0f}k", 16, t["ink"], 700, "middle"))
        body.append(text(bx + cw * 0.3, base + 22, m[5:] + "/" + m[2:4], 14, t["ink2"], anchor="middle"))
    body.append(f'<line x1="{x0}" y1="{base}" x2="{W - 20}" y2="{base}" stroke="{t["axis"]}"/>')
    return svg(W, h, "".join(body), t, title)


def render(r, days, theme="dark", url=REPO):
    """The share card, 1200 x 630 (the size social sites expect). Percentages and token counts only."""
    t = THEMES[theme]
    k = lambda n: f"{n / 1000:.0f}k"  # noqa: E731
    b = [text(64, 72, "context-diet", 24, t["ink2"], 600, font=MONO),
         text(1136, 72, f"last {days} days · {r['calls']:,} API calls", 20, t["ink2"], anchor="end"),
         text(64, 150, "Where my Claude Code tokens go", 46, t["ink"], 700),
         stacked(r["parts"], t, 64, 186, 1072, h=34, label_size=18),
         text(64, 470, f"{-r['total_saving']:+.0%}".replace("-", "−"), 150, t["ink"], 800),
         text(64, 512, "simulated saving: trim what loads on every call,", 21, t["ink2"]),
         text(64, 540, f"then auto-compact at {k(r['settings']['cap'])} (an upper bound)", 21, t["ink2"])]
    stats = [("Fixed context per call", k(r["baseline"])), ("Average context per call", k(r["avg_context"])),
             ("Spend on cold-cache rebuilds", f"{r['rebuild_share']:.0%}")]
    for i, (label, val) in enumerate(stats):
        y = 350 + i * 76
        b.append(text(700, y, label, 19, t["ink2"]))
        b.append(text(1136, y + 4, val, 40, t["ink"], 700, "end"))
        b.append(f'<line x1="700" y1="{y + 22}" x2="1136" y2="{y + 22}" stroke="{t["grid"]}"/>')
    b.append(text(64, 598, f"Measured on my own machine with tokscope · {url}", 18, t["ink2"]))
    return svg(1200, 630, "".join(b), t, "Where my Claude Code tokens go")


def compare_card(A, B, theme="dark"):
    """Before/after share card, 1200 x 630, from two tokscope.window_metrics() results. Percentages and tokens only."""
    t = THEMES[theme]
    k = lambda n: f"{n / 1000:.0f}k"  # noqa: E731
    pct = lambda x, y: f"{y / x - 1:+.0%}".replace("-", "−") if x else "n/a"  # noqa: E731
    title = "My Claude Code, before and after context-diet"
    rows = [("Cost per day (API-equivalent)", None, "spend/day"),
            ("Average context per call", k, "avg context"),
            ("Fixed context per call (baseline)", k, "baseline")]
    b = [text(64, 72, "context-diet", 24, t["ink2"], 600, font=MONO),
         text(1136, 72, f"{round(A['days'], 1):g} d before · {round(B['days'], 1):g} d after · {A['calls'] + B['calls']:,} API calls",
              20, t["ink2"], anchor="end"),
         text(64, 150, title, 40, t["ink"], 700)]
    for i, (label, fmt, key) in enumerate(rows):
        y = 200 + i * 118
        b.append(text(64, y + 26, label, 22, t["ink2"]))
        if fmt:  # cost is shown as a change only, never in dollars
            b.append(text(64, y + 80, f"{fmt(A[key])} → {fmt(B[key])}", 40, t["ink"], 700))
        b.append(text(1136, y + 80, pct(A[key], B[key]), 52, t["ink"], 800, "end"))
        b.append(f'<line x1="64" y1="{y + 100}" x2="1136" y2="{y + 100}" stroke="{t["grid"]}"/>')
    b.append(text(64, 598, f"Measured on my own machine with tokscope · {REPO}", 18, t["ink2"]))
    return svg(1200, 630, "".join(b), t, title)


def banner(t, w=1280, h=320):
    """README banner: wordmark, one line, and a schematic of context per call under a compact cap."""
    b = [text(64, 132, "context-diet", 64, t["ink"], 700, font=MONO),
         text(66, 180, "Measure where your Claude Code tokens go.", 24, t["ink2"]),
         text(66, 214, "Cut what loads on every call. Keep the quality.", 24, t["ink2"])]
    x0, base, cap, n = 760, 260, 96, 30
    fixed, grow, limit = 26, 0, cap + 46  # schematic: context grows each call, compacts at the line
    for i in range(n):
        grow += 12
        if fixed + grow + 2 > limit:
            grow = 16  # after a compaction: the fixed part plus a short summary
        bx = x0 + i * 15.5
        b.append(f'<rect x="{bx:.1f}" y="{base - fixed}" width="11" height="{fixed}" fill="{t["s"][0]}"/>')
        if grow:
            b.append(f'<path d="{bar_path(bx, base - fixed - grow - 2, 11, grow, True, True, 3)}" fill="{t["soft"]}"/>')
    b.append(f'<line x1="{x0 - 8}" y1="{base - cap - 46}" x2="{x0 + n * 15.5}" y2="{base - cap - 46}" '
             f'stroke="{t["ink2"]}" stroke-dasharray="4 4"/>')
    b.append(text(x0 + n * 15.5, base - cap - 56, "auto-compact", 13, t["ink2"], anchor="end"))
    b.append(text(x0 - 8, base + 26, "fixed context, trimmed", 13, t["ink2"]))
    b.append(text(x0 + n * 15.5, base + 26, "context per call →", 13, t["ink2"], anchor="end"))
    return svg(w, h, "".join(b), t, "context-diet")
