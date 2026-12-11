"""recall on synthetic transcripts: pre-compact label, --max count, default lookup, isMeta skip, bad regex, no transcript."""
import io, json, os, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import recall as rc  # noqa: E402

TS = "2026-12-11T10:00:00.000Z"
BOUNDARY = {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-12-11T10:05:00.000Z"}


def prompt(text, **extra):
    return {"type": "user", "timestamp": TS, "message": {"role": "user", "content": text}, **extra}


def asst(*blocks):
    return {"type": "assistant", "timestamp": TS, "message": {"content": list(blocks)}}


def result(text):
    return {"type": "user", "timestamp": TS, "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": text}]}}


def write_lines(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (i if isinstance(i, str) else json.dumps(i, ensure_ascii=False) for i in items)
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


class RecallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.t = self.root / "s.jsonl"
        self.old_env = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.root / "cfg")  # never the real ~/.claude

    def tearDown(self):
        if self.old_env is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self.old_env
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            rc.main(list(argv))
        return buf.getvalue()

    def line_starting(self, out, prefix):
        return next(l for l in out.splitlines() if l.startswith(prefix))

    def test_pre_compact_label_only_before_last_boundary(self):
        write_lines(self.t, [
            prompt("start the build\nthen deploy"),                                              # L1
            "{not json",                                                                         # L2 malformed, skipped
            asst({"type": "tool_use", "name": "Bash", "input": {"command": "curl localhost:4417"}}),  # L3
            result("HTTP 200 from port 4417"),                                                   # L4
            BOUNDARY,                                                                            # L5
            prompt("what port was it?"),                                                         # L6
            asst({"type": "text", "text": "It was 4417."}),                                      # L7
        ])
        out = self.run_cmd("HTTP 200", "--transcript", str(self.t))
        self.assertIn("[pre-compact]", self.line_starting(out, "L4 result"))
        out = self.run_cmd("It was", "--transcript", str(self.t))
        self.assertNotIn("[pre-compact]", self.line_starting(out, "L7 text"))
        out = self.run_cmd("4417", "--transcript", str(self.t))
        self.assertIn("[pre-compact]", self.line_starting(out, "L3 tool"))
        self.assertIn("curl localhost:4417", out)
        self.assertEqual(out.splitlines()[-1], "3 hits, showing 3")
        out = self.run_cmd("then deploy", "--transcript", str(self.t))
        self.assertIn("start the build then deploy", out)  # newline shown as space

    def test_max_limits_lines_but_summary_counts_all(self):
        write_lines(self.t, [prompt(f"needle {i}") for i in range(5)])
        out = self.run_cmd("needle", "--transcript", str(self.t), "--max", "2")
        lines = out.splitlines()
        self.assertEqual([l.split()[0] for l in lines[:-1]], ["L5", "L4"])  # newest first
        self.assertEqual(lines[-1], "5 hits, showing 2")

    def test_default_lookup_uses_slug_newest_and_session(self):
        self.assertEqual(rc.slug(r"C:\Users\a\proj"), "C--Users-a-proj")
        cwd = os.path.abspath(str(self.root / "proj"))
        folder = self.root / "cfg" / "projects" / rc.slug(cwd)
        write_lines(folder / "old.jsonl", [prompt("OLDTEXT needle")])
        write_lines(folder / "new.jsonl", [prompt("NEWTEXT needle")])
        os.utime(folder / "old.jsonl", (1_000_000, 1_000_000))
        out = self.run_cmd("needle", "--cwd", cwd)
        self.assertIn("NEWTEXT", out)
        self.assertNotIn("OLDTEXT", out)
        out = self.run_cmd("needle", "--cwd", cwd, "--session", "old")
        self.assertIn("OLDTEXT", out)

    def test_meta_lines_are_not_searched(self):
        write_lines(self.t, [prompt("zebra hidden", isMeta=True), prompt("zebra shown")])
        lines = self.run_cmd("zebra", "--transcript", str(self.t)).splitlines()
        self.assertTrue(lines[0].startswith("L2 prompt"))
        self.assertEqual(lines[-1], "1 hits, showing 1")

    def test_bad_regex_is_searched_as_plain_text(self):
        write_lines(self.t, [prompt("call f(a now")])
        out = self.run_cmd("f(a", "--transcript", str(self.t))
        self.assertIn("1 hits, showing 1", out)

    def test_snippet_is_width_chars_around_match(self):
        write_lines(self.t, [prompt("x" * 300 + "needle" + "y" * 300)])
        line = self.run_cmd("needle", "--transcript", str(self.t), "--width", "40").splitlines()[0]
        snip = line.split("…", 1)[1][:-1]
        self.assertEqual(len(snip), 40)
        self.assertIn("needle", snip)

    def test_no_transcript_exits_2(self):
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                rc.main(["x", "--cwd", str(self.root / "nowhere")])
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
