import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

RELEASE = Path(__file__).resolve().parents[1] / "scripts" / "release.py"
PLUGIN_JSON = '{\n  "name": "tiny-plugin",\n  "version": "0.1.0"\n}\n'
PASS_TEST = "import unittest\n\n\nclass TinyTest(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n"
FAIL_TEST = PASS_TEST.replace("assertTrue(True)", "assertTrue(False)")


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.cfg = Path(tmp.name) / "cfg"
        (self.repo / ".claude-plugin").mkdir(parents=True)
        (self.repo / ".claude-plugin" / "plugin.json").write_text(PLUGIN_JSON, encoding="utf-8")
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_tiny.py").write_text(PASS_TEST, encoding="utf-8")
        (self.repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.name", "Release Test")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "commit.gpgsign", "false")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True,
                              text=True, encoding="utf-8").stdout.strip()

    def release(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        return subprocess.run([sys.executable, "-X", "utf8", str(RELEASE), *args, "--repo", str(self.repo)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)

    def out(self, r):
        return r.stdout + r.stderr

    def version(self):
        return json.loads((self.repo / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]

    def head(self):
        return self.git("rev-parse", "HEAD")

    def test_patch_bump_commits_without_push(self):
        before = self.head()
        r = self.release("feat: first", "--no-push")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertEqual(self.version(), "0.1.1")
        self.assertEqual((self.repo / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"),
                         PLUGIN_JSON.replace("0.1.0", "0.1.1"))
        self.assertEqual(self.git("log", "-1", "--format=%s"), "feat: first")
        self.assertNotEqual(self.head(), before)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_minor_bump_with_trailer(self):
        r = self.release("feat: second", "--bump", "minor", "--trailer", "Co-Authored-By: Test <t@example.com>",
                         "--no-push")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertEqual(self.version(), "0.2.0")
        self.assertEqual(self.git("log", "-1", "--format=%B"), "feat: second\n\nCo-Authored-By: Test <t@example.com>")

    def test_bump_none_keeps_version(self):
        (self.repo / "notes.txt").write_text("hello\n", encoding="utf-8")
        r = self.release("docs: notes", "--bump", "none", "--no-push")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertEqual(self.version(), "0.1.0")
        self.assertEqual(self.git("log", "-1", "--format=%s"), "docs: notes")

    def test_bump_none_with_nothing_to_commit_stops(self):
        before = self.head()
        r = self.release("nothing", "--bump", "none", "--no-push")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.head(), before)

    def test_failing_test_stops_before_commit(self):
        before = self.head()
        (self.repo / "tests" / "test_broken.py").write_text(FAIL_TEST, encoding="utf-8")
        r = self.release("feat: broken")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("tests failed", self.out(r))
        self.assertEqual(self.head(), before)
        self.assertEqual(self.version(), "0.1.0")

    def test_private_term_stops_and_line_text_is_not_printed(self):
        before = self.head()
        (self.cfg / "context-diet").mkdir(parents=True)
        (self.cfg / "context-diet" / "private-terms.txt").write_text("# private names\nzebra-canary\n", encoding="utf-8")
        (self.repo / "notes.md").write_text("remember: zebra-canary is private\n", encoding="utf-8")
        r = self.release("docs: notes", "--no-push")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("notes.md:1: zebra-canary", self.out(r))
        self.assertNotIn("remember:", self.out(r))
        self.assertEqual(self.head(), before)

    def test_private_term_in_commit_message_stops(self):
        before = self.head()
        (self.cfg / "context-diet").mkdir(parents=True)
        (self.cfg / "context-diet" / "private-terms.txt").write_text("zebra-canary\n", encoding="utf-8")
        (self.repo / "notes.md").write_text("fine\n", encoding="utf-8")
        r = self.release("docs: zebra-canary notes", "--no-push")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("commit message:1: zebra-canary", self.out(r))
        self.assertEqual(self.head(), before)

    def test_home_name_stops_only_inside_a_path(self):
        home = Path.home().name
        (self.repo / "prose.md").write_text(f"{home} is a word here\n", encoding="utf-8")
        r = self.release("docs: prose", "--no-push", "--dry-run")
        self.assertEqual(r.returncode, 0, self.out(r))
        (self.repo / "paths.md").write_text(f"see C:\\Users\\{home}\\x and C--Users-{home}\n", encoding="utf-8")
        r = self.release("docs: paths", "--no-push", "--dry-run")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("paths.md:1:", self.out(r))

    def test_fake_anthropic_key_stops_and_key_is_not_printed(self):
        before = self.head()
        key = "sk-ant-api03-" + "C" * 27  # 40 chars
        (self.repo / "config.txt").write_text(f"ANTHROPIC_API_KEY={key}\n", encoding="utf-8")
        r = self.release("chore: config", "--no-push")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("config.txt:1: sk-ant key", self.out(r))
        self.assertNotIn(key, self.out(r))
        self.assertEqual(self.head(), before)

    def test_key_built_by_string_concatenation_is_not_flagged(self):
        before = self.head()
        (self.repo / "example.py").write_text('KEY = "sk-ant-api03-" + "A" * 40\n', encoding="utf-8")
        r = self.release("feat: example", "--no-push")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertNotEqual(self.head(), before)

    def test_dry_run_changes_nothing(self):
        (self.repo / "notes.txt").write_text("hello\n", encoding="utf-8")
        before, status = self.head(), self.git("status", "--porcelain")
        r = self.release("feat: dry", "--dry-run")
        self.assertEqual(r.returncode, 0, self.out(r))
        self.assertIn("dry run", self.out(r))
        self.assertEqual(self.head(), before)
        self.assertEqual(self.git("status", "--porcelain"), status)
        self.assertEqual(self.version(), "0.1.0")

    def test_non_ascii_output_on_a_cp1252_pipe(self):
        # claude prints ✔; a piped Windows console is cp1252 and used to crash the plugin step
        (self.repo / "notes.txt").write_text("hello\n", encoding="utf-8")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg), PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        r = subprocess.run([sys.executable, str(RELEASE), "fix \u2714 done", "--dry-run", "--repo", str(self.repo)],
                           capture_output=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertIn("would commit: fix \u2714 done", r.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
