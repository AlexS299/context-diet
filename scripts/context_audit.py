#!/usr/bin/env python3
"""context_audit: what Claude Code lists in every request, and what you actually used.

  plan     table of skills / commands / agents / plugins with estimated listing tokens and
           uses in the last N days; writes plan.json with the unused ones (archive candidates)
  apply    moves the candidates into <config>/.context-diet-archive/<stamp>/ and disables the
           plugins; writes a manifest after every step. Nothing is ever deleted.
  restore  moves everything back from a manifest (default: the newest one not yet restored);
           --only NAME... brings back single items and keeps the rest archived
  setup    recommended settings (auto-compact window sized to your baseline, 200k min, + lean statusline), reversible

Stdlib only. Respects CLAUDE_CONFIG_DIR. Run apply/restore between sessions, not inside one.
"""
import argparse, glob, json, os, re, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

CHARS_PER_TOKEN = 3.5  # shortcut: rough English average; real numbers come from tokscope


def cfg_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def frontmatter(text):
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    fm, key = {}, None
    for line in (m.group(1).splitlines() if m else []):
        if line[:1] in (" ", "\t") and key:
            fm[key] = (fm[key] + " " + line.strip()).strip()
            continue
        k, sep, v = line.partition(":")
        if sep:
            key = k.strip()
            v = v.strip()
            fm[key] = "" if v in (">", "|", ">-", "|-") else v.strip("\"'")
    return fm


def est(*parts):
    return int(sum(len(p or "") for p in parts) / CHARS_PER_TOKEN) + 8


def item(kind, name, path, fm, mtime):
    desc = (fm.get("description", "") + " " + fm.get("when_to_use", "")).strip()[:1536]
    hidden = fm.get("disable-model-invocation", "").lower() == "true"
    return dict(kind=kind, name=name, path=str(path), tokens=0 if hidden else est(name, desc), mtime=mtime)


def scan_tree(root, prefix=""):
    """Skills (dirs with SKILL.md), commands (*.md under commands/), agents (*.md under agents/)."""
    out = []
    skills, cmds, agents = root / "skills", root / "commands", root / "agents"
    if skills.is_dir():
        for d in sorted(skills.iterdir()):
            md = d / "SKILL.md"
            if md.is_file():
                fm = frontmatter(read(md))
                out.append(item("skill", prefix + (fm.get("name") or d.name), d, fm, md.stat().st_mtime))
    if cmds.is_dir():
        for md in sorted(cmds.rglob("*.md")):
            name = ":".join(md.relative_to(cmds).with_suffix("").parts)
            out.append(item("command", prefix + name, md, frontmatter(read(md)), md.stat().st_mtime))
    if agents.is_dir():
        for md in sorted(agents.rglob("*.md")):
            fm = frontmatter(read(md))
            if fm.get("name"):
                out.append(item("agent", prefix + fm["name"], md, fm, md.stat().st_mtime))
    return out


def plugin_root(cfg, key):
    name, _, market = key.partition("@")
    vers = [Path(p) for p in glob.glob(str(cfg / "plugins" / "cache" / market / name / "*")) if Path(p).is_dir()]
    return max(vers, key=lambda p: p.stat().st_mtime) if vers else None


def usage(cfg, days):
    """Counts uses per name: 'skill:x', 'agent:x', 'mcp:server'. Bare and namespaced names both count."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    cutoff = time.time() - days * 86400
    used = Counter()

    def add(kind, name):
        name = name.strip().lstrip("/")
        if name:
            used[f"{kind}:{name}"] += 1
            used[f"{kind}:{name.split(':')[-1]}"] += 1

    for fp in glob.glob(str(cfg / "projects" / "**" / "*.jsonl"), recursive=True):
        if os.path.getmtime(fp) < cutoff:
            continue
        with open(fp, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"tool_use"' not in line and "command-name" not in line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if (o.get("timestamp") or "") < since:
                    continue
                content = (o.get("message") or {}).get("content")
                if o.get("type") == "assistant" and isinstance(content, list):
                    for b in content:
                        if b.get("type") != "tool_use":
                            continue
                        n, inp = b.get("name") or "", b.get("input") or {}
                        if n == "Skill":
                            add("skill", inp.get("skill") or "")
                        elif n in ("Agent", "Task"):
                            add("agent", inp.get("subagent_type") or "general-purpose")
                        elif n.startswith("mcp__"):
                            used["mcp:" + n.split("__")[1]] += 1
                        elif n == "Read":
                            m = re.search(r"[\\/]skills[\\/]([^\\/]+)[\\/]", inp.get("file_path") or "")
                            if m:
                                add("skill", m.group(1))
                elif o.get("type") == "user":
                    text = content if isinstance(content, str) else " ".join(
                        b.get("text") or "" for b in (content or []) if isinstance(b, dict))
                    for m in re.finditer(r"<command-name>/?([^<\s]+)</command-name>", text):
                        add("skill", m.group(1))
    return used


def injected(att):
    """(hook event, text) when a transcript attachment's hook output reaches the model, else None.
    The one rule for the report and for handoff's new-text check."""
    if not isinstance(att, dict):
        return None
    kind, event = att.get("type"), str(att.get("hookEvent") or "").split(":")[0]
    if not (kind == "hook_additional_context" or (kind == "hook_success" and event in ("SessionStart", "UserPromptSubmit"))):
        return None  # PreToolUse/PostToolUse/Stop output never reaches the model
    c = att.get("content") or att.get("stdout")
    if isinstance(c, list):
        c = "\n".join(s for s in c if isinstance(s, str))
    text = c if isinstance(c, str) else ""
    if not text.strip():
        return None
    if kind == "hook_success" and text.lstrip().startswith("{"):
        try:
            if isinstance(json.loads(text), dict):
                return None  # JSON output: its additionalContext arrives as its own attachment
        except (ValueError, RecursionError):
            pass
    return event, text


def hook_text(cfg, days):
    """Hook output that goes into context (report only), grouped by event + first 50 chars."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
    cutoff = time.time() - days * 86400
    groups = {}
    for fp in glob.glob(str(cfg / "projects" / "**" / "*.jsonl"), recursive=True):
        if os.path.getmtime(fp) < cutoff:
            continue
        with open(fp, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"attachment"' not in line or '"hook' not in line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if (o.get("timestamp") or "") < since:
                    continue
                got = injected(o.get("attachment"))
                if not got:
                    continue
                event, text = got
                sample = " ".join(text.split())[:50]
                g = groups.setdefault((event, sample), dict(event=event, sample=sample, injections=0, chars=0, sessions=set(), text=text))
                g["injections"] += 1
                g["chars"] += len(text)
                g["sessions"].add(fp)
    return sorted(groups.values(), key=lambda g: -g["chars"])


def near_duplicates(rows, limit=0.5):
    """Pairs of hook texts on the same event in the same sessions that share most of their words (Jaccard of 4+ letter
    words): one text paid twice. Catches copies, not two different texts with the same advice."""
    words = [set(re.findall(r"[a-z]{4,}", r["text"].lower())) for r in rows]
    return [(x, y) for i, x in enumerate(rows) for j, y in enumerate(rows) if i < j
            and x["event"] == y["event"] and x["sessions"] & y["sessions"] and words[i] and words[j]
            and len(words[i] & words[j]) / len(words[i] | words[j]) >= limit]


def referenced_text(cfg, extra):
    paths = [cfg / "CLAUDE.md", Path.home() / "CLAUDE.md", Path.cwd() / "CLAUDE.md", *map(Path, extra)]
    paths += [Path(p) for p in glob.glob(str(cfg / "projects" / "*" / "memory" / "*.md"))]
    return "\n".join(read(p) for p in paths)


def is_referenced(name, text):
    bare = name.split(":")[-1]
    return bool(re.search(r"(?<![\w-])" + re.escape(bare) + r"(?![\w-])", text))


def build_plan(cfg, days, extra_refs):
    settings = json.loads(read(cfg / "settings.json") or "{}")
    used, refs = usage(cfg, days), referenced_text(cfg, extra_refs)
    recent = time.time() - days * 86400
    rows = []
    for it in scan_tree(cfg):
        kind = "agent" if it["kind"] == "agent" else "skill"  # commands are invoked like skills
        it["uses"] = used[f"{kind}:{it['name']}"]
        it["verdict"] = ("used" if it["uses"] else "referenced" if is_referenced(it["name"], refs)
                         else "recent" if it["mtime"] > recent else "archive")
        rows.append(it)
    plugins = []
    for key, on in (settings.get("enabledPlugins") or {}).items():
        if not on:
            continue
        root, pname = plugin_root(cfg, key), key.split("@")[0]
        inner = scan_tree(root, pname + ":") if root else []
        uses = sum(used[f"{'agent' if i['kind'] == 'agent' else 'skill'}:{i['name']}"] for i in inner)
        uses += sum(v for k, v in used.items() if k.startswith(f"mcp:plugin_{pname}_"))
        plugins.append(dict(kind="plugin", name=key, path="", tokens=sum(i["tokens"] for i in inner),
                            uses=uses, items=len(inner),
                            verdict="used" if uses else "referenced" if is_referenced(pname, refs) else "archive"))
    return rows, plugins, used


def cmd_plan(a):
    cfg = cfg_dir()
    rows, plugins, used = build_plan(cfg, a.days, a.refs)
    allrows = rows + plugins
    print(f"{'kind':8} {'verdict':10} {'tokens':>6} {'uses':>5}  name")
    for r in sorted(allrows, key=lambda r: (r["verdict"] != "archive", -r["tokens"]))[: a.top]:
        print(f"{r['kind']:8} {r['verdict']:10} {r['tokens']:6} {r['uses']:5}  {r['name']}")
    tot = Counter()
    for r in allrows:
        tot[(r["kind"], "all")] += r["tokens"]
        tot[(r["kind"], "n")] += 1
        if r["verdict"] == "archive":
            tot[(r["kind"], "cut")] += r["tokens"]
            tot[(r["kind"], "ncut")] += 1
    print("\nper request (est.):")
    for k in ("skill", "command", "agent", "plugin"):
        print(f"  {k:8} {tot[(k, 'n')]:4} items {tot[(k, 'all')]:7} tok -> archive {tot[(k, 'ncut')]:4} items, saves {tot[(k, 'cut')]:7} tok")
    print(f"  TOTAL saves ~{sum(tot[(k, 'cut')] for k in ('skill', 'command', 'agent', 'plugin'))} tokens per request")
    mcp = sorted((k[4:], v) for k, v in used.items() if k.startswith("mcp:"))
    print(f"\nMCP servers used in {a.days} days (report only): " + ", ".join(f"{k}:{v}" for k, v in mcp))
    hooks = hook_text(cfg, a.days)
    for h in hooks:
        h["tokens_each"] = int(h["chars"] / h["injections"] / CHARS_PER_TOKEN) + 8  # est() on the average injection
    print(f"\nHook text added to context in {a.days} days (report only):")
    for h in hooks[:10]:
        print(f"  {h['tokens_each']:6} tok  {h['injections']:4}x  {len(h['sessions']):3} sess  {h['event']:16} {h['sample']}")
    ss = [h for h in hooks if h["event"] == "SessionStart"]
    files = set().union(*(h["sessions"] for h in ss))
    if files:
        print(f"  SessionStart hooks: ~{int(sum(h['chars'] for h in ss) / len(files) / CHARS_PER_TOKEN)} tokens"
              f" per session on average ({len(files)} sessions; again after each compact or resume)")
    for x, y in near_duplicates(hooks[:10]):
        print(f"  Near-duplicate text, paid twice: \"{x['sample'][:40]}\" ~ \"{y['sample'][:40]}\"")
    plan = dict(created=datetime.now().isoformat(timespec="seconds"), days=a.days, config=str(cfg),
                items=[dict(kind=r["kind"], name=r["name"], path=r["path"], tokens=r["tokens"]) for r in rows if r["verdict"] == "archive"],
                plugins=[p["name"] for p in plugins if p["verdict"] == "archive"],
                hooks=[dict(event=h["event"], sample=h["sample"], injections=h["injections"], sessions=len(h["sessions"]),
                            tokens_each=h["tokens_each"]) for h in hooks[:10]])
    Path(a.out).write_text(json.dumps(plan, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nplan: {a.out} ({len(plan['items'])} items, {len(plan['plugins'])} plugins). Edit it, then: apply {a.out}")


def sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def write_json(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def cmd_apply(a):
    cfg = cfg_dir()
    plan = json.loads(read(a.plan))
    dest = cfg / ".context-diet-archive" / datetime.now().strftime("%Y%m%d-%H%M%S")
    dest.mkdir(parents=True)
    man = dict(plan=str(a.plan), moves=[], plugins={}, restored=False)
    mpath = dest / "manifest.json"
    for it in plan.get("items", []):
        src = Path(it["path"])
        try:
            rel = src.relative_to(cfg)
        except ValueError:
            print(f"skip (outside config dir): {src}")
            continue
        if not os.path.lexists(src):
            print(f"skip (gone): {src}")
            continue
        dst = dest / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)  # moves a symlink/junction itself, never its target
        man["moves"].append([str(src), str(dst)])
        write_json(mpath, man)
    if plan.get("plugins"):
        sp = cfg / "settings.json"
        settings = json.loads(read(sp) or "{}")
        (dest / "settings.json.bak").write_text(read(sp), encoding="utf-8")
        for key in plan["plugins"]:
            man["plugins"][key] = (settings.get("enabledPlugins") or {}).get(key)
            settings.setdefault("enabledPlugins", {})[key] = False
        write_json(sp, settings)
        man["settings_after"] = sha(sp)
        write_json(mpath, man)
    print(f"archived {len(man['moves'])} items, disabled {len(man['plugins'])} plugins -> {dest}")
    print(f"undo: restore {mpath}")


def latest_manifest(cfg, open_only=False):
    ms = (cfg / ".context-diet-archive").glob("*/manifest.json")
    if open_only:
        ms = [m for m in ms if not json.loads(read(m) or "{}").get("restored")]
    return max(ms, key=lambda p: p.parent.name, default=None)


def cmd_setup(a):
    """Recommended settings, reversible: auto-compact window + the lean statusline."""
    cfg = cfg_dir()
    if not latest_manifest(cfg, open_only=True) and not a.force:
        sys.exit("Do the diet first (plan, then apply): a compact window above a fat baseline compacts "
                 "over and over and costs more, not less. Use --force to skip this check.")
    sp = cfg / "settings.json"
    s = json.loads(read(sp) or "{}")
    status = Path(__file__).resolve().parents[1] / "statusline" / "lean_status.py"
    done = []
    if "autoCompactWindow" not in s or a.force:
        from tokscope import fixed_baseline, k, safe_window  # lazy: tokscope imports this module at load time
        base = fixed_baseline(cfg)
        need = safe_window(base) if base else 200_000
        if a.window is None:
            s["autoCompactWindow"] = need
            if need > 200_000:
                print(f"your fixed baseline is {k(base)} per call; a 200k window would compact over and over, using {k(need)}")
        else:
            s["autoCompactWindow"] = a.window
            if base and a.window < need:
                print(f"warning: a {k(a.window)} window is below {k(need)} for your {k(base)} baseline: it will compact over and over")
        done.append(f"autoCompactWindow = {s['autoCompactWindow']}")
    if not a.no_statusline and (not s.get("statusLine") or a.force):
        s["statusLine"] = {"type": "command",
                           "command": f'"{Path(sys.executable).as_posix()}" -X utf8 "{status.as_posix()}"'}
        done.append("statusLine = lean_status.py")
    elif s.get("statusLine"):
        print("kept your existing statusLine (use --force to replace it)")
    if not done:
        return print("nothing to change")
    dest = cfg / ".context-diet-archive" / datetime.now().strftime("%Y%m%d-%H%M%S-setup")
    dest.mkdir(parents=True)
    mpath = dest / "manifest.json"
    write_json(mpath, dict(plan="setup", moves=[], plugins={}, restored=False))
    track_edit(mpath, sp, json.dumps(s, indent=2, ensure_ascii=False) + "\n")
    print("set: " + "; ".join(done) + f"\nundo: restore {mpath}\nTakes effect in your next session.")


def track_edit(mpath, path, new_text):
    """Edit any text file reversibly: original goes next to the manifest, restore puts it back."""
    path, mpath = Path(path), Path(mpath)
    man = json.loads(read(mpath))
    bak = mpath.parent / "files" / f"{len(man.setdefault('files', []))}-{path.name}"
    bak.parent.mkdir(parents=True, exist_ok=True)
    existed = path.is_file()
    if existed:
        bak.write_bytes(path.read_bytes())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_text, encoding="utf-8")
    man["files"].append([str(path), str(bak) if existed else None, sha(path)])
    write_json(mpath, man)


def track_move(mpath, src):
    """Move a file/dir outside the config dir into the archive, reversibly."""
    src, mpath = Path(src), Path(mpath)
    man = json.loads(read(mpath))
    dst = mpath.parent / "moved" / src.name
    dst.parent.mkdir(parents=True, exist_ok=True)
    os.rename(src, dst)
    man["moves"].append([str(src), str(dst)])
    write_json(mpath, man)


def cmd_restore(a):
    cfg = cfg_dir()
    mpath = Path(a.manifest) if a.manifest else latest_manifest(cfg, open_only=not a.only)
    if not mpath or not mpath.is_file():
        sys.exit("no manifest found")
    man = json.loads(read(mpath))
    if a.only:  # bring back single items, keep the rest archived
        keep, back = [], 0
        for src, dst in man["moves"]:
            if Path(src).stem in a.only or Path(src).name in a.only:
                if not os.path.lexists(src) and os.path.lexists(dst):
                    Path(src).parent.mkdir(parents=True, exist_ok=True)
                    os.rename(dst, src)
                    back += 1
                    continue
            keep.append([src, dst])
        man["moves"] = keep
        write_json(mpath, man)
        print(f"restored {back} of {len(a.only)}; the rest stays archived")
        return
    problems = 0
    for path, bak, after in reversed(man.get("files", [])):
        if sha(path) != after:
            print(f"changed since apply, left as is: {path} (original: {bak})")
            problems += 1
        elif bak:
            os.replace(bak, path)
        else:
            os.remove(path)
    for src, dst in reversed(man["moves"]):
        if os.path.lexists(src) or not os.path.lexists(dst):
            print(f"conflict, left as is: {src}")
            problems += 1
            continue
        Path(src).parent.mkdir(parents=True, exist_ok=True)
        os.rename(dst, src)
    sp, bak = cfg / "settings.json", mpath.parent / "settings.json.bak"
    if man["plugins"] and man.get("settings_after") == sha(sp) and bak.is_file():
        os.replace(bak, sp)  # untouched since apply: put the original bytes back
    elif man["plugins"]:  # edited since apply: undo only our keys
        settings = json.loads(read(sp) or "{}")
        ep = settings.setdefault("enabledPlugins", {})
        for key, prev in man["plugins"].items():
            if ep.get(key) is False:  # only undo what we set; a later manual change wins
                if prev is None:
                    ep.pop(key, None)
                else:
                    ep[key] = prev
        write_json(sp, settings)
    man["restored"] = True
    write_json(mpath, man)
    print(f"restored {len(man['moves']) - problems} items, {len(man['plugins'])} plugins; conflicts: {problems}")


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--days", type=int, default=60)
    pl.add_argument("--out", default="plan.json")
    pl.add_argument("--top", type=int, default=60, help="rows to print")
    pl.add_argument("--refs", nargs="*", default=[], help="extra files whose mentions keep an item")
    ap = sub.add_parser("apply")
    ap.add_argument("plan")
    rs = sub.add_parser("restore")
    rs.add_argument("manifest", nargs="?")
    rs.add_argument("--only", nargs="+", help="names to bring back, e.g. --only pptx seo-audit")
    st = sub.add_parser("setup")
    st.add_argument("--window", type=int, default=None, help="auto-compact window (default: sized to your fixed baseline, 200k without data)")
    st.add_argument("--no-statusline", action="store_true")
    st.add_argument("--force", action="store_true")
    a = p.parse_args(argv)
    {"plan": cmd_plan, "apply": cmd_apply, "restore": cmd_restore, "setup": cmd_setup}[a.cmd](a)


if __name__ == "__main__":
    main()
