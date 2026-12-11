"""scripts_lib CLI, run as a subprocess against a temp CLAUDE_CONFIG_DIR and fake project folders."""
import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "scripts" / "scripts_lib.py"


def entry(name, text="does a thing", keys="widgets"):
    return f"- `{name}` — {text}. Run: `python scripts/{name} URL`. Keys: {keys}"


def snapshot(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}


class ScriptsLibTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cfg = self.root / "config"
        self.alpha, self.beta, self.gamma = (self.root / n for n in ("alpha", "beta", "gamma"))
        for p in (self.alpha, self.beta, self.gamma):
            p.mkdir()
        self.gdir = self.cfg / "context-diet" / "scripts"
        self.gindex = self.gdir / "SCRIPTS.md"

    def tearDown(self):
        self.tmp.cleanup()

    def link(self, cwd):
        """A transcript whose first line names cwd, as Claude Code writes them."""
        d = self.cfg / "projects" / cwd.name
        d.mkdir(parents=True, exist_ok=True)
        (d / "session.jsonl").write_text(json.dumps({"type": "user", "cwd": str(cwd)}) + "\n", encoding="utf-8")

    def project(self, proj, *entries, files=None, transcript=True):
        """scripts/SCRIPTS.md with these lines, and the script files next to it."""
        idx = proj / "scripts" / "SCRIPTS.md"
        idx.parent.mkdir(parents=True, exist_ok=True)
        idx.write_text("# Scripts\n\n" + "\n".join(entries) + "\n", encoding="utf-8")
        for name, body in (files or {}).items():
            (idx.parent / name).write_text(body, encoding="utf-8")
        if transcript:
            self.link(proj)

    def cli(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        return subprocess.run([sys.executable, "-X", "utf8", str(LIB), *args], capture_output=True, env=env,
                              encoding="utf-8", timeout=60)

    def test_list_shows_project_and_global_entries(self):
        self.project(self.alpha, entry("tool.py", "tool alpha does"))
        self.project(self.gamma, entry("extra.py", "extra gamma does"), transcript=False)
        self.link(self.root / "gone")  # a transcript for a folder that no longer exists
        self.gdir.mkdir(parents=True)
        self.gindex.write_text("# Scripts\n\n" + entry("glob.py", "global one") + "\n", encoding="utf-8")
        r = self.cli("list", "--project", str(self.gamma))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(str((self.alpha / "scripts" / "SCRIPTS.md").resolve()), r.stdout)
        self.assertIn("tool alpha does", r.stdout)
        self.assertIn("extra gamma does", r.stdout)
        self.assertIn("global one", r.stdout)
        self.assertNotIn("Run:", r.stdout)

    def test_list_stops_at_30_lines_unless_all(self):
        self.project(self.alpha, *[entry(f"s{i}.py", f"script {i}") for i in range(40)])
        short = self.cli("list").stdout.splitlines()
        self.assertLessEqual(len(short), 30)
        self.assertIn("--all", short[-1])
        self.assertGreater(len(self.cli("list", "--all").stdout.splitlines()), 40)

    def test_same_name_in_two_projects_is_a_candidate_and_dry_run_changes_nothing(self):
        self.project(self.alpha, entry("tool.py"), files={"tool.py": "print(1)\n"})
        self.project(self.beta, entry("tool.py"), files={"tool.py": "print(2)\n"})
        before = snapshot(self.root)
        r = self.cli("promote")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tool.py  in 2 projects", r.stdout)
        self.assertEqual(before, snapshot(self.root))

    def test_same_content_under_different_names_is_a_candidate(self):
        self.project(self.alpha, entry("a.py"), files={"a.py": "same\n"})
        self.project(self.beta, entry("b.py"), files={"b.py": "same\n"})
        os.utime(self.alpha / "scripts" / "a.py", (1000, 1000))  # b.py is the newest copy
        r = self.cli("promote")
        self.assertIn("b.py  in 2 projects", r.stdout)

    def test_apply_copies_one_global_line_and_is_idempotent(self):
        self.project(self.alpha, entry("tool.py", "old words"), files={"tool.py": "print(1)\n"})
        self.project(self.beta, entry("tool.py", "new words"), files={"tool.py": "print(2)\n"})
        os.utime(self.alpha / "scripts" / "tool.py", (1000, 1000))  # beta's copy is the newest
        before = snapshot(self.root)
        r = self.cli("promote", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.gdir / "tool.py").read_text(encoding="utf-8"), "print(2)\n")
        lines = [x for x in self.gindex.read_text(encoding="utf-8").splitlines() if x.startswith("- ")]
        self.assertEqual(len(lines), 1)
        self.assertIn(str(self.gdir / "tool.py"), lines[0])
        self.assertIn("new words", lines[0])
        self.assertIn("Keys: widgets", lines[0])
        after = snapshot(self.root)
        self.assertEqual(before, {p: after[p] for p in before})  # project files untouched
        self.assertEqual(set(after) - set(before), {self.gdir / "tool.py", self.gindex})
        again = self.cli("promote", "--apply")
        self.assertIn("no candidates", again.stdout)
        self.assertEqual(after, snapshot(self.root))

    def test_never_overwrites_a_different_global_file(self):
        self.project(self.alpha, entry("tool.py"), files={"tool.py": "print(1)\n"})
        self.project(self.beta, entry("tool.py"), files={"tool.py": "print(2)\n"})
        self.gdir.mkdir(parents=True)
        (self.gdir / "tool.py").write_text("mine\n", encoding="utf-8")
        r = self.cli("promote", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("skip:", r.stdout)
        self.assertEqual((self.gdir / "tool.py").read_text(encoding="utf-8"), "mine\n")
        self.assertFalse(self.gindex.exists())


if __name__ == "__main__":
    unittest.main()


class EntryInSyncTest(unittest.TestCase):
    def test_entry_pattern_matches_the_hook(self):
        pat = re.compile(r'^ENTRY = re\.compile\((r".*?")\)', re.M)
        lib = pat.search(LIB.read_text(encoding="utf-8")).group(1)
        hook = pat.search((LIB.parents[1] / "hooks" / "scripts_hint.py").read_text(encoding="utf-8")).group(1)
        self.assertEqual(lib, hook, "keep ENTRY in scripts_lib.py and hooks/scripts_hint.py the same")
