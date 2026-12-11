#!/usr/bin/env python3
"""recall: grep a Claude Code session transcript, including the part before a compaction.

  recall.py PATTERN [--transcript PATH | --session ID] [--cwd DIR] [--max 15] [--width 240]

  PATTERN       case-insensitive regex; if it does not compile, it is searched as plain text
  --transcript  a session .jsonl file
  --session     <ID>.jsonl in the project folder of --cwd
  (default)     newest .jsonl in <config>/projects/<slug of --cwd>/; --cwd defaults to the current dir

Search kinds: prompt (your text), text (assistant text), tool (tool_use name + input),
result (tool output). One line per hit: L<line> <kind> <HH:MM> [pre-compact] ...snippet...
[pre-compact] marks lines before the LAST compact_boundary. Newest hits first.

Stdlib only. Respects CLAUDE_CONFIG_DIR. Read-only.
"""
import argparse, json, os, re, sys
from pathlib import Path


def cfg_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def slug(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


def find_transcript(a):
    if a.transcript:
        p = Path(a.transcript)
    else:
        folder = cfg_dir() / "projects" / slug(os.path.abspath(a.cwd))
        if a.session:
            p = folder / f"{a.session}.jsonl"
        else:
            p = max((f for f in folder.glob("*.jsonl") if f.is_file()), key=lambda f: f.stat().st_mtime, default=None)
    return p if p and p.is_file() else None


def load(path):
    """(line_no, obj) for each line that parses as a JSON object; malformed lines are skipped."""
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for no, line in enumerate(fh, 1):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict):
                out.append((no, o))
    return out


def blocks(content):
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def flat_text(content):
    return "\n".join(b.get("text") or "" for b in blocks(content) if b.get("type") == "text")


def segments(o):
    """(kind, text) pieces of one transcript line that can hold a hit."""
    if o.get("isMeta"):
        return []
    typ, msg = o.get("type"), o.get("message")
    out = []
    for b in blocks(msg.get("content") if isinstance(msg, dict) else None):
        btype = b.get("type")
        if typ == "user" and btype == "text":
            out.append(("prompt", b.get("text") or ""))
        elif typ == "user" and btype == "tool_result":
            out.append(("result", flat_text(b.get("content"))))
        elif typ == "assistant" and btype == "text":
            out.append(("text", b.get("text") or ""))
        elif typ == "assistant" and btype == "tool_use":
            out.append(("tool", f"{b.get('name') or ''} {json.dumps(b.get('input'), ensure_ascii=False)}"))
    return out


def hhmm(ts):
    # shortcut: UTC as stored in the transcript, not local time
    return ts[11:16] if isinstance(ts, str) and len(ts) >= 16 else "--:--"


def snippet(text, m, width):
    pad = max(0, width - (m.end() - m.start())) // 2
    start = max(0, min(m.start() - pad, len(text) - width))
    return "…" + text[start:start + width].replace("\r", " ").replace("\n", " ") + "…"


def search(entries, rx, width):
    """Hit lines in file order."""
    cut = max((no for no, o in entries if o.get("type") == "system" and o.get("subtype") == "compact_boundary"), default=0)
    hits = []
    for no, o in entries:
        for kind, text in segments(o):
            for m in rx.finditer(text):
                if m.group():  # zero-width matches would flood the output
                    tag = "[pre-compact] " if no < cut else ""
                    hits.append(f"L{no} {kind} {hhmm(o.get('timestamp'))} {tag}{snippet(text, m, width)}")
    return hits


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pattern")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--transcript")
    src.add_argument("--session")
    p.add_argument("--cwd", default=os.getcwd(), help="project dir the session ran in")
    p.add_argument("--max", type=int, default=15, help="hits to print")
    p.add_argument("--width", type=int, default=240, help="snippet width in chars")
    a = p.parse_args(argv)
    path = find_transcript(a)
    if path is None:
        print("no transcript found (check --cwd, --session or --transcript)", file=sys.stderr)
        sys.exit(2)
    try:
        rx = re.compile(a.pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(a.pattern), re.I)
    hits = search(load(path), rx, a.width)
    shown = hits[::-1][: a.max]  # newest first
    for h in shown:
        print(h)
    print(f"{len(hits)} hits, showing {len(shown)}")


if __name__ == "__main__":
    main()
