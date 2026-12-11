#!/usr/bin/env python3
"""lean_status: Claude Code status line. Context fill, and how long the prompt cache stays warm.

  <model> · <ctx>k/<limit>k ▰▰▰▱▱▱▱▱▱▱ <pct>% · cache <m>m
  ... · cache <m>m — finish or /compact          5 min or less left, context >= 100k
  ... · cache cold: next msg re-writes <ctx>k    TTL passed: the next message pays for all of it
  <model> · new session                          no transcript, or no usage yet

stdin: Claude Code status JSON (every field optional). Reads only the last 512 KB of the transcript.
Never fails: on any error it prints the model name (or nothing) and exits 0.
Env: CONTEXT_DIET_CACHE_TTL (seconds), CONTEXT_DIET_NOW (epoch seconds, tests),
CLAUDE_CODE_AUTO_COMPACT_WINDOW, NO_COLOR (any non-empty value turns colours off).
Stdlib only, Python 3.9+.
"""
import json, os, sys, time
from datetime import datetime, timezone

TAIL = 512 * 1024
SAMPLE = 20  # newest main-chain usage records checked for a 1 h cache
WARN_TOKENS = 100000
DEFAULT_LIMIT = 200000
SGR = {"green": "32", "yellow": "33", "red": "31"}


def env_num(name, cast=int):
    try:
        return cast(os.environ[name])
    except (KeyError, ValueError):
        return None  # unset, empty or not a number


def tok(d, key):
    v = d.get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def ephemeral_1h(usage):
    cc = usage.get("cache_creation")
    return isinstance(cc, dict) and tok(cc, "ephemeral_1h_input_tokens") > 0


def parse_ts(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))  # 3.9 does not take a Z suffix
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def usage_records(path):
    """(epoch, usage) of the newest main-chain assistant records in the transcript tail, newest first."""
    with open(path, "rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        fh.seek(max(0, size - TAIL))
        lines = fh.read().decode("utf-8", "replace").split("\n")  # not splitlines: U+2028 is legal in JSON
    if size > TAIL:
        lines = lines[1:]  # first line may start mid-record
    out = []
    for line in reversed(lines):
        if '"usage"' not in line:
            continue
        try:
            o = json.loads(line)
            if not isinstance(o, dict) or o.get("type") != "assistant" or o.get("isSidechain"):
                continue
            msg = o.get("message")
            usage = msg.get("usage") if isinstance(msg, dict) else None
            if isinstance(usage, dict):
                out.append((parse_ts(o.get("timestamp")), usage))
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue  # malformed line
        if len(out) == SAMPLE:
            break
    return out


def pick_limit(data):
    cw = data.get("context_window")
    cw = cw.get("context_window_size") if isinstance(cw, dict) else None
    for v in (env_num("CLAUDE_CODE_AUTO_COMPACT_WINDOW"), cw):
        if isinstance(v, (int, float)) and v > 0:
            return v
    return DEFAULT_LIMIT


def paint(text, tone):
    if tone and not os.environ.get("NO_COLOR"):
        return f"\x1b[{SGR[tone]}m{text}\x1b[0m"
    return text


def status(model, data):
    parts = [model] if model else []
    path = data.get("transcript_path")
    try:
        recs = usage_records(path) if isinstance(path, str) else []
    except OSError:
        recs = []
    if not recs:
        return " · ".join(parts + ["new session"])
    now = env_num("CONTEXT_DIET_NOW", float)
    now = time.time() if now is None else now
    last_ts, last = recs[0]
    ctx = tok(last, "input_tokens") + tok(last, "cache_creation_input_tokens") + tok(last, "cache_read_input_tokens")
    ttl = env_num("CONTEXT_DIET_CACHE_TTL")
    if ttl is None:
        ttl = 3600 if any(ephemeral_1h(u) for _, u in recs) else 300
    left = ttl - (now - last_ts)
    limit = pick_limit(data)
    pct = round(100 * ctx / limit)
    filled = min(10, max(0, pct // 10))
    tone = "green" if pct < 50 else "yellow" if pct <= 85 else "red"
    ctxk, limitk = round(ctx / 1000), round(limit / 1000)
    parts.append(f"{ctxk}k/{limitk}k " + "▰" * filled + "▱" * (10 - filled) + " " + paint(f"{pct}%", tone))
    mins = int(left // 60)
    if left <= 0:
        parts.append(paint(f"cache cold: next msg re-writes {ctxk}k", "red"))
    elif left <= 300 and ctx >= WARN_TOKENS:
        parts.append(paint(f"cache {mins}m — finish or /compact", "yellow"))
    else:
        parts.append(f"cache {mins}m")
    return " · ".join(parts)


def main():
    model, line = "", ""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace") or "{}")
        data = data if isinstance(data, dict) else {}
        m = data.get("model")
        model = m.get("display_name") if isinstance(m, dict) else None
        model = model if isinstance(model, str) else ""
        line = status(model, data)
    except Exception:  # never break the status bar: model name only, or nothing
        line = model
    try:  # bytes, not print(): Windows text mode would write \r\n
        if line:
            sys.stdout.buffer.write((line + "\n").encode("utf-8"))
            sys.stdout.flush()
    except (AttributeError, OSError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
