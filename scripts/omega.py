"""Set a project up for the Omega way of working. Stdlib only.

  python scripts/omega.py init [DIR]     DIR defaults to the current folder

Creates docs/progress.md, docs/decisions.md, docs/known-issues.md and scripts/SCRIPTS.md if missing, and adds the
Omega section to DIR/CLAUDE.md (creating the file if needed). Never overwrites a file, and adds the
section only once.
"""
import argparse, sys
from pathlib import Path

MARK = "<!-- context-diet:omega -->"
SECTION = MARK + """
## How we work (Omega)

- The main session plans, writes briefs and checks results. Bulk work goes to cheap Haiku workers:
  `context-diet:worker-read` (searches, big files, logs), `context-diet:worker-write` (code changes),
  `context-diet:reviewer` (a diff against its brief). Details: the `omega` skill.
- Every brief has Goal, Read, Change and "Done when:" (a command to run, or something to see).
- Before accepting a worker's result, run its Done-when check yourself. If it fails, send it back with the output.
- UI work: check it in a browser at the target sizes (phone 375 px; web pages also 1024 and 1440).
- Session start: a hook shows `docs/progress.md` (Next and the last log lines). Don't read the docs whole:
  grep `docs/decisions.md` and `docs/known-issues.md` when the task touches them.
- Session end: the `omega` skill's wrap-up (progress, decisions, gotchas, scripts, proposed skill edits for approval).
- Repeated mechanical work becomes a script listed in `scripts/SCRIPTS.md`; a hook suggests a matching one.
"""
DOCS = {
    "progress.md": "# Progress\n\n## Next\n- \n\n## Log\n",
    "decisions.md": "# Decisions\n\nWhat's settled, one line each: date, decision, why.\n\n",
    "known-issues.md": "# Known issues\n\nGotchas, one line each: symptom, fix.\n\n",
}
SCRIPTS = ("# Scripts\n\nSaved scripts for repeated tasks, one line per script: a dash, the script name in backticks, "
           "what it does, then `Run:` with the command and `Keys:` with the words a user would say.\n\n")


def init(root):
    root = Path(root).resolve()
    if not root.is_dir():
        sys.exit(f"not a folder: {root}")
    made, kept = [], []
    (root / "docs").mkdir(exist_ok=True)
    (root / "scripts").mkdir(exist_ok=True)
    for name, body in [*DOCS.items(), ("../scripts/SCRIPTS.md", SCRIPTS)]:
        p = (root / "docs" / name).resolve()
        if p.exists():
            kept.append(p)
        else:
            p.write_text(body, encoding="utf-8")
            made.append(p)
    md = root / "CLAUDE.md"
    old = md.read_text(encoding="utf-8") if md.exists() else ""
    if MARK in old:
        kept.append(md)
    else:
        head = old.rstrip() + "\n\n" if old.strip() else f"# {root.name}\n\nWhat this project is: (one line).\n\n"
        md.write_text(head + SECTION, encoding="utf-8")
        made.append(md)
    for p in made:
        print("added  ", p)
    for p in kept:
        print("kept   ", p)
    if old and MARK not in old:
        print("Check that the rules already in CLAUDE.md don't ask to read the docs whole; that's what the hook replaces.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").add_argument("dir", nargs="?", default=".")
    a = ap.parse_args()
    init(a.dir)


if __name__ == "__main__":
    main()
