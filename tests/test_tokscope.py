import io
import json
import os
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import tokscope as ts  # noqa: E402

NOW = time.time()


def iso(sec_ago):
    return datetime.fromtimestamp(NOW - sec_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def asst(mid, ago, model, inp, cw, cr, out, cw1=None, side=False):
    u = {"input_tokens": inp, "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr, "output_tokens": out}
    if cw1 is not None:
        u["cache_creation"] = {"ephemeral_5m_input_tokens": cw - cw1, "ephemeral_1h_input_tokens": cw1}
    d = {"type": "assistant", "timestamp": iso(ago), "message": {"id": mid, "model": model, "usage": u}}
    if side:
        d["isSidechain"] = True
    return json.dumps(d, separators=(",", ":"))


def user(text, ago, **kw):
    return json.dumps({"type": "user", "timestamp": iso(ago), "message": {"role": "user", "content": text}, **kw},
                      separators=(",", ":"))


class TokscopeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        proj = self.cfg / "projects" / "C--p"
        (proj / "s1" / "subagents").mkdir(parents=True)
        day = 2 * 86400
        (proj / "s1.jsonl").write_text("\n".join([
            user("hello", day + 10),
            user("<command-name>/clear</command-name>", day + 9),
            user("x", day + 8, isMeta=True),
            asst("a", day, "claude-opus-5-5", 10, 100_000, 0, 1000, cw1=100_000),
            asst("b", day - 60, "claude-opus-5-5", 10, 2000, 100_000, 500, cw1=2000),
            asst("b", day - 60, "claude-opus-5-5", 10, 2000, 100_000, 500, cw1=2000),  # same message, 2nd block
            "{not json",
        ]) + "\n", encoding="utf-8")
        (proj / "s1" / "subagents" / "agent-x.jsonl").write_text(
            asst("s", day - 30, "claude-haiku-5-5", 5, 50_000, 0, 100) + "\n", encoding="utf-8")
        # a resumed session: its first line is a copy of message "a"
        (proj / "s2.jsonl").write_text("\n".join([
            asst("a", day, "claude-opus-5-5", 10, 100_000, 0, 1000, cw1=100_000),
            asst("c", day - 600, "claude-opus-5-5", 10, 0, 101_000, 200),
        ]) + "\n", encoding="utf-8")
        os.utime(proj / "s2.jsonl", (time.time() + 60, time.time() + 60))  # the resumed copy is the newer file
        self.D = ts.load(self.cfg, NOW - 30 * 86400, NOW + 60)

    def tearDown(self):
        self.tmp.cleanup()

    def test_prices_hand_computed(self):
        # opus 5.5: $4 in, $20 out, $0.20 cache read, 1 h write = 2 x input
        a = (10 * 4 + 100_000 * 8 + 1000 * 20) / 1e6
        b = (10 * 4 + 2000 * 8 + 100_000 * 0.2 + 500 * 20) / 1e6
        c = (10 * 4 + 101_000 * 0.2 + 200 * 20) / 1e6
        s = (5 * 0.1 + 50_000 * 1.25 * 0.1 + 100 * 0.5) / 1e6  # haiku 5.5 under 100k, 5 min write
        r = ts.analyze(self.D)
        self.assertAlmostEqual(r["spend"], a + b + c + s, places=9)
        self.assertAlmostEqual(r["spend_sub"], s, places=9)
        at_opus = (5 * 4 + 50_000 * 1.25 * 4 + 100 * 20) / 1e6  # the same subagent tokens at opus 5.5 prices
        self.assertAlmostEqual(r["delegation"]["at_main_model"], at_opus, places=9)
        self.assertEqual(r["calls"], 4)  # duplicates dropped
        self.assertEqual(r["prompts"], 1)  # tags and isMeta are not prompts

    def test_haiku_long_prompt_tier(self):
        self.assertEqual(ts.price("claude-haiku-5-5", 120_000), ts.HAIKU55_LONG)
        self.assertEqual(ts.price("claude-opus-4-1-20250805", 1)[0], 15)
        self.assertEqual(ts.price("claude-opus-4-5-20251101", 1)[0], 5)
        self.assertIsNone(ts.price("<synthetic>", 1))

    def test_resumed_session_has_no_baseline(self):
        self.assertTrue(any(k.endswith("s2.jsonl") for k in self.D["nobase"]))
        self.assertFalse(any(k.endswith("s1.jsonl") for k in self.D["nobase"]))

    def test_simulation_without_changes_equals_actual(self):
        cal = dict(k=42_000, summary=8000, rehydrate=11_000)
        for cs in ts.sessions(self.D["calls"]).values():
            sim, n = ts.simulate(cs, cs[0].ctx, None, None, cal)
            self.assertAlmostEqual(sim, sum(ts.call_cost(c) for c in cs), places=9)
            self.assertEqual(n, 0)

    def test_diet_and_cap_reduce_a_long_session(self):
        cs = [ts.Call(i * 60, "claude-opus-5-5", "s", False, "p", 10, 3000 if i else 150_000, 0,
                      150_000 + 3000 * (i - 1) if i else 0, 400) for i in range(120)]
        cal = dict(k=42_000, summary=8000, rehydrate=11_000)
        actual = sum(ts.call_cost(c) for c in cs)
        diet, _ = ts.simulate(cs, 150_000, 50_000, None, cal)
        both, n = ts.simulate(cs, 150_000, 50_000, 200_000, cal)
        self.assertLess(diet, actual)
        self.assertLess(both, diet)
        self.assertGreater(n, 0)

    def test_cli_report_and_compare(self):
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.cfg)
        try:
            for argv in ([], ["--json"], ["--projects"], ["compare", datetime.fromtimestamp(NOW - 86400, timezone.utc).strftime("%Y-%m-%d"), "--days", "5"]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    ts.main(argv)
                self.assertTrue(buf.getvalue().strip(), argv)
                self.assertNotIn("C--p", buf.getvalue())  # project names stay hidden by default
        finally:
            del os.environ["CLAUDE_CONFIG_DIR"]

    def test_safe_window(self):
        for base, want in ((50_000, 200_000), (133_000, 300_000), (142_000, 300_000), (160_000, 350_000)):
            self.assertEqual(ts.safe_window(base), want)

    def test_fixed_baseline_and_no_data(self):
        self.assertEqual(ts.fixed_baseline(self.cfg), 100_010)  # s1's first call: 10 input + 100k cache write; s2 is resumed
        with tempfile.TemporaryDirectory() as empty:
            self.assertIsNone(ts.fixed_baseline(Path(empty)))

    def test_advice_warns_when_auto_window_is_below_baseline(self):
        (self.cfg / "settings.json").write_text(json.dumps({"autoCompactWindow": 200_000}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.cfg)}), redirect_stdout(io.StringIO()) as buf:
            ts.main([])
        self.assertIn("Auto-compact window 200k is too small for your heavier sessions (100k baseline): it will compact over and over. "
                      "Set it to 300k: python scripts/context_audit.py setup --force --no-statusline --window 300000", buf.getvalue())
        (self.cfg / "settings.json").write_text(json.dumps({"autoCompactWindow": 300_000}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.cfg)}), redirect_stdout(io.StringIO()) as buf:
            ts.main([])
        self.assertNotIn("too small", buf.getvalue())

    def card_since(self, lines, since):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d)
            (cfg / "projects" / "C--q").mkdir(parents=True)
            (cfg / "projects" / "C--q" / "q.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            out = cfg / "c.svg"
            os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)
            try:
                with redirect_stdout(io.StringIO()):
                    ts.main(["card", "--since", since, "--days", "1", "--out", str(out)])
            finally:
                del os.environ["CLAUDE_CONFIG_DIR"]
            return out.read_text(encoding="utf-8")

    def test_card_since_is_before_and_after(self):
        day = datetime.fromtimestamp(NOW - 3 * 86400, timezone.utc).strftime("%Y-%m-%d")
        cut = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
        before = asst("p1", NOW - (cut - 3600), "claude-opus-5-5", 10, 40_000, 0, 100)
        after = asst("p2", NOW - (cut + 3600), "claude-opus-5-5", 10, 0, 300_000, 100)
        svg = self.card_since([before, after], day)
        ET.fromstring(svg)
        self.assertIn("40k → 300k", svg)  # average context and baseline, before -> after
        self.assertIn("+650%", svg)
        self.assertIn("−69%", svg)  # cost per day: 0.202 -> 0.062 dollars
        self.assertNotIn("$", svg)
        with self.assertRaises(SystemExit) as e:  # no calls after the change
            self.card_since([before], day)
        self.assertIn("after", str(e.exception))

    def test_card_png_command(self):
        profile = Path(self.tmp.name) / "profile"
        cmd = ts.shot_cmd("chrome", "file:///x/card.html", Path("c.png"), profile)
        self.assertEqual(cmd[0], "chrome")
        self.assertIn("--window-size=1200,630", cmd)
        self.assertIn(f"--screenshot={Path('c.png')}", cmd)
        self.assertIn(f"--user-data-dir={profile}", cmd)
        self.assertEqual(cmd[-1], "file:///x/card.html")

    def test_card_png_without_a_browser_writes_svg(self):
        out = Path(self.tmp.name) / "c.png"
        buf = io.StringIO()
        with mock.patch.object(ts, "find_browser", return_value=None), redirect_stdout(buf):
            ts.write_card("<svg/>", str(out), "#000000")
        self.assertEqual(out.with_suffix(".svg").read_text(encoding="utf-8"), "<svg/>")
        self.assertIn("no Chrome or Edge", buf.getvalue())
        self.assertFalse(out.exists())


class SavingsTest(unittest.TestCase):
    """savings: spend per prompt, the 14 days before the diet vs the last 7 days (what the statusline shows)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = Path(self.tmp.name)
        self.day = datetime.fromtimestamp(NOW - 10 * 86400, timezone.utc).strftime("%Y-%m-%d")
        self.cut = datetime.strptime(self.day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()

    def transcripts(self, after_prompts=50, step=3600):
        """Before: 20 prompts at 0.04 $ each. After: N prompts, `step` s apart, at 0.02 $ each (half per prompt)."""
        lines = []
        for i in range(20):
            t = self.cut - 86400 - i * 3600
            lines += [user(f"before {i}", NOW - t), asst(f"b{i}", NOW - t - 60, "claude-opus-5-5", 0, 0, 200_000, 0)]
        for i in range(after_prompts):
            t = NOW - step * (i + 1)
            lines += [user(f"after {i}", NOW - t), asst(f"a{i}", NOW - t - 60, "claude-opus-5-5", 0, 0, 100_000, 0)]
        proj = self.cfg / "projects" / "C--d"
        proj.mkdir(parents=True)
        (proj / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def manifest(self, name, restored=False):
        d = self.cfg / ".context-diet-archive" / name
        d.mkdir(parents=True)
        (d / "manifest.json").write_text(json.dumps({"restored": restored}), encoding="utf-8")

    def diet_manifests(self):
        self.manifest("20201001-100000", restored=True)  # restored: not the diet
        self.manifest("20261101-090000-setup")  # a setup folder, earlier: not the diet
        self.manifest(self.day.replace("-", "") + "-120000")

    def test_cutover_is_the_earliest_open_diet_manifest(self):
        self.diet_manifests()
        self.assertEqual(ts.diet_cutover(self.cfg), datetime.strptime(self.day + " 12:00", "%Y-%m-%d %H:%M").timestamp())

    def test_ok_with_fifty_prompts_after(self):
        self.transcripts(after_prompts=50)
        self.diet_manifests()
        r = ts.savings(self.cfg)
        self.assertEqual((r["status"], r["pct"], r["prompts_after"], r["cutover"]), ("ok", -50.0, 50, self.day))

    def test_too_soon_after_the_diet_is_measuring(self):
        self.transcripts(after_prompts=60, step=600)  # 10 hours of prompts
        yesterday = datetime.fromtimestamp(NOW - 86400, timezone.utc).strftime("%Y-%m-%d")
        r = ts.savings(self.cfg, since=yesterday)
        self.assertEqual((r["status"], r["pct"], r["prompts_after"]), ("measuring", None, 60))

    def test_measuring_under_fifty_prompts(self):
        self.transcripts(after_prompts=5)
        self.diet_manifests()
        r = ts.savings(self.cfg)
        self.assertEqual((r["status"], r["pct"], r["prompts_after"]), ("measuring", None, 5))

    def test_since_replaces_the_manifest_cutover(self):
        self.transcripts(after_prompts=50)
        r = ts.savings(self.cfg, since=self.day)
        self.assertEqual((r["status"], r["cutover"]), ("ok", self.day))

    def test_no_diet(self):
        r = ts.savings(self.cfg)
        self.assertEqual((r["status"], r["cutover"]), ("no-diet", None))
        self.assertEqual(ts.savings_line(r), "no diet yet")

    def run_cli(self, argv):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.cfg)}), redirect_stdout(buf):
            ts.main(argv)
        return buf.getvalue()

    def test_write_file_shape_and_line(self):
        self.transcripts(after_prompts=50)
        self.diet_manifests()
        self.assertEqual(self.run_cli(["savings", "--write"]),
                         f"diet −50%/prompt since {self.day} (50 prompts after)\n")
        saved = json.loads((self.cfg / "context-diet" / "savings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(saved), {"status", "pct", "prompts_after", "cutover", "computed_at"})
        self.assertEqual({k: v for k, v in saved.items() if k != "computed_at"},
                         {"status": "ok", "pct": -50.0, "prompts_after": 50, "cutover": self.day})
        self.assertGreaterEqual(saved["computed_at"], int(NOW) - 60)
        self.assertEqual(list((self.cfg / "context-diet").glob("*.tmp")), [])  # temp file was replaced

    def test_write_no_diet(self):
        self.assertEqual(self.run_cli(["savings", "--write"]), "no diet yet\n")
        saved = json.loads((self.cfg / "context-diet" / "savings.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["status"], saved["pct"], saved["cutover"]), ("no-diet", None, None))


if __name__ == "__main__":
    unittest.main()
