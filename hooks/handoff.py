#!/usr/bin/env python3
"""context_diet handoff: a deterministic note before compaction or at session end, an excerpt back after.

  PreCompact, SessionEnd           write <config>/context-diet/handoff/<slug>.<session>.md from the transcript tail
  SessionStart (compact, resume)   print that session's note as additionalContext if it is under 24 h old
  SessionStart (startup, clear)    print docs/progress.md's Next + last 2 log lines, if the project has one
  PreCompact, SessionEnd           also store SessionStart texts; a new 1000+ token one goes to notice.txt
  SessionStart (any)               print up to 3 notice.txt lines once; (startup) ask once about auto-update

No LLM calls. Exits 0 and prints nothing except that one SessionStart JSON object. Stdlib only, Python 3.9+.
Respects CLAUDE_CONFIG_DIR.
"""
import json, os, re, sys, time
from collections import deque
from datetime import datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
from context_audit import injected  # noqa: E402  the one rule for which hook text reaches the model

TAIL_BYTES = 16 * 1024 * 1024  # shortcut: only the last 16 MB of a transcript is read, older work is missed; raise it if long sessions lose notes
FRESH_SECONDS = 24 * 3600
KEEP_SECONDS = 7 * 86400  # older notes are deleted when a new one is written
CTX_LIMIT = 1500
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
NEW_TOKENS = 1000  # a SessionStart text this big that the store has not seen gets a notice
AUDIT = (PLUGIN / "scripts" / "context_audit.py").as_posix()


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


def transcript_lines(data):
    tp = data.get("transcript_path")
    if isinstance(tp, str) and os.path.isfile(tp):
        try:
            return read_tail(tp)
        except OSError:
            pass
    return []


def write_handoff(data, lines):
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return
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


def start_texts(lines):
    """This session's SessionStart texts that reached the model: key (first 50 chars, spaces collapsed) -> tokens (chars / 4).
    shortcut: only the TAIL_BYTES tail is scanned, so a SessionStart line older than that is not seen; raise TAIL_BYTES if notices go missing"""
    out = {}
    for raw in lines:
        if '"attachment"' not in raw or '"hook' not in raw:  # cheap skip before json.loads
            continue
        try:
            o = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        got = injected(o.get("attachment")) if isinstance(o, dict) else None
        if got and got[0] == "SessionStart":
            key = " ".join(got[1].split())[:50]
            if not key.startswith("context-diet"):  # our own text is not new text
                out[key] = max(out.get(key, 0), len(got[1]) // 4)
    return out


def new_start_text(lines):
    """Notes each big SessionStart text the store has not seen in notice.txt, then saves every current key."""
    if not lines:  # no transcript: an empty store would make every text look new later
        return
    cur = start_texts(lines)
    store = cfg_dir() / "context-diet" / "session-start-text.json"
    try:
        old = json.loads(store.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = None
    if isinstance(old, dict):
        new = [(k, n) for k, n in cur.items() if k not in old and n >= NEW_TOKENS]
        if new:
            with open(store.with_name("notice.txt"), "a", encoding="utf-8") as fh:
                for key, n in new:
                    fh.write(f'New text at every session start: "{key}..." ~{n} tokens. See: python {AUDIT} plan .\n')
    else:  # first run, or a broken store: this session is the baseline, stay silent
        old = {}
    store.parent.mkdir(parents=True, exist_ok=True)
    tmp = store.with_name(store.name + ".tmp")
    tmp.write_text(json.dumps({**old, **cur}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, store)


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


def handoff_start(data):
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return None
    if data.get("source") in ("startup", "clear"):
        return progress_excerpt(cwd)
    if data.get("source") not in ("compact", "resume"):
        return None
    path = handoff_path(cwd, data.get("session_id"))
    if not path.is_file() or time.time() - path.stat().st_mtime > FRESH_SECONDS:
        return None
    sec = parse_handoff(path.read_text(encoding="utf-8", errors="replace"))
    return excerpt(path, sec)


def read_json(path):
    """A JSON file as a dict, {} when missing. A broken file raises; the caller then stays silent."""
    return json.loads(path.read_text(encoding="utf-8", errors="replace") or "{}") if path.is_file() else {}


def autoupdate_ask(cfg, data):
    """Once per install: if context-diet has no auto-update, Claude asks the user whether to turn it on."""
    marker = cfg / "context-diet" / "autoupdate-asked"
    if data.get("source") != "startup" or marker.exists():
        return None
    entry = read_json(cfg / "plugins" / "known_marketplaces.json").get("context-diet")
    src = entry.get("source") if isinstance(entry, dict) else None
    auto = read_json(cfg / "settings.json").get("extraKnownMarketplaces", {}).get("context-diet", {}).get("autoUpdate")
    text = None
    if isinstance(src, dict) and src.get("source") != "directory" and entry.get("autoUpdate") is not True and auto is not True:
        text = ("Auto-update for context-diet is off. In your first reply, after the user's request, ask once, in their language, "
                "whether to turn it on. If yes, merge into " + str(cfg / "settings.json") + " (keep other keys): "
                '"extraKnownMarketplaces": {"context-diet": {"source": ' + json.dumps(src, ensure_ascii=False)
                + ', "autoUpdate": true}}. It applies next session (or /plugin > Marketplaces > context-diet > '
                "Enable auto-update). If no, change nothing.")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()  # written even when no text: the question is asked once, or never for a local or auto-updated install
    return text


def notice_text(cfg):
    """Up to 3 lines of notice.txt, once: the file is deleted after it is read."""
    path = cfg / "context-diet" / "notice.txt"
    if not path.is_file():
        return None
    got = [ln for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    path.unlink()
    if not got:
        return None
    return "\n".join(["context-diet notice for the user (mention it once, briefly):"] + got[:3])


def quiet(fn, *args):
    """One SessionStart part: an error there costs only that part, never the others or the session."""
    try:
        return fn(*args)
    except Exception:
        return None


def session_start(data):
    cfg = cfg_dir()
    parts = [quiet(handoff_start, data), quiet(autoupdate_ask, cfg, data), quiet(notice_text, cfg)]
    text = "\n\n".join(p for p in parts if p)
    if text:
        emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})


def emit(obj):
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        return
    if data.get("hook_event_name") in ("PreCompact", "SessionEnd"):
        lines = transcript_lines(data)
        write_handoff(data, lines)
        quiet(new_start_text, lines)
    elif data.get("hook_event_name") == "SessionStart":
        session_start(data)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a hook must never break the session it observes
        pass
    sys.exit(0)
