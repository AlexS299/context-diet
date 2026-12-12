#!/usr/bin/env python3
"""recall: find things in a Claude Code session transcript, including the part before a compaction.

Three steps, cheapest first:
  1. search    recall.py PATTERN                index: one short line per transcript line and kind
  2. details   recall.py --show L120            full text of line 120, every segment (--cap chars each)
  3. timeline  recall.py --show L120 --around 2 plus the 2 nearest lines with text on each side

  recall.py [PATTERN] [--show L[,L...]] [--around K] [--cap 4000]
            [--transcript PATH | --session ID] [--cwd DIR] [--max 20] [--width 100]
  PATTERN       case-insensitive regex; if it does not compile, it is searched as plain text
  --show        L120, 120 or 120,135; repeatable; PATTERN is not used with it
  --around K    with --show: K nearest lines with text before and after each shown line
  --cap N       with --show: max chars per segment, then "... [N more chars]"
  --transcript  a session .jsonl file
  --session     <ID>.jsonl in the project folder of --cwd
  (default)     newest .jsonl in <config>/projects/<slug of --cwd>/; --cwd defaults to the current dir

Search kinds: prompt (your text), text (assistant text), tool (tool_use name + input),
result (tool output). Index line: L<line> <kind> <HH:MM> [pre-compact] ...snippet...
One per transcript line and kind (its first match). Newest first.
[pre-compact] marks lines before the LAST compact_boundary.

Stdlib only. Respects CLAUDE_CONFIG_DIR. Read-only.
"""
import argparse, bisect, json, os, re, sys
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


def text_lines(entries):
    """{line_no: (obj, segments)} for each line that has searchable text, in file order."""
    out = {}
    for no, o in entries:
        segs = segments(o)
        if segs:
            out[no] = (o, segs)
    return out


def last_boundary(entries):
    return max((no for no, o in entries if o.get("type") == "system" and o.get("subtype") == "compact_boundary"), default=0)


def hhmm(ts):
    # shortcut: UTC as stored in the transcript, not local time
    return ts[11:16] if isinstance(ts, str) and len(ts) >= 16 else "--:--"


def one_line(text):
    return text.replace("\r", " ").replace("\n", " ")


def head(no, o, kind, cut):
    """L<line> <kind> <HH:MM> [pre-compact]: the start of every index line and --show header."""
    return f"L{no} {kind} {hhmm(o.get('timestamp'))}" + (" [pre-compact]" if no < cut else "")


def snippet(text, m, width):
    pad = max(0, width - (m.end() - m.start())) // 2
    start = max(0, min(m.start() - pad, len(text) - width))
    return "…" + one_line(text[start:start + width]) + "…"


def search(entries, rx, width):
    """Index lines in file order: the first match of each kind in each transcript line."""
    cut = last_boundary(entries)
    hits = []
    for no, (o, segs) in text_lines(entries).items():
        kinds = set()
        for kind, text in segs:
            if kind in kinds:
                continue
            m = next((h for h in rx.finditer(text) if h.group()), None)  # zero-width matches would flood the output
            if m:
                kinds.add(kind)
                hits.append(f"{head(no, o, kind, cut)} {snippet(text, m, width)}")
    return hits


def capped(text, cap):
    return text if len(text) <= cap else f"{text[:cap]}\n… [{len(text) - cap} more chars]"


def neighbour_lines(texts, cut, nums):
    for k in nums:
        o, segs = texts[k]
        for kind, text in segs:
            print(f"{head(k, o, kind, cut)} {one_line(text)[:100]}")


def show(entries, nums, cap, around):
    """Full text of each line in nums, with `around` nearest text lines each side. Returns how many were found."""
    cut = last_boundary(entries)
    texts = text_lines(entries)
    have = sorted(texts)
    found = 0
    for n in nums:
        if n not in texts:
            print(f"L{n}: no such line or no searchable text", file=sys.stderr)
            continue
        found += 1
        i, j = bisect.bisect_left(have, n), bisect.bisect_right(have, n)
        neighbour_lines(texts, cut, have[max(0, i - around):i])
        o, segs = texts[n]
        for kind, text in segs:
            print(head(n, o, kind, cut))
            print(capped(text, cap))
        neighbour_lines(texts, cut, have[j:j + around])
    return found


def line_nums(p, values):
    """Sorted line numbers from --show values: L120, 120 or 120,135."""
    nums = set()
    for v in values:
        for part in v.split(","):
            m = re.fullmatch(r"\s*[Ll]?(\d+)\s*", part)
            if not m:
                p.error(f"--show wants L<line> or a comma list of them, not {part!r}")
            nums.add(int(m.group(1)))
    return sorted(nums)


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pattern", nargs="?")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--transcript")
    src.add_argument("--session")
    p.add_argument("--cwd", default=os.getcwd(), help="project dir the session ran in")
    p.add_argument("--max", type=int, default=20, help="index lines to print")
    p.add_argument("--width", type=int, default=100, help="snippet width in chars")
    p.add_argument("--show", action="append", metavar="L", help="print line L in full (L120, 120 or 120,135); repeatable")
    p.add_argument("--cap", type=int, default=4000, help="with --show: max chars per segment")
    p.add_argument("--around", type=int, default=0, metavar="K", help="with --show: K nearest text lines before and after")
    a = p.parse_args(argv)
    if not a.show and a.pattern is None:
        p.error("give a PATTERN to search, or --show L<line> for full text")
    if a.around and not a.show:
        p.error("--around needs --show")
    path = find_transcript(a)
    if path is None:
        print("no transcript found (check --cwd, --session or --transcript)", file=sys.stderr)
        sys.exit(2)
    entries = load(path)
    if a.show:
        if not show(entries, line_nums(p, a.show), a.cap, a.around):
            sys.exit(2)
        return
    try:
        rx = re.compile(a.pattern, re.I)
    except re.error:
        rx = re.compile(re.escape(a.pattern), re.I)
    hits = search(entries, rx, a.width)
    shown = hits[::-1][: a.max]  # newest first
    for h in shown:
        print(h)
    print(f"{len(hits)} lines match, showing {len(shown)}. Full text: recall.py --show L<line>")


if __name__ == "__main__":
    main()
