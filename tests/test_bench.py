"""bench/run.py with a fake claude (never the real one): a passing run is recorded with the right ite,
garbage output is recorded as a failed run, compare shows both labels and the change, and the fixture bug is real."""
import json, os, shlex, shutil, subprocess, sys, tempfile, unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
import run as bench  # noqa: E402

FAKE = r'''
import json, os, sys
from pathlib import Path

argv = sys.argv[1:]
if os.environ.get("FAKE_LOG"):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv, "cwd": os.getcwd()}) + "\n")
if os.environ.get("FAKE_MODE") == "garbage":
    print("this is not json")
    sys.exit(0)
prompt = argv[argv.index("-p") + 1]
result = "done"
if "Fix the bug" in prompt:
    p = Path("calc.py")
    p.write_text(p.read_text(encoding="utf-8").replace(
        "    return s[len(s) // 2]\n",
        "    n = len(s)\n    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2\n"), encoding="utf-8")
if "Which function" in prompt:
    result = "median"
print(json.dumps({"type": "result", "is_error": False, "num_turns": 3, "result": result,
                  "total_cost_usd": 0.02, "duration_ms": 1234,
                  "usage": {"input_tokens": 100, "cache_creation_input_tokens": 200,
                            "cache_read_input_tokens": 5000, "output_tokens": 50}}))
'''
BUGGY_LINE = "    return s[len(s) // 2]\n"


def cmd_line(*parts):
    """BENCH_CLAUDE_CMD string; on Windows each part is double-quoted so spaces survive the parser."""
    return " ".join(f'"{p}"' for p in parts) if os.name == "nt" else shlex.join(parts)


class BenchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        fake = self.tmp / "fake_claude.py"
        fake.write_text(FAKE, encoding="utf-8")
        self.log = self.tmp / "calls.jsonl"
        self.results = self.tmp / "results"
        env = {"BENCH_CLAUDE_CMD": cmd_line(sys.executable, str(fake)), "FAKE_LOG": str(self.log)}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(bench, "RESULTS", self.results)):
            p.start()
            self.addCleanup(p.stop)

    def run_bench(self, *argv):
        buf = StringIO()
        with redirect_stdout(buf):
            bench.main(list(argv))
        return buf.getvalue()

    def records(self, label):
        return [json.loads(x) for x in (self.results / f"{label}.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_tasks_file_has_three_tasks(self):
        tasks = json.loads((bench.BENCH / "tasks.json").read_text(encoding="utf-8"))
        self.assertEqual([t["id"] for t in tasks], ["fix-bug", "add-feature", "explain"])
        for t in tasks:
            self.assertTrue(t["prompt"] and t["check"])

    def test_pass_recorded_with_ite(self):
        out = self.run_bench("run", "--label", "t-pass", "--tasks", "fix-bug", "--n", "1", "--model", "m-test")
        self.assertIn("PASS", out)
        (rec,) = self.records("t-pass")
        # ite = 100 + 1.25*200 + 0.1*5000 + 5*50
        self.assertEqual(rec, {"task": "fix-bug", "run": 1, "ok": True, "cost_usd": 0.02, "turns": 3,
                               "duration_ms": 1234, "input": 100, "cache_write": 200, "cache_read": 5000,
                               "output": 50, "ite": 1100.0})
        call = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])
        for flag in ("-p", "--output-format", "json", "--allowedTools", "--model", "m-test"):
            self.assertIn(flag, call["argv"])
        self.assertIn("Read,Edit,Write,Glob,Grep,Bash(python:*)", call["argv"])
        self.assertNotEqual(Path(call["cwd"]).resolve(), bench.FIXTURE.resolve())  # ran in a temp copy
        self.assertIn(BUGGY_LINE, (bench.FIXTURE / "calc.py").read_text(encoding="utf-8"))  # fixture untouched

    def test_garbage_recorded_as_failed(self):
        with mock.patch.dict(os.environ, {"FAKE_MODE": "garbage"}):
            out = self.run_bench("run", "--label", "t-garbage", "--tasks", "explain", "--n", "1")
        self.assertIn("FAIL", out)
        self.assertIn("no JSON result", out)
        (rec,) = self.records("t-garbage")
        self.assertFalse(rec["ok"])
        self.assertIsNone(rec["ite"])
        self.assertIsNone(rec["cost_usd"])

    def test_compare_shows_labels_and_change(self):
        self.results.mkdir(parents=True)

        def write(label, ites, oks):
            lines = [dict(task="fix-bug", run=i + 1, ok=ok, cost_usd=ite / 1e5, turns=3, duration_ms=1,
                          input=0, cache_write=0, cache_read=0, output=0, ite=ite)
                     for i, (ite, ok) in enumerate(zip(ites, oks))]
            (self.results / f"{label}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

        write("before", [1000, 1200, 1400], [True, True, False])
        write("after", [800, 900, 1000], [True, True, True])
        out = self.run_bench("compare", "before", "after")
        self.assertIn("before", out)
        self.assertIn("after", out)
        self.assertIn("ALL", out)
        ite_row = [line for line in out.splitlines() if "median ite" in line][0]
        self.assertIn("-25.0%", ite_row)  # median 1200 -> 900
        pass_row = [line for line in out.splitlines() if "pass rate" in line][0]
        self.assertIn("+33.3 pts", pass_row)  # 2/3 -> 3/3

    def test_fixture_bug_is_real(self):
        copy = self.tmp / "fixture-copy"
        shutil.copytree(bench.FIXTURE, copy)
        p = subprocess.run([sys.executable, "-m", "unittest", "test_calc"], cwd=copy, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("test_median_even", p.stderr)


if __name__ == "__main__":
    unittest.main()
