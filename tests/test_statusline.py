"""statusline/lean_status.py run as a subprocess: exact output per cache state, fallbacks and the read window."""
import json, os, subprocess, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "statusline" / "lean_status.py"
TS = "2026-12-11T10:00:00.000Z"
T0 = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc).timestamp()
CLEAN = ("CONTEXT_DIET_CACHE_TTL", "CLAUDE_CODE_AUTO_COMPACT_WINDOW", "NO_COLOR", "CONTEXT_DIET_NOW")
WARM = "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 59m\n"  # rec() at TS, now = TS + 60 s, 1 h TTL


def rec(ts=TS, inp=3, cc=1200, cr=140000, one_h=True, sidechain=False):
    cache = {"ephemeral_5m_input_tokens": 0 if one_h else cc,
             "ephemeral_1h_input_tokens": cc if one_h else 0}
    return {"type": "assistant", "timestamp": ts, "isSidechain": sidechain,
            "message": {"usage": {"input_tokens": inp, "cache_creation_input_tokens": cc,
                                  "cache_read_input_tokens": cr, "output_tokens": 500,
                                  "cache_creation": cache}}}


def status_json(transcript=None, window=200000, model="Opus 5.5"):
    d = {"model": {"display_name": model}}
    if transcript is not None:
        d["transcript_path"] = str(transcript)
    if window is not None:
        d["context_window"] = {"context_window_size": window}
    return json.dumps(d)


def run(stdin, now=T0 + 60, colour=False, **env):
    e = {k: v for k, v in os.environ.items() if k not in CLEAN}
    if not colour:
        e["NO_COLOR"] = "1"
    e["CONTEXT_DIET_NOW"] = str(now)
    e.update(env)
    p = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT)], input=stdin.encode("utf-8"),
                       capture_output=True, env=e, timeout=20)
    return p.returncode, p.stdout.decode("utf-8")


class LeanStatusTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def transcript(self, *lines, name="t.jsonl"):
        p = self.dir / name
        body = "".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines)
        p.write_bytes(body.encode("utf-8"))
        return p

    def test_warm_1h_cache(self):
        code, out = run(status_json(self.transcript(rec())), now=T0 + 60)
        self.assertEqual((code, out), (0, WARM))

    def test_near_expiry_warning(self):
        _, out = run(status_json(self.transcript(rec())), now=T0 + 3400)  # 200 s left, 141k context
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 3m — finish or /compact\n")

    def test_cold_cache(self):
        _, out = run(status_json(self.transcript(rec())), now=T0 + 3610)
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache cold: next msg re-writes 141k\n")

    def test_five_minute_ttl(self):
        tr = self.transcript(rec(ts="2026-12-11T10:00:00Z", one_h=False))  # no-ms timestamp, 5 min TTL
        _, out = run(status_json(tr, window=None), now=T0 + 60)  # no context_window: default 200k
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 4m — finish or /compact\n")
        _, out = run(status_json(tr, window=None), now=T0 + 301)  # 5 min gone: cold
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache cold: next msg re-writes 141k\n")

    def test_one_hour_seen_in_recent_records(self):
        tr = self.transcript(rec(ts="2026-12-11T09:59:00.000Z"), rec(one_h=False))
        _, out = run(status_json(tr), now=T0 + 60)  # any of the last 20 with 1 h tokens -> 1 h TTL
        self.assertEqual(out, WARM)

    def test_one_hour_older_than_last_20_ignored(self):
        tr = self.transcript(rec(ts="2026-12-11T09:59:00.000Z"), *[rec(one_h=False)] * 20)
        _, out = run(status_json(tr), now=T0 + 60)
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 4m — finish or /compact\n")

    def test_ttl_env_override(self):
        _, out = run(status_json(self.transcript(rec())), now=T0 + 60, CONTEXT_DIET_CACHE_TTL="600")
        self.assertEqual(out, "Opus 5.5 · 141k/200k ▰▰▰▰▰▰▰▱▱▱ 71% · cache 9m\n")

    def test_auto_compact_window_env(self):
        _, out = run(status_json(self.transcript(rec()), window=200000), now=T0 + 60,
                     CLAUDE_CODE_AUTO_COMPACT_WINDOW="500000")
        self.assertEqual(out, "Opus 5.5 · 141k/500k ▰▰▱▱▱▱▱▱▱▱ 28% · cache 59m\n")

    def test_small_context_no_warning(self):
        tr = self.transcript(rec(cc=0, cr=50000, one_h=False))  # 50k: 4 min left is not worth a warning
        _, out = run(status_json(tr), now=T0 + 60)
        self.assertEqual(out, "Opus 5.5 · 50k/200k ▰▰▱▱▱▱▱▱▱▱ 25% · cache 4m\n")

    def test_missing_transcript(self):
        code, out = run(status_json(self.dir / "nope.jsonl"))
        self.assertEqual((code, out), (0, "Opus 5.5 · new session\n"))

    def test_no_usage_is_new_session(self):
        tr = self.transcript({"type": "user", "timestamp": TS, "message": {"content": "hi"}},
                             {"type": "assistant", "timestamp": TS, "message": {"content": "no usage"}})
        _, out = run(status_json(tr))
        self.assertEqual(out, "Opus 5.5 · new session\n")

    def test_garbage_stdin_exits_zero(self):
        code, out = run("{not json")
        self.assertEqual((code, out), (0, ""))
        code, out = run("\x00\xff garbage")
        self.assertEqual((code, out), (0, ""))

    def test_no_model_no_transcript(self):
        code, out = run("{}")
        self.assertEqual((code, out), (0, "new session\n"))

    def test_sidechain_and_bad_lines_ignored(self):
        tr = self.transcript(
            rec(),                                                                   # main chain, 141k
            '{"type": "assistant", "usage": broken',                                 # malformed
            rec(ts="2026-12-11T10:00:30.000Z", inp=100, cc=0, cr=150000, sidechain=True),
            {"type": "assistant", "timestamp": "2026-12-11T10:00:45.000Z", "message": {"content": "hi"}},
        )
        _, out = run(status_json(tr), now=T0 + 60)
        self.assertEqual(out, WARM)  # not 150k from the sidechain, not the later no-usage line

    def test_only_the_last_512_kb_is_read(self):
        filler = json.dumps({"type": "user", "timestamp": TS, "message": {"content": "x" * 1000}})
        old = self.transcript(rec(cr=5000), *[filler] * 600, name="old.jsonl")  # usage line ~600 KB back
        _, out = run(status_json(old), now=T0 + 60)
        self.assertEqual(out, "Opus 5.5 · new session\n")
        new = self.transcript(*[filler] * 600, rec(), name="new.jsonl")  # same bytes, usage at the end
        _, out = run(status_json(new), now=T0 + 60)
        self.assertEqual(out, WARM)

    def test_pct_colour_bands(self):
        for cr, code, pct in ((50000, "32", "25"), (99997, "33", "50"), (169997, "33", "85"), (190000, "31", "95")):
            tr = self.transcript(rec(cc=0, cr=cr, one_h=False))
            _, out = run(status_json(tr), now=T0 + 60, colour=True)  # green <50, yellow 50-85, red >85
            self.assertIn(f"\x1b[{code}m{pct}%\x1b[0m", out)

    def test_warning_and_cold_colours(self):
        tr = self.transcript(rec())
        _, out = run(status_json(tr), now=T0 + 3400, colour=True)
        self.assertIn("\x1b[33mcache 3m — finish or /compact\x1b[0m", out)
        _, out = run(status_json(tr), now=T0 + 3610, colour=True)
        self.assertIn("\x1b[31mcache cold: next msg re-writes 141k\x1b[0m", out)

    def test_no_color_has_no_ansi(self):
        _, out = run(status_json(self.transcript(rec(cc=0, cr=190000))), now=T0 + 60)  # red band, NO_COLOR=1
        self.assertNotIn("\x1b", out)
        self.assertEqual(out.count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
