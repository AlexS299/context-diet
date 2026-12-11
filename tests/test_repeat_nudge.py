"""context-diet repeat nudge hook, run as a subprocess against a temp transcript: run counts, resets, filters, bad input, 40 MB speed."""
import json, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "repeat_nudge.py"
BROWSER = "mcp__Claude_Browser__browser_navigate"
READ = "Read"
CWD = r"C:\Users\dev\demo-app"
TS = "2026-12-11T10:00:00.000Z"


def call(name, tid):
    return {"type": "assistant", "timestamp": TS,
            "message": {"content": [{"type": "tool_use", "id": tid, "name": name, "input": {}}]}}


def result(tid, size=10):
    return {"type": "user", "timestamp": TS,
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": "y" * size}]}}


def calls(names, prefix="c"):
    """Transcript lines: each tool call with its result, ids prefix0, prefix1, ..."""
    lines = []
    for i, name in enumerate(names):
        lines += [json.dumps(call(name, f"{prefix}{i}")), json.dumps(result(f"{prefix}{i}"))]
    return lines


class RepeatNudgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.transcript = Path(self.tmp.name) / "session.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, names):
        self.transcript.write_text("\n".join(calls(names)) + "\n", encoding="utf-8")

    def run_hook(self, raw):
        return subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw,
                              capture_output=True, timeout=60)

    def fire(self, name, tid="c99", transcript=None):
        """Run the hook as PostToolUse for a call to `name`; tid=None leaves tool_use_id out."""
        payload = {"session_id": "abcdef1234567890", "hook_event_name": "PostToolUse", "tool_name": name,
                   "cwd": CWD, "transcript_path": str(transcript or self.transcript)}
        if tid is not None:
            payload["tool_use_id"] = tid
        return self.run_hook(json.dumps(payload).encode("utf-8"))

    def context(self, r):
        self.assertEqual(r.returncode, 0)
        hso = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "PostToolUse")
        self.assertLessEqual(len(hso["additionalContext"]), 300)
        return hso["additionalContext"]

    def test_third_call_silent_fourth_emits(self):
        self.write([BROWSER] * 2)  # 3rd call, its tool_use not written yet
        r = self.fire(BROWSER)
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.write([BROWSER] * 3)  # 3rd call, already written
        r = self.fire(BROWSER, "c2")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.write([BROWSER] * 3)  # 4th call, its tool_use not written yet
        self.assertIn("4 Claude_Browser calls in a row", self.context(self.fire(BROWSER)))
        self.write([BROWSER] * 4)  # 4th call, already written
        self.assertIn("4 Claude_Browser calls in a row", self.context(self.fire(BROWSER, "c3")))

    def test_fifth_call_silent(self):
        self.write([BROWSER] * 4)
        r = self.fire(BROWSER)
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_later_runs_emit_at_14_and_24_only(self):
        for run, emits in ((13, False), (14, True), (15, False), (24, True), (25, False)):
            self.write([BROWSER] * (run - 1))
            r = self.fire(BROWSER)
            if emits:
                self.assertIn(f"{run} Claude_Browser calls in a row", self.context(r))
            else:
                self.assertEqual((r.returncode, r.stdout), (0, b""), run)

    def test_read_resets_the_run(self):
        self.write([BROWSER] * 3 + [READ] + [BROWSER] * 3)
        self.assertIn("4 Claude_Browser calls in a row", self.context(self.fire(BROWSER)))

    def test_non_batchable_tool_is_silent(self):
        self.write([READ] * 5)
        r = self.fire(READ)
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_batch_tool_is_silent(self):
        self.write([BROWSER] * 3)
        r = self.fire("mcp__Claude_Browser__browser_batch")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_missing_tool_use_id_counts_a_different_name_of_the_family(self):
        self.write([BROWSER] * 3)
        self.assertIn("4 Claude_Browser calls in a row",
                      self.context(self.fire("mcp__Claude_Browser__browser_click", tid=None)))
        r = self.fire(BROWSER, tid=None)  # last written call is this same name: already counted
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_missing_transcript_is_silent(self):
        r = self.fire(BROWSER, transcript=Path(self.tmp.name) / "nope.jsonl")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_garbage_input_exits_clean(self):
        for raw in (b"not json at all", b"", b"[1, 2, 3]", b"null", b"\xff\xfe\x00 junk",
                    b'{"hook_event_name": "PostToolUse", "tool_name": 5}',
                    b'{"hook_event_name": "PostToolUse", "tool_name": "Claude_Browser", "transcript_path": 5}'):
            r = self.run_hook(raw)
            self.assertEqual((r.returncode, r.stdout), (0, b""), raw)

    def test_40mb_transcript_is_fast_and_reads_the_end(self):
        filler = json.dumps(result("x", size=1000)) + "\n"
        with open(self.transcript, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(calls([BROWSER] * 10, "early")) + "\n")  # outside the 256 KB window
            fh.write(filler * ((40 * 1024 * 1024) // len(filler)))
            fh.write("\n".join(calls([BROWSER] * 3, "late")) + "\n")
        self.assertGreater(self.transcript.stat().st_size, 39 * 1024 * 1024)
        t0 = time.perf_counter()
        r = self.fire(BROWSER, "late-new")
        elapsed = time.perf_counter() - t0
        sys.stderr.write(f"\n[40 MB transcript: hook took {elapsed:.2f} s]\n")
        self.assertIn("4 Claude_Browser calls in a row", self.context(r))
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
