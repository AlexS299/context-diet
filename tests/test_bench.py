"""bench/run.py with a fake claude (never the real one): a passing run is recorded with the right ite,
garbage output is recorded as a failed run, compare shows both labels and the change, and the fixture bug is real.
Also: arms (paired, randomized, argv and env per arm), CPS with its bootstrap, setup, find-in-log and make_log,
the per-task fixture key, and each shop task: its check fails on the planted base and passes after the reference."""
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
        fh.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "probe": os.environ.get("FAKE_PROBE")}) + "\n")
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
if "app.log" in prompt:
    result = [x.split()[1] for x in Path("app.log").read_text(encoding="utf-8").splitlines() if "ERROR E42" in x][0]
print(json.dumps({"type": "result", "is_error": False, "num_turns": 3, "result": result,
                  "total_cost_usd": float(os.environ.get("FAKE_COST", "0.02")), "duration_ms": 1234,
                  "usage": {"input_tokens": 100, "cache_creation_input_tokens": 200,
                            "cache_read_input_tokens": 5000, "output_tokens": 50}}))
'''
BUGGY_LINE = "    return s[len(s) // 2]\n"


def cmd_line(*parts):
    """BENCH_CLAUDE_CMD string; on Windows each part is double-quoted so spaces survive the parser."""
    return " ".join(f'"{p}"' for p in parts) if os.name == "nt" else shlex.join(parts)


def row(task, run, cost, ok=True):
    """A synthetic result record: ite 1100 (input 100, cache_write 200, cache_read 5000, output 50)."""
    return dict(task=task, run=run, ok=ok, cost_usd=cost, turns=3, duration_ms=1,
                input=100, cache_write=200, cache_read=5000, output=50, ite=1100.0)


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

    def calls(self):
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def write_results(self, label, rows):
        self.results.mkdir(parents=True, exist_ok=True)
        (self.results / f"{label}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def write_arms(self, arms):
        path = self.tmp / "arms.json"
        path.write_text(json.dumps(arms), encoding="utf-8")
        return str(path)

    def test_tasks_file_has_original_four_and_six_shop_tasks(self):
        tasks = json.loads((bench.BENCH / "tasks.json").read_text(encoding="utf-8"))
        self.assertEqual([t["id"] for t in tasks], ["fix-bug", "add-feature", "explain", "find-in-log",
                                                    "shop-bug", "shop-feature", "shop-rename", "shop-question",
                                                    "shop-validate", "shop-speed"])
        for t in tasks:
            self.assertTrue(t["prompt"] and t["check"])
        self.assertEqual({t.get("fixture", "fixture") for t in tasks[:4]}, {"fixture"})
        self.assertEqual({t.get("fixture") for t in tasks[4:]}, {"shop"})

    def test_task_fixture_key_copies_that_folder(self):
        check = "python -c \"import os, sys; sys.exit(0 if os.path.isdir('shop') and not os.path.exists('calc.py') else 1)\""
        tasks = self.tmp / "fixture-tasks.json"
        tasks.write_text(json.dumps([{"id": "shop-copy", "fixture": "shop", "prompt": "hello", "check": check},
                                     {"id": "no-folder", "fixture": "nope", "prompt": "hello", "check": "python -c pass"}]),
                         encoding="utf-8")
        with mock.patch.object(bench, "TASKS_FILE", tasks):
            out = self.run_bench("run", "--label", "t-fixture", "--n", "1")
        ok, missing = self.records("t-fixture")
        self.assertTrue(ok["ok"])  # the work dir had shop/ and no calc.py
        self.assertFalse(missing["ok"])
        self.assertIn("no fixture folder 'nope'", out)
        self.assertEqual(len(self.calls()), 1)  # the missing fixture never reached claude

    def shell(self, cmd, cwd):
        """A task's setup or check, run as run.py runs it: shell, in the work dir, {bench} substituted."""
        return subprocess.run(bench.subst(cmd), shell=True, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def test_shop_fixture_tests_pass_on_base(self):
        work = self.tmp / "shop-base"
        shutil.copytree(bench.BENCH / "shop", work)
        p = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=work,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_shop_tasks_fail_planted_then_pass_with_reference(self):
        tasks = {t["id"]: t for t in json.loads((bench.BENCH / "tasks.json").read_text(encoding="utf-8"))
                 if t["id"].startswith("shop-")}
        refs = {"shop-bug": "bug", "shop-feature": "feature", "shop-rename": "rename",
                "shop-question": "question", "shop-validate": "validate", "shop-speed": "speed"}
        self.assertEqual(set(tasks), set(refs))
        for tid, ref in refs.items():
            with self.subTest(task=tid):
                work = self.tmp / tid
                shutil.copytree(bench.BENCH / "shop", work)
                t = tasks[tid]
                if t.get("setup"):
                    s = self.shell(t["setup"], work)
                    self.assertEqual(s.returncode, 0, s.stderr)
                before = self.shell(t["check"], work)
                self.assertNotEqual(before.returncode, 0, f"{tid}: check passes before the fix")
                fix = self.shell(f'python "{{bench}}/shop_solutions/{ref}.py"', work)
                self.assertEqual(fix.returncode, 0, fix.stderr)
                after = self.shell(t["check"], work)
                self.assertEqual(after.returncode, 0, f"{tid}: check fails after the reference: {after.stdout}")
                if tid == "shop-question":  # a pasted file is not an answer
                    (work / "answer.txt").write_text((work / "shop" / "pricing.py").read_text(encoding="utf-8"),
                                                     encoding="utf-8")
                    self.assertNotEqual(self.shell(t["check"], work).returncode, 0)
                tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                                       cwd=work, capture_output=True, text=True)
                self.assertEqual(tests.returncode, 0, tests.stderr)
                print(f"{tid:14} before: FAIL ({before.stdout.strip() or before.stderr.strip()[-80:]})"
                      f"  after reference: PASS ({after.stdout.strip()})", flush=True)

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

    def test_arms_paired_argv_and_env_null(self):
        arms = self.write_arms({"base": {"args": [], "env": {}},
                                "lean": {"args": ["--settings", "lean.json"], "env": {"FAKE_PROBE": None}}})
        with mock.patch.dict(os.environ, {"FAKE_PROBE": "parent"}):
            out = self.run_bench("run", "--arms", arms, "--tasks", "fix-bug,explain", "--n", "2", "--seed", "1")
            self.assertEqual(os.environ["FAKE_PROBE"], "parent")  # os.environ itself is not changed
        self.assertIn("lean", out)
        base, lean = self.records("base"), self.records("lean")
        for recs, name in ((base, "base"), (lean, "lean")):
            self.assertEqual(len(recs), 4)
            self.assertEqual({r["arm"] for r in recs}, {name})
            self.assertTrue(all(r["order"] in (0, 1) for r in recs))
        slot = {(r["task"], r["run"]): r["order"] for r in base}
        for r in lean:  # each slot runs both arms: one first, one second
            self.assertEqual(r["order"] + slot[(r["task"], r["run"])], 1)
        calls = self.calls()
        self.assertEqual(len(calls), 8)
        lean_calls = [c for c in calls if "--settings" in c["argv"]]
        base_calls = [c for c in calls if "--settings" not in c["argv"]]
        self.assertEqual(len(lean_calls), 4)
        self.assertEqual(len(base_calls), 4)
        self.assertEqual([c["argv"][-2:] for c in lean_calls], [["--settings", "lean.json"]] * 4)  # appended
        self.assertTrue(all(c["probe"] is None for c in lean_calls))  # env null removed the parent's variable
        self.assertTrue(all(c["probe"] == "parent" for c in base_calls))

    def test_arm_env_string_sets_variable(self):
        arms = self.write_arms({"base": {"args": [], "env": {}}, "set": {"args": [], "env": {"FAKE_PROBE": "from-arm"}}})
        with mock.patch.dict(os.environ):
            os.environ.pop("FAKE_PROBE", None)
            self.run_bench("run", "--arms", arms, "--tasks", "explain", "--n", "1")
        self.assertCountEqual([c["probe"] for c in self.calls()], [None, "from-arm"])

    def arm_orders(self, seed, n, folder):
        arms = self.write_arms({"base": {"args": [], "env": {}}, "lean": {"args": [], "env": {}}})
        with mock.patch.object(bench, "RESULTS", folder):
            self.run_bench("run", "--arms", arms, "--tasks", "explain", "--n", str(n), "--seed", str(seed))
            return {(name, r["run"]): r["order"] for name in ("base", "lean")
                    for r in self.records_in(folder, name)}

    def records_in(self, folder, name):
        return [json.loads(x) for x in (folder / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_same_seed_same_orders_and_both_orders_occur(self):
        first = self.arm_orders(5, 2, self.tmp / "s1")
        self.assertEqual(first, self.arm_orders(5, 2, self.tmp / "s2"))
        many = self.arm_orders(5, 12, self.tmp / "s3")
        self.assertEqual({o for (name, _), o in many.items() if name == "base"}, {0, 1})

    def test_compare_cps_b_half_cost_is_cheaper(self):
        A = [row(f"t{t}", r, 0.10) for t in range(6) for r in range(1, 6)]
        B = [row(f"t{t}", r, 0.05) for t in range(6) for r in range(1, 6)]
        self.write_results("A", A)
        self.write_results("B", B)
        out = self.run_bench("compare", "A", "B", "--boot", "2000")
        self.assertIn("B is cheaper per successful task", out)
        self.assertIn("$0.1000", out)
        self.assertIn("$0.0500", out)
        self.assertIn("5000 (45%)", out)  # cache reads: 500 of ite 1100
        c = bench.cps_change(A, B, 2000, 0)
        self.assertEqual(c["shared"], 6)
        self.assertAlmostEqual(c["point"], -0.5)
        self.assertLess(c["interval"][1], 0)

    def test_compare_cps_equal_cost_no_difference(self):
        rows = [row(f"t{t}", r, 0.05 + 0.01 * ((t + r) % 3)) for t in range(6) for r in range(1, 6)]
        self.write_results("A", rows)
        self.write_results("B", rows)
        out = self.run_bench("compare", "A", "B", "--boot", "2000")
        self.assertIn("no proven difference (the interval crosses 0)", out)
        lo, hi = bench.cps_change(rows, rows, 2000, 0)["interval"]
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)

    def test_compare_few_shared_tasks_warns(self):
        A = [row(f"t{t}", r, 0.10) for t in range(6) for r in range(1, 6)]
        B = [row(f"t{t}", r, 0.10) for t in range(2) for r in range(1, 6)]
        self.write_results("A", A)
        self.write_results("B", B)
        out = self.run_bench("compare", "A", "B", "--boot", "500")
        self.assertIn("only 2 shared tasks: the interval is rough; add tasks before deciding", out)

    def test_find_in_log_setup_and_check(self):
        out = self.run_bench("run", "--label", "t-find", "--tasks", "find-in-log", "--n", "1")
        self.assertIn("PASS", out)  # setup wrote app.log, {bench} resolved, the check read answer.txt

    def test_failed_setup_skips_claude(self):
        bad = self.tmp / "bad-tasks.json"
        bad.write_text(json.dumps([{"id": "bad-setup", "prompt": "x", "check": "python -c pass",
                                    "setup": f'"{sys.executable}" -c "import sys; sys.exit(3)"'}]), encoding="utf-8")
        with mock.patch.object(bench, "TASKS_FILE", bad):
            out = self.run_bench("run", "--label", "t-setup", "--n", "1")
        self.assertIn("setup failed", out)
        (rec,) = self.records("t-setup")
        self.assertFalse(rec["ok"])
        self.assertIsNone(rec["ite"])
        self.assertFalse(self.log.exists())  # the fake (claude) never ran

    def test_make_log_and_check(self):
        log, ans = self.tmp / "app.log", self.tmp / "answer.txt"
        make = [sys.executable, str(bench.BENCH / "make_log.py")]
        subprocess.run([*make, str(log)], check=True)
        lines = log.read_text(encoding="utf-8").splitlines()
        self.assertGreaterEqual(len(lines), 2000)
        e42 = [x for x in lines if "ERROR E42" in x]
        self.assertEqual(len(e42), 1)
        self.assertGreaterEqual(sum("ERROR E41" in x for x in lines), 5)
        ans.write_text(e42[0].split()[1] + "\n", encoding="utf-8")
        self.assertEqual(subprocess.run([*make, "--check", str(ans)]).returncode, 0)
        ans.write_text("req-000000\n", encoding="utf-8")
        self.assertEqual(subprocess.run([*make, "--check", str(ans)]).returncode, 1)


if __name__ == "__main__":
    unittest.main()
