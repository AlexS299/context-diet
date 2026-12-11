#!/usr/bin/env python3
"""context_diet handoff: a deterministic note before compaction or at session end, an excerpt back after.

  PreCompact, SessionEnd           write <config>/context-diet/handoff/<slug>.<session>.md from the transcript tail
  SessionStart (compact, resume)   print that session's note as additionalContext if it is under 24 h old
  SessionStart (startup, clear)    print docs/progress.md's Next + last 2 log lines, if the project has one

No LLM calls. Exits 0 and prints nothing except that one SessionStart JSON object. Stdlib only, Python 3.9+.
Respects CLAUDE_CONFIG_DIR.
"""
import json, os, re, sys, time
from collections import deque
from datetime import datetime
from pathlib import Path

TAIL_BYTES = 16 * 1024 * 1024  # shortcut: only the last 16 MB of a transcript is read, older work is missed; raise it if long sessions lose notes
FRESH_SECONDS = 24 * 3600
KEEP_SECONDS = 7 * 86400  # older notes are deleted when a new one is written
CTX_LIMIT = 1500
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def cfg_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def handoff_path(cwd, sid):
    """One note per session: two sessions in the same folder must not read each other's notes."""
    sid = re.sub(r"[^A-Za-z0-9-]", "", str(sid or ""))[:64] or "unknown"
    return cfg_dir() / "context-diet" / "handoff" / f"{re.sub(r'[^A-Za-z0-9]', '-', cwd)}.{sid}.md"


def flat(s, limit=None):
    """One line: whitespace runs collapsed, cut to limit with an ellipsis."""
    s = " ".join(str(s).split())
    if limit and len(s) > limit:
        s = s[: limit - 3] + "..."
    return s


def read_tail(path):
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        if size > TAIL_BYTES:
            fh.seek(size - TAIL_BYTES - 1)
            if fh.read(1) != b"\n":  # window starts mid-line: drop that partial line
                fh.readline()
        data = fh.read()
    return data.decode("utf-8", errors="replace").split("\n")


def touch(d, key):
    d.pop(key, None)  # re-inserting moves the key to the newest end
    d[key] = None


def prompt_text(content):
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):  # tool_result blocks are not prompts; text blocks are
        return " ".join(b["text"] for b in content
                        if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)).strip()
    return ""


def tool_use(b, got):
    name = b.get("name")
    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
    if name in EDIT_TOOLS:
        p = inp.get("file_path") or inp.get("notebook_path")
        if isinstance(p, str) and p:
            touch(got["edited"], p)
    elif name == "Read" and isinstance(inp.get("file_path"), str) and inp["file_path"]:
        touch(got["read"], inp["file_path"])
    elif name == "Bash" and isinstance(inp.get("command"), str):
        first = inp["command"].strip().split("\n")[0].strip()
        if first:
            got["cmds"].append(flat(first, 160))
    elif name == "TodoWrite" and isinstance(inp.get("todos"), list):
        got["plan"] = inp["todos"]
    elif name == "mcp__ccd_turn__update_plan":  # desktop app task list: full list, then step updates
        plan = got["plan"]
        if isinstance(inp.get("items"), list):
            got["plan"] = [dict(t) for t in inp["items"] if isinstance(t, dict)]
            return
        cur = next((i for i, t in enumerate(plan) if t.get("status") == "in_progress"), None)
        if inp.get("advance") and cur is not None:
            plan[cur]["status"] = "completed"
            nxt = next((t for t in plan[cur + 1:] if t.get("status") == "pending"), None)
            if nxt:
                nxt["status"] = "in_progress"
        for n in inp.get("done") or []:
            if isinstance(n, int) and 0 < n <= len(plan):
                plan[n - 1]["status"] = "completed"
        n = inp.get("start")
        if isinstance(n, int) and 0 < n <= len(plan):
            plan[n - 1]["status"] = "in_progress"


def scan(lines):
    """One pass over the JSONL lines, keeping only what the note needs."""
    got = {"prompts": deque(maxlen=8), "edited": {}, "read": {}, "cmds": deque(maxlen=5), "plan": []}
    for raw in lines:
        try:
            o = json.loads(raw)
        except (ValueError, RecursionError):  # blank, cut or mangled line
            continue
        if not isinstance(o, dict) or o.get("isMeta") is True or o.get("isCompactSummary"):
            continue
        msg = o.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if o.get("type") == "user":
            text = prompt_text(content)
            if text and not text.startswith("<"):  # <command-name>, <task-notification> and friends
                got["prompts"].append(flat(text, 300))
        elif o.get("type") == "assistant" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    tool_use(b, got)
    return got


def open_tasks(plan):
    out = []
    for t in plan:
        if not isinstance(t, dict) or t.get("status") == "completed":
            continue
        content = flat(t.get("content") or "", 300)
        if content:
            out.append(f"[{flat(t.get('status') or 'pending', 40)}] {content}")
    return out


def render(sid, cwd, got, now):
    changed = list(got["edited"])  # oldest first
    changed_set = set(changed)
    sections = [
        ("Last prompts", list(got["prompts"])),
        ("Files changed", [flat(p) for p in reversed(changed)][:30]),
        ("Files read", [flat(p) for p in reversed(list(got["read"])) if p not in changed_set][:20]),
        ("Open tasks", open_tasks(got["plan"])),
        ("Last commands", list(got["cmds"])),
    ]
    out = [f"# Handoff {now:%Y-%m-%d %H:%M} · session {sid[:8] or 'unknown'}", f"cwd: {flat(cwd)}"]
    for title, items in sections:
        if items:
            out += ["", f"## {title}"] + [f"- {i}" for i in items]
    return "\n".join(out) + "\n"


def write_handoff(data):
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return
    tp = data.get("transcript_path")
    lines = []
    if isinstance(tp, str) and os.path.isfile(tp):
        try:
            lines = read_tail(tp)
        except OSError:
            pass
    text = render(str(data.get("session_id") or ""), cwd, scan(lines), datetime.now())
    path = handoff_path(cwd, data.get("session_id"))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)  # whole note or nothing, so a resume never reads half of one
    for old in path.parent.glob("*.md"):
        try:
            if time.time() - old.stat().st_mtime > KEEP_SECONDS:
                old.unlink()
        except OSError:
            pass


def parse_handoff(text):
    sec, cur = {}, None
    for line in text.split("\n"):
        if line.startswith("## "):
            cur = sec.setdefault(line[3:].strip(), [])
        elif cur is not None and line.startswith("- "):
            cur.append(line[2:])
    return sec


def excerpt(path, sec):
    """Priority: prompts, then open tasks, then files. Each item is kept whole while the budget lasts."""
    head = f"context-diet handoff ({path})"
    room = CTX_LIMIT - len(head) - 1
    keep = {}
    for key, items in (("Last prompts", sec.get("Last prompts", [])[-3:]),
                       ("Open tasks", sec.get("Open tasks", [])),
                       ("Files changed", sec.get("Files changed", [])[:10])):
        keep[key] = []
        for item in items:
            need = len(item) + 3 + (len(key) + 2 if not keep[key] else 0)  # "- item\n", plus the title once
            if need > room:
                break
            room -= need
            keep[key].append(item)
    lines = [head]
    for key in ("Last prompts", "Files changed", "Open tasks"):
        if keep[key]:
            lines += [key + ":"] + ["- " + i for i in keep[key]]
    return "\n".join(lines)[:CTX_LIMIT]


def progress_excerpt(cwd):
    """Omega: a fresh session gets docs/progress.md's Next and its last two log lines, not the whole file."""
    path = Path(cwd) / "docs" / "progress.md"
    if not path.is_file():
        return None
    sec, cur = {}, None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## "):
            cur = sec.setdefault(line[3:].strip().lower(), [])
        elif cur is not None and line.strip():
            cur.append(flat(line, 400))
    nxt, log = sec.get("next", []), sec.get("log", [])[-2:]
    if not nxt and not log:
        return None
    lines = [f"Project progress ({path}). Grep docs/decisions.md and docs/known-issues.md when the task touches them; "
             "don't read the docs whole."]
    lines += (["Next:"] + nxt if nxt else []) + (["Last log:"] + log if log else [])
    return "\n".join(lines)[:CTX_LIMIT]


def session_start(data):
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return
    if data.get("source") in ("startup", "clear"):
        text = progress_excerpt(cwd)
        if text:
            emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})
        return
    if data.get("source") not in ("compact", "resume"):
        return
    path = handoff_path(cwd, data.get("session_id"))
    if not path.is_file() or time.time() - path.stat().st_mtime > FRESH_SECONDS:
        return
    sec = parse_handoff(path.read_text(encoding="utf-8", errors="replace"))
    emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": excerpt(path, sec)}})


def emit(obj):
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        return
    if data.get("hook_event_name") in ("PreCompact", "SessionEnd"):
        write_handoff(data)
    elif data.get("hook_event_name") == "SessionStart":
        session_start(data)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a hook must never break the session it observes
        pass
    sys.exit(0)
