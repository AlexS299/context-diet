#!/usr/bin/env python3
"""context_diet scripts hint: a UserPromptSubmit hook that names saved scripts the prompt may fit.

Reads SCRIPTS.md indexes: <cwd>/SCRIPTS.md, <cwd>/scripts/SCRIPTS.md, <config>/context-diet/scripts/SCRIPTS.md.
An entry is a "- " line with a backticked script name. Words after "Keys:" count double. Score >= 2 is a match;
the best 3 go out as additionalContext. No match prints nothing. No LLM calls. Exits 0 always.
Stdlib only, Python 3.9+. Respects CLAUDE_CONFIG_DIR.
"""
import json, os, re, sys
from pathlib import Path

ENTRY = re.compile(r"`[^`\s]+\.(?:py|sh|ps1|js|mjs|ts|luau|lua|sql)`")
STOP = {"the", "and", "for", "with", "this", "that", "from", "into", "run", "use", "using",
        "python", "script", "scripts", "file", "files", "keys", "then"}
HEB_PREFIX = "הובלמשכ"  # Hebrew prefix letters: ה ו ב ל מ ש כ
MIN_SCORE = 2
TOP = 3
ENTRY_LIMIT = 240
TEXT_LIMIT = 900  # shortcut: a long index path can cut the Indexes tail, raise it if that matters
NOT_USER = ("<task-notification>", "<agent-message")  # background events and agent reports, not the user asking
HEADER = "Saved scripts that may fit this task (run one instead of redoing the steps; check its usage line first):\n"


def cfg_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def words(text):
    """Lowercase tokens of 3+ chars minus stopwords. A Hebrew prefix letter also yields the bare word."""
    out = set()
    for w in re.findall(r"\w+", text.lower()):
        if len(w) < 3 or w in STOP:
            continue
        out.add(w)
        if len(w) >= 4 and w[0] in HEB_PREFIX:
            out.add(w[1:])
    return out


def read_lines(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, ValueError):  # missing index, or a path with a NUL byte
        return []


def index_paths(cwd):
    paths = [cfg_dir() / "context-diet" / "scripts" / "SCRIPTS.md"]
    if cwd:  # no cwd: skip the project indexes rather than reading the hook's own directory
        paths = [Path(cwd) / "SCRIPTS.md", Path(cwd) / "scripts" / "SCRIPTS.md"] + paths
    return paths


def hint_text(prompt, cwd):
    pw = words(prompt)
    hits, used = [], []
    for path in index_paths(cwd):
        for line in read_lines(path):
            if not line.startswith("- ") or not ENTRY.search(line):
                continue
            head, _, keys = line.partition("Keys:")
            head = head.partition("Run:")[0]  # the command's paths would match any prompt that holds a path
            weight = {w: 1 for w in words(head)}
            weight.update({w: 2 for w in words(keys)})
            score = sum(v for w, v in weight.items() if w in pw)
            if score >= MIN_SCORE:
                hits.append((score, line))  # file order kept, so the stable sort below breaks ties by it
                if path not in used:
                    used.append(path)
    if not hits:
        return None
    top = sorted(hits, key=lambda h: -h[0])[:TOP]
    # Keys are for matching only: drop them so the Run: part fits the limit
    text = HEADER + "\n".join(line.partition("Keys:")[0].rstrip()[:ENTRY_LIMIT] for _, line in top)
    text += "\nIndexes: " + ", ".join(str(p) for p in used)
    return text[:TEXT_LIMIT]


def emit(obj):
    sys.stdout.buffer.write((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.flush()


def main():
    data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or any(m in prompt for m in NOT_USER):
        return
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else ""
    text = hint_text(prompt, cwd)
    if text:
        emit({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}})


if __name__ == "__main__":
    try:
        main()
    except Exception:  # a hook must never break the session it observes
        pass
    sys.exit(0)
