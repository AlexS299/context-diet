#!/usr/bin/env python3
"""lean_status: Claude Code status line. Context fill, and how long the prompt cache stays warm.

  <model> · <ctx>k/<limit>k ▰▰▰▱▱▱▱▱▱▱ <pct>% · cache <m>m
  ... · cache <m>m — finish or /compact          5 min or less left, context >= 100k
  ... · cache cold: next msg re-writes <ctx>k    TTL passed: the next message pays for all of it
  <model> · new session                          no transcript, or no usage yet
  ... · diet −38%/prompt                          measured by tokscope.py savings (cached, see diet_segment)

stdin: Claude Code status JSON (every field optional). Reads only the last 512 KB of the transcript.
The diet segment reads only <config>/context-diet/savings.json.
Never fails: on any error it prints the model name (or nothing) and exits 0.
Env: CONTEXT_DIET_CACHE_TTL (seconds), CONTEXT_DIET_NOW (epoch seconds, tests),
CLAUDE_CODE_AUTO_COMPACT_WINDOW, CLAUDE_CONFIG_DIR, NO_COLOR (any non-empty value turns colours off).
Stdlib only, Python 3.9+.
"""
import json, os, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path

TAIL = 512 * 1024
SAMPLE = 20  # newest main-chain usage records checked for a 1 h cache
WARN_TOKENS = 100000
DEFAULT_LIMIT = 200000
SGR = {"green": "32", "yellow": "33", "red": "31"}
DIET_STALE = 24 * 3600  # savings.json older than this is recomputed in the background
LOCK_AGE = 600  # no second background refresh within this many seconds
TOKSCOPE = Path(__file__).resolve().parents[1] / "scripts" / "tokscope.py"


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


def config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def diet_text(d):
    if d["status"] == "ok":
        p = round(d["pct"])
        return f" · diet {'−' if p < 0 else '+'}{abs(p)}%/prompt"
    return " · diet: measuring" if d["status"] == "measuring" else ""


def start_refresh(cache):
    """Start `tokscope.py savings --write` detached and never wait for it."""
    lock = cache / "savings.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < LOCK_AGE:
        return
    cache.mkdir(parents=True, exist_ok=True)
    lock.touch()
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, "-X", "utf8", str(TOKSCOPE), "savings", "--write"], **kw)


def diet_segment():
    """' · diet −38%/prompt' from the file tokscope wrote; reads no transcript. Missing, old or broken: refresh."""
    text, fresh, cache = "", False, None
    try:
        cache = config_dir() / "context-diet"
        d = json.loads((cache / "savings.json").read_text(encoding="utf-8"))
        text, fresh = diet_text(d), time.time() - float(d["computed_at"]) <= DIET_STALE
    except Exception:  # missing or broken: show nothing, refresh below
        pass
    if not fresh:
        try:
            start_refresh(cache)
        except Exception:  # never break the status bar
            pass
    return text


def main():
    model, line = "", ""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace") or "{}")
        data = data if isinstance(data, dict) else {}
        m = data.get("model")
        model = m.get("display_name") if isinstance(m, dict) else None
        model = model if isinstance(model, str) else ""
        line = status(model, data) + diet_segment()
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
