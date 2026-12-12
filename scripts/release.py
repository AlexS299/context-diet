"""Publish one change to a Claude Code plugin repo: tests, privacy scan, version bump, commit, push,
optional CI wait, then update the installed plugin. Stops at the first failure. Run with python -X utf8."""
import argparse, json, re, shutil, subprocess, sys, time
from pathlib import Path

from context_audit import cfg_dir

MAX_BYTES = 2 * 1024 * 1024
# The label is printed instead of the match, so a secret never reaches the terminal.
SECRETS = [
    ("sk-ant key", re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("AWS key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Slack token", re.compile(r"xox[abp]-[A-Za-z0-9-]{10,}")),
]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
VERSION = re.compile(r'("version"\s*:\s*")(\d+)\.(\d+)\.(\d+)(")')


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def last_line(r):
    lines = [s.strip() for s in (r.stdout + r.stderr).splitlines() if s.strip()]
    return lines[-1] if lines else f"exit code {r.returncode}"


def fail(msg):
    print(f"release stopped: {msg}", file=sys.stderr)
    return 1


def rules(cfg):
    """(label, regex, print_match) per privacy rule. Private terms come from the config dir, never the repo."""
    home = Path.home().name
    out = [(label, rx, False) for label, rx in SECRETS]
    out += [("email", EMAIL, True), ("uuid", UUID, True)]
    if home:
        # only as a folder in a path: a bare common name ("admin", "dev") would block every release
        out.append(("home", re.compile(r"(?:users|home)[\\/-]+" + re.escape(home) + r"\b", re.I), True))
    terms = cfg / "context-diet" / "private-terms.txt"
    lines = terms.read_text(encoding="utf-8-sig", errors="replace").splitlines() if terms.is_file() else []
    for t in (s.strip() for s in lines):
        if t and not t.startswith("#"):
            out.append((t, re.compile(re.escape(t), re.I), True))
    return out


def allowed_email(e):
    e = e.lower()
    return e == "noreply@anthropic.com" or e.endswith(("@example.com", "@users.noreply.github.com"))


def scan_text(name, text, rule_list):
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        for label, rx, show in rule_list:
            for m in rx.finditer(line):
                if rx is EMAIL and allowed_email(m.group(0)):
                    continue
                hits.append(f"{name}:{n}: {m.group(0) if show else label}")
    return hits


def scan(repo, files, rule_list):
    hits = []
    for rel in files:
        p = repo / rel
        if not p.is_file() or p.stat().st_size > MAX_BYTES:
            continue
        data = p.read_bytes()
        if b"\0" in data[:8000]:
            continue  # binary
        hits += scan_text(rel, data.decode("utf-8", errors="replace"), rule_list)
    return hits


def bump_version(text, kind):
    """Return (old, new, new_text) with only the version number changed, or None if there is none."""
    m = VERSION.search(text)
    if not m:
        return None
    major, minor, patch = int(m[2]), int(m[3]), int(m[4])
    new = f"{major}.{minor + 1}.0" if kind == "minor" else f"{major}.{minor}.{patch + 1}"
    old = f"{m[2]}.{m[3]}.{m[4]}"
    return old, new, text[:m.start()] + m[1] + new + m[5] + text[m.end():]


def wait_ci(repo, sha):
    if not shutil.which("gh"):
        print("ci: gh not found, not waiting for CI")
        return 0
    runs = []
    for _ in range(12):  # the run appears a few seconds after the push
        r = run(["gh", "run", "list", "--commit", sha, "--json", "databaseId", "--limit", "1"], repo)
        if r.returncode:
            return fail(f"gh run list failed: {last_line(r)}")
        runs = json.loads(r.stdout or "[]")
        if runs:
            break
        time.sleep(5)
    if not runs:
        return fail(f"no CI run for {sha[:7]} after 60 s")
    rid = str(runs[0]["databaseId"])
    watch = run(["gh", "run", "watch", rid, "--exit-status"], repo)
    view = run(["gh", "run", "view", rid, "--json", "jobs"], repo)
    if view.returncode:
        return fail(f"gh run view failed: {last_line(view)}")
    for job in json.loads(view.stdout)["jobs"]:
        print(f"ci {job['name']}: {job['conclusion'] or job['status']}")
    if watch.returncode:
        return fail(f"CI run {rid} failed")
    return 0


def update_plugin(repo, dry):
    mp, pj = repo / ".claude-plugin" / "marketplace.json", repo / ".claude-plugin" / "plugin.json"
    if not (mp.is_file() and pj.is_file()):
        print("plugin: skipped (no .claude-plugin/marketplace.json)")
        return 0
    market = json.loads(mp.read_text(encoding="utf-8-sig"))["name"]
    plugin = json.loads(pj.read_text(encoding="utf-8-sig"))["name"]
    key = f"{plugin}@{market}"
    claude = shutil.which("claude")
    if not claude:
        print("plugin: skipped (claude CLI not on PATH)")
        return 0
    if key not in run([claude, "plugin", "list"], repo).stdout:
        print(f"plugin: skipped ({key} not installed)")
        return 0
    if dry:
        print(f"dry run: would run claude plugin marketplace update {market}, then claude plugin update {key}")
        return 0
    for args in (["plugin", "marketplace", "update", market], ["plugin", "update", key]):
        r = run([claude, *args], repo)
        if r.returncode:
            return fail(f"claude {' '.join(args)} failed: {last_line(r)}")
        print(f"claude {' '.join(args)}: {last_line(r)}")
    return 0


def main(argv=None):
    for s in (sys.stdout, sys.stderr):  # claude prints ✔; a piped Windows console is cp1252
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="Test, scan, bump, commit, push and update a plugin repo.")
    ap.add_argument("message", help="commit message")
    ap.add_argument("--bump", choices=["patch", "minor", "none"], default="patch")
    ap.add_argument("--trailer", default="", help="text added after a blank line in the commit message")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--wait", action="store_true", help="wait for the CI run of the pushed commit")
    ap.add_argument("--dry-run", action="store_true", help="run the checks and show the rest, change nothing")
    ap.add_argument("--repo", default=".", help="repo folder (default: current)")
    a = ap.parse_args(argv)
    dry, repo = a.dry_run, Path(a.repo).resolve()
    pj = repo / ".claude-plugin" / "plugin.json"

    # 1. a git repo at its top, with something to commit
    if not repo.is_dir():
        return fail(f"no such folder: {repo}")
    top = run(["git", "rev-parse", "--show-toplevel"], repo)
    if top.returncode or Path(top.stdout.strip()).resolve() != repo:
        return fail(f"not the top of a git repo: {repo}")
    if a.bump == "none" and not run(["git", "status", "--porcelain"], repo).stdout.strip():
        return fail("nothing to commit (and --bump none)")
    bump = None
    if a.bump != "none":
        if not pj.is_file():
            return fail("no .claude-plugin/plugin.json to bump (use --bump none)")
        bump = bump_version(pj.read_bytes().decode("utf-8"), a.bump)
        if bump is None:
            return fail('no semver "version" in .claude-plugin/plugin.json')

    # 2. tests
    if (repo / "tests").is_dir():
        t = run([sys.executable, "-X", "utf8", "-m", "unittest", "discover", "tests"], repo)
        if t.returncode:
            return fail(f"tests failed: {last_line(t)}")
        print(f"tests: {last_line(t)}")

    # 3. privacy scan of every file that would be committed
    ls = run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], repo)
    if ls.returncode:
        return fail("git ls-files failed")
    files = [f for f in ls.stdout.split("\0") if f]
    msg = a.message + (f"\n\n{a.trailer}" if a.trailer else "")
    rule_list = rules(cfg_dir())
    hits = scan_text("commit message", msg, rule_list) + scan(repo, files, rule_list)
    if hits:
        for h in hits[:20]:
            print(h)
        if len(hits) > 20:
            print(f"... {len(hits) - 20} more")
        return fail(f"privacy scan found {len(hits)} hit(s); nothing committed")
    print(f"privacy scan: {len(files)} files, clean")

    # 4-5. version bump, then commit everything
    if bump:
        print(f"{'dry run: would bump' if dry else 'version:'} {bump[0]} -> {bump[1]}")
    sha = ""
    if dry:
        print(f"dry run: would commit: {a.message}")
    else:
        if bump:
            pj.write_bytes(bump[2].encode("utf-8"))
        for cmd in (["git", "add", "-A"], ["git", "commit", "-m", msg]):
            c = run(cmd, repo)
            if c.returncode:
                return fail(f"{' '.join(cmd[:2])} failed: {last_line(c)}")
        sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
        print(f"committed {sha[:7]}: {a.message}")

    # 6. push, optionally wait for CI
    if a.no_push:
        print("push: skipped (--no-push)" + ("; CI not waited for" if a.wait else ""))
    elif dry:
        print("dry run: would push" + (" and wait for CI" if a.wait else ""))
    else:
        p = run(["git", "push"], repo)
        if p.returncode:
            return fail(f"push failed: {last_line(p)}")
        print(f"pushed {sha[:7]}")
        if a.wait:
            ci = wait_ci(repo, sha)
            if ci:
                return ci

    # 7. update the installed plugin
    rc = update_plugin(repo, dry)
    if dry and not rc:
        print("dry run: nothing changed")
    return rc


if __name__ == "__main__":
    sys.exit(main())
