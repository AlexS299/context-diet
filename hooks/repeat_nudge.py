#!/usr/bin/env python3
"""context_diet repeat nudge: one line of context on the 4th consecutive call of a batchable tool family.

  PostToolUse (browser, computer, claude-in-chrome, Roblox_Studio, playwright tools)
    prints one hookSpecificOutput object at run 4, then at 14, 24, ... Silent otherwise.

No LLM calls. Exits 0 and prints nothing except that one JSON object. Stdlib only, Python 3.9+.
"""
import json, os, re, sys

TAIL_BYTES = 256 * 1024  # shortcut: only the last 256 KB of a transcript is read, a run that starts earlier is counted short; raise it if long runs go unseen
BATCHABLE = re.compile(r"browser|computer|claude-in-chrome|Roblox_Studio|playwright", re.IGNORECASE)


def family(name):
    parts = name.split("__", 2)
    return parts[1] if len(parts) == 3 and parts[0] == "mcp" and parts[1] else name


def read_tail(path):
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if size > TAIL_BYTES:
            fh.seek(size - TAIL_BYTES - 1)
            if fh.read(1) != b"\n":  # window starts mid-line: drop that partial line
                fh.readline()
        data = fh.read()
    return data.decode("utf-8", errors="replace").split("\n")


def collect(lines):
    """Tool names of assistant tool_use blocks, in order; a repeated id is kept once. Returns (names, ids)."""
    names, ids = [], set()
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, RecursionError):  # blank, cut or mangled line
            continue
        if not isinstance(o, dict) or o.get("type") != "assistant":
            continue
        msg = o.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict) or b.get("type") != "tool_use" or not isinstance(b.get("name"), str):
                continue
            tid = b.get("id") if isinstance(b.get("id"), str) else None
            if tid is not None:
                if tid in ids:
                    continue
                ids.add(tid)
            names.append(b["name"])
    return names, ids


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict) or data.get("hook_event_name") != "PostToolUse":
        return
    name = data.get("tool_name")
    if not isinstance(name, str) or not BATCHABLE.search(name) or "batch" in name.lower():
        return
    tp = data.get("transcript_path")
    if not isinstance(tp, str) or not os.path.isfile(tp):
        return
    try:
        names, ids = collect(read_tail(tp))
    except OSError:
        return
    fam = family(name)
    run = 0
    for n in reversed(names):  # trailing run of this family
        if family(n) != fam:
            break
        run += 1
    tid = data.get("tool_use_id")
    if isinstance(tid, str) and tid:
        if tid not in ids:  # the transcript may not have the current call yet
            run += 1
    elif not names or names[-1] != name:
        run += 1
    if run == 4 or (run > 4 and (run - 4) % 10 == 0):
        text = (f"context-diet: {run} {fam[:60]} calls in a row. If the next steps don't need the last result, "
                "send them as one batch call or one script that prints a short summary. "
                "If this flow will come back, save the script and add a line to SCRIPTS.md.")  # family cap keeps text under 300 chars
        emit({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}})


def emit(obj):
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a hook must never break the session it observes
        pass
    sys.exit(0)
