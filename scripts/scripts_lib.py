#!/usr/bin/env python3
"""Saved scripts across projects: list the indexes, promote scripts several projects use to the global library.

  python scripts/scripts_lib.py list [--project DIR ...] [--all]   indexes and entries; 30 lines unless --all
  python scripts/scripts_lib.py promote [--apply]                  dry run by default; --apply copies and adds lines

Project folders: the cwd in each transcript (first 50 lines), plus --project. A candidate is a name in 2+ project
indexes, or a script file whose content is the same in 2+ projects. Promote never overwrites a different file.
Stdlib only. Respects CLAUDE_CONFIG_DIR.
"""
import argparse, json, os, re, shutil, sys
from pathlib import Path

from context_audit import cfg_dir, sha
from omega import SCRIPTS

ENTRY = re.compile(r"`[^`\s]+\.(?:py|sh|ps1|js|mjs|ts|luau|lua|sql)`")  # same as hooks/scripts_hint.py
RUN = re.compile(r"Run: `([^`]*)`")
LIST_LINES = 30


def global_dir(cfg):
    return cfg / "context-diet" / "scripts"


def transcript_cwd(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= 50:
                    break
                if '"cwd"' not in line:
                    continue
                try:
                    cwd = json.loads(line).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if isinstance(cwd, str) and cwd:
                    return cwd
    except OSError:
        pass
    return None


def project_dirs(cfg, extra):
    cwds = [transcript_cwd(f) for f in sorted((cfg / "projects").glob("*/*.jsonl"))]
    seen, out = set(), []
    for c in [c for c in cwds if c] + extra:
        p = Path(c)
        if not p.is_dir():  # a folder that no longer exists
            continue
        p = p.resolve()
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def project_indexes(folder):
    return [p for p in (folder / "SCRIPTS.md", folder / "scripts" / "SCRIPTS.md") if p.is_file()]


def entries_of(index):
    try:
        lines = index.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return [line for line in lines if line.startswith("- ") and ENTRY.search(line)]


def entry_name(line):
    return Path(ENTRY.search(line).group(0).strip("`")).name


def describe(line):
    return line.partition("Run:")[0].partition("Keys:")[0].rstrip()[:100]


def to_global(line, name, dst):
    """The entry line with its Run: script path changed to dst; None if Run: has no path to the script."""
    m = RUN.search(line)  # shortcut: a Run: path with spaces in it is not handled, check that line by hand
    if not m:
        return None
    toks = m.group(1).split()
    for i, t in enumerate(toks):
        if t == name or t.replace("\\", "/").endswith("/" + name):
            toks[i] = str(dst)
            return line[:m.start(1)] + " ".join(toks) + line[m.end(1):]
    return None


def project_rows(cfg, extra):
    rows = []
    for folder in project_dirs(cfg, extra):
        for index in project_indexes(folder):
            for line in entries_of(index):
                name = entry_name(line)
                f = index.parent / name
                rows.append(dict(project=folder, index=index, name=name, line=line, file=f if f.is_file() else None))
    return rows


def newest(rows):
    return max((r for r in rows if r["file"]), key=lambda r: os.path.getmtime(r["file"]), default=None)


def promote_plan(cfg):
    gdir = global_dir(cfg)
    have = {entry_name(line) for line in entries_of(gdir / "SCRIPTS.md")}
    by_name, by_sha, found = {}, {}, {}
    for r in project_rows(cfg, []):
        by_name.setdefault(r["name"], []).append(r)
        if r["file"]:
            by_sha.setdefault(sha(r["file"]), []).append(r)
    for name, rs in by_name.items():
        if len({r["project"] for r in rs}) >= 2:
            found.setdefault(name, []).extend(rs)
    for rs in by_sha.values():
        if len({r["project"] for r in rs}) >= 2:  # same content: named after its newest copy
            found.setdefault(newest(rs)["name"], []).extend(rs)
    out = []
    for name in sorted(found):
        if name in have:  # already global
            continue
        rs = list({id(r): r for r in found[name]}.values())
        src, dst = newest(rs), gdir / name
        c = dict(name=name, projects=sorted({str(r["project"]) for r in rs}), src=None, dst=dst,
                 index=gdir / "SCRIPTS.md", line=None, copy=False, problem=None)
        if src is None:
            c["problem"] = "no script file next to its index"
        else:
            c.update(src=src["file"], line=to_global(src["line"], name, dst), copy=not dst.exists())
            if c["line"] is None:
                c["problem"] = f"no path to {name} in the Run: part of {src['index']}"
            elif dst.exists() and sha(dst) != sha(src["file"]):
                c["problem"] = f"{dst} exists with different content, left as is"
        out.append(c)
    return out


def cmd_list(a):
    cfg = cfg_dir()
    out = []
    for folder in project_dirs(cfg, a.project):
        for index in project_indexes(folder):
            out.append(str(index))
            out += ["  " + describe(line) for line in entries_of(index)]
    gindex = global_dir(cfg) / "SCRIPTS.md"
    out.append(f"global: {gindex}")
    out += ["  " + describe(line) for line in entries_of(gindex)]
    if not a.all and len(out) > LIST_LINES:
        out = out[:LIST_LINES - 1] + [f"... {len(out) - LIST_LINES + 1} more lines, run with --all"]
    print("\n".join(out))


def cmd_promote(a):
    cands = promote_plan(cfg_dir())
    if not cands:
        return print("no candidates: no script is in 2+ projects without a global copy")
    for c in cands:
        print(f"{c['name']}  in {len(c['projects'])} projects: {', '.join(c['projects'])}")
        if c["problem"]:
            print(f"  skip: {c['problem']}")
            continue
        if not a.apply:
            what = f"copy {c['src']} -> {c['dst']}" if c["copy"] else f"keep {c['dst']} (same content)"
            print(f"  would {what}; add to {c['index']}: {c['line']}")
            continue
        if c["copy"]:
            c["dst"].parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(c["src"], c["dst"])
            print(f"  created {c['dst']}")
        existed = c["index"].is_file()
        text = c["index"].read_text(encoding="utf-8") if existed else SCRIPTS
        if text and not text.endswith("\n"):
            text += "\n"
        c["index"].write_text(text + c["line"] + "\n", encoding="utf-8")
        print(f"  {'changed' if existed else 'created'} {c['index']}")
    print("applied. To undo, delete the created files and the added lines." if a.apply
          else "dry run, nothing changed. Run with --apply to do this.")


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--project", action="append", default=[], metavar="DIR", help="extra project folder, repeatable")
    ls.add_argument("--all", action="store_true", help="print every line, not just 30")
    sub.add_parser("promote").add_argument("--apply", action="store_true")
    a = ap.parse_args()
    {"list": cmd_list, "promote": cmd_promote}[a.cmd](a)


if __name__ == "__main__":
    main()
