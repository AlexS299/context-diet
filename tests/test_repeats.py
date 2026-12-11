import importlib.util
import itertools
import json
import os
import py_compile
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "repeats.py"
NOW = time.time()
IDS = itertools.count(1)


def iso(sec_ago):
    return datetime.fromtimestamp(NOW - sec_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def tool(name, inp=None):
    return {"type": "tool_use", "id": f"toolu_{next(IDS)}", "name": name, "input": inp or {}}


def msg(mid, blocks, usage=None, ago=3600, model="claude-opus-5-5"):
    u = usage or {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 10}
    d = {"type": "assistant", "timestamp": iso(ago), "message": {"id": mid, "model": model, "usage": u, "content": blocks}}
    return json.dumps(d, separators=(",", ":"))


class RepeatsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        self.proj = self.cfg / "projects" / "C--p"
        self.proj.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, name, lines):
        (self.proj / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_script(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), *args], env=env,
                              capture_output=True, encoding="utf-8")

    def run_cli(self):
        r = self.run_script("--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def bash_sessions(self, runs):
        """One session per command list, oldest first; same first two words, so one signature sequence."""
        for k, cmds in enumerate(runs):
            ago = 9000 - 3000 * k  # later sessions are newer
            self.session(f"s{k}.jsonl", [msg(f"s{k}-{i}", [tool("Bash", {"command": c})], ago=ago)
                                         for i, c in enumerate(cmds)])

    def test_runs_of_four_or_more_batchable_calls(self):
        browser = "mcp__Claude_Browser__computer"
        self.session("s1.jsonl", [msg(f"s1-{i}", [tool(browser, {"action": "click"})]) for i in range(5)]
                     + [msg("s1-r", [tool("Read", {"file_path": "a.py"})])])
        self.session("s2.jsonl", [msg(f"s2-{i}", [tool(browser)]) for i in range(3)]
                     + [msg("s2-r", [tool("Read", {"file_path": "a.py"})])])
        R = self.run_cli()
        r = R["runs"]
        self.assertEqual((r["count"], r["calls"]), (1, 5))
        self.assertAlmostEqual(R["spend"], 10 * 0.00024, places=9)  # 10 messages, 240 micro-dollars each
        self.assertAlmostEqual(r["share"], 0.5, places=9)

    def test_sequence_seen_in_three_sessions(self):
        steps = [("Bash", {"command": "npm test"}), ("Read", {"file_path": "a.py"}), ("Edit", {"file_path": "a.py"})]
        for s in ("s3", "s4", "s5"):
            self.session(f"{s}.jsonl", [msg(f"{s}-{i}", [tool(n, inp)]) for i, (n, inp) in enumerate(steps)])
        seqs = {q["seq"]: q for q in self.run_cli()["sequences"]}
        self.assertEqual(seqs.get("Bash:npm test -> Read:.py -> Edit:.py", {}).get("sessions"), 3)

    def test_message_costed_once_and_bad_lines_skipped(self):
        usage = {"input_tokens": 1000, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 3000,
                 "output_tokens": 500}
        npm = tool("Bash", {"command": "npm test"})
        self.session("s6.jsonl", [
            msg("m1", [npm], usage),
            msg("m1", [tool("Read", {"file_path": "a.py"})], usage),  # same message, second block
            '{"type":"assistant","message":{"id":"bad","usage":{"input_tokens":1000000},"content":[',  # cut off
        ])
        self.session("s6-resumed.jsonl", [msg("m1", [npm], usage)])  # resumed copy of the same message
        hand = (1000 * 4 + 2000 * 1.25 * 4 + 3000 * 0.2 + 500 * 20) / 1e6  # opus 5.5: $0.0246
        self.assertAlmostEqual(self.run_cli()["spend"], hand, places=9)

    def test_draft_writes_latest_bash_occurrence_and_never_overwrites(self):
        self.bash_sessions([["npm test", "git add -A", "git commit -m one"],
                            ["npm test -- --watch=false", "git add .", "git commit -m two"],
                            ["npm test --silent", "git add src", "git commit -m three"]])
        out = Path(self.tmp.name, "out")
        r = self.run_script("--draft", "1", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        path = out / "draft_1.py"
        py_compile.compile(str(path), doraise=True)
        spec = importlib.util.spec_from_file_location("draft_1", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.COMMANDS, [("Bash", "npm test --silent"), ("Bash", "git add src"),
                                        ("Bash", "git commit -m three")])
        before = path.read_text(encoding="utf-8")
        again = self.run_script("--draft", "1", "--out", str(out))
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("not overwriting", again.stderr)
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_draft_runner_stops_at_first_failure(self):
        self.bash_sessions([["echo one", "echo two", "exit 3"]] * 3)
        out = Path(self.tmp.name, "out")
        self.assertEqual(self.run_script("--draft", "1", "--out", str(out)).returncode, 0)
        r = subprocess.run([sys.executable, str(out / "draft_1.py")], capture_output=True, encoding="utf-8")
        self.assertEqual(r.returncode, 1)
        self.assertIn("[3/3] Bash exit 3", r.stdout)
        self.assertIn("stopped at step 3", r.stdout)
        self.assertLessEqual(len(r.stdout.splitlines()), 30)

    def test_draft_with_mcp_tool_writes_batching_advice(self):
        steps = [("Bash", {"command": "npm test"}), ("mcp__Claude_Browser__computer", {"action": "click"}),
                 ("Read", {"file_path": "a.py"})]
        for s in ("s3", "s4", "s5"):
            self.session(f"{s}.jsonl", [msg(f"{s}-{i}", [tool(n, inp)]) for i, (n, inp) in enumerate(steps)])
        out = Path(self.tmp.name, "out")
        r = self.run_script("--draft", "1", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((out / "draft_1.py").exists())
        self.assertIn("browser_batch", r.stdout)
        self.assertLessEqual(len(r.stdout.splitlines()), 15)

    def test_draft_out_of_range_exits_2(self):
        self.bash_sessions([["npm test", "git add -A", "git commit -m one"]] * 3)
        r = self.run_script("--draft", "2", "--out", str(Path(self.tmp.name, "out")))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)


class SignatureTest(unittest.TestCase):
    def test_bash_keeps_plain_words_only(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import repeats
        sig = lambda c: repeats.signature("Bash", {"command": c}, False)
        self.assertEqual(sig("export TOKEN=abc123"), "Bash:export …")
        self.assertEqual(sig("echo sk-ant-api03-" + "A" * 40), "Bash:echo …")
        self.assertEqual(sig("python scripts/omega.py init"), "Bash:python omega.py")
        self.assertEqual(sig("curl https://example.com/x?k=1"), "Bash:curl example.com")
        self.assertEqual(sig('cd "C:/a b/app" && npm test'), "Bash:npm test")


if __name__ == "__main__":
    unittest.main()
