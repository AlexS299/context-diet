"""context-diet handoff hook, run as a subprocess against a temp config dir: note, excerpt, bad input, 40 MB speed."""
import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "handoff.py"
CWD = r"C:\Users\dev\demo-app"
SLUG = "C--Users-dev-demo-app"
SID = "abcdef1234567890"
TS = "2026-12-11T10:00:00.000Z"


def user(text):
    return {"type": "user", "timestamp": TS, "message": {"content": text}}


def tool(name, **inp):
    return {"type": "assistant", "timestamp": TS,
            "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


def attachment(**att):
    return json.dumps({"type": "attachment", "timestamp": TS, "attachment": att})


def sample_lines():
    items = [
        user("first prompt, the one to keep"),
        user("<command-name>/clear</command-name>"),
        dict(user("internal note"), isMeta=True),
        {"type": "user", "timestamp": TS, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
        tool("Edit", file_path="C:/demo/a.py"),
        tool("Read", file_path="C:/demo/b.py"),
        tool("Write", file_path="C:/demo/c.md"),
        tool("Bash", command="pytest -q\n# second line is ignored"),
        tool("TodoWrite", todos=[{"content": "stale todo", "status": "pending"}]),
        tool("mcp__ccd_turn__update_plan", items=[
            {"content": "old step", "status": "completed"},
            {"content": "write the tests", "status": "in_progress"},
            {"content": "ship it", "status": "pending"}]),
        tool("Read", file_path="C:/demo/a.py"),
        tool("Edit", file_path="C:/demo/a.py"),
        {"type": "user", "timestamp": TS, "message": {"content": [{"type": "text", "text": "fix the bug in a.py"}]}},
        "{not json",
    ]
    return [x if isinstance(x, str) else json.dumps(x) for x in items]


def write_jsonl(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class HandoffHookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name)
        self.transcript = self.cfg / "session.jsonl"
        self.note = self.cfg / "context-diet" / "handoff" / f"{SLUG}.{SID}.md"

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, raw):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        return subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw,
                              capture_output=True, env=env, timeout=60)

    def event(self, name, **extra):
        payload = {"session_id": SID, "cwd": CWD, "transcript_path": str(self.transcript), "hook_event_name": name}
        payload.update(extra)
        return self.hook(json.dumps(payload).encode("utf-8"))

    def test_precompact_writes_note(self):
        write_jsonl(self.transcript, sample_lines())
        r = self.event("PreCompact")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        text = self.note.read_text(encoding="utf-8")
        head, rest = text.split("\n", 1)
        self.assertRegex(head, r"^# Handoff \d{4}-\d{2}-\d{2} \d{2}:\d{2} · session abcdef12$")
        want = "\n".join([
            r"cwd: C:\Users\dev\demo-app", "",
            "## Last prompts", "- first prompt, the one to keep", "- fix the bug in a.py", "",
            "## Files changed", "- C:/demo/a.py", "- C:/demo/c.md", "",
            "## Files read", "- C:/demo/b.py", "",
            "## Open tasks", "- [in_progress] write the tests", "- [pending] ship it", "",
            "## Last commands", "- pytest -q", ""])
        self.assertEqual(rest, want)

    def test_sessionend_writes_note(self):
        write_jsonl(self.transcript, sample_lines())
        r = self.event("SessionEnd")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.assertIn("- fix the bug in a.py", self.note.read_text(encoding="utf-8"))

    def test_sessionstart_excerpt(self):
        write_jsonl(self.transcript, sample_lines())
        self.event("PreCompact")
        for source in ("compact", "resume"):
            r = self.event("SessionStart", source=source)
            self.assertEqual(r.returncode, 0)
            hso = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]
            self.assertEqual(hso["hookEventName"], "SessionStart")
            ctx = hso["additionalContext"]
            self.assertLessEqual(len(ctx), 1500)
            self.assertIn(str(self.note), ctx)
            self.assertIn("- fix the bug in a.py", ctx)
            self.assertIn("- [in_progress] write the tests", ctx)
            self.assertIn("- C:/demo/a.py", ctx)
        for source in ("startup", "clear"):
            r = self.event("SessionStart", source=source)
            self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_startup_shows_progress_next_and_last_log(self):
        proj = self.cfg / "proj"
        (proj / "docs").mkdir(parents=True)
        log = "\n".join(f"- 2026-12-{i:02d}: entry {i} " + "x" * 900 for i in range(1, 30))
        (proj / "docs" / "progress.md").write_text(
            "# Progress\n\n## Done\n- old stuff\n\n## Next\n- ship the login page\n- ask Dana about prices\n\n## Log\n" + log + "\n",
            encoding="utf-8")
        for source in ("startup", "clear"):
            r = self.event("SessionStart", source=source, cwd=str(proj))
            ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
            self.assertLessEqual(len(ctx), 1500)
            self.assertIn("- ship the login page", ctx)
            self.assertIn("entry 29", ctx)
            self.assertNotIn("entry 27", ctx)
            self.assertNotIn("old stuff", ctx)
        r = self.event("SessionStart", source="compact", cwd=str(proj))  # no handoff note yet: nothing
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_plan_step_updates_and_compact_summary(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("handoff", HOOK)
        h = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(h)
        items = [{"content": c, "status": s} for c, s in (("a", "in_progress"), ("b", "pending"), ("c", "pending"))]
        lines = [json.dumps(x) for x in (
            tool("mcp__ccd_turn__update_plan", items=items),
            tool("mcp__ccd_turn__update_plan", advance=True),
            dict(user("This session is being continued from a previous conversation..."), isCompactSummary=True),
            user("real prompt"),
        )]
        got = h.scan(lines)
        self.assertEqual([t["status"] for t in got["plan"]], ["completed", "in_progress", "pending"])
        self.assertEqual(list(got["prompts"]), ["real prompt"])
        got = h.scan(lines[:2] + [json.dumps(tool("mcp__ccd_turn__update_plan", done=[2], start=3))])
        self.assertEqual([t["status"] for t in got["plan"]], ["completed", "completed", "in_progress"])

    def test_other_sessions_note_is_not_injected(self):
        write_jsonl(self.transcript, sample_lines())
        self.event("PreCompact")
        r = self.event("SessionStart", source="compact", session_id="another-session")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_week_old_notes_are_pruned(self):
        old_note = self.note.with_name(f"{SLUG}.old-session.md")
        old_note.parent.mkdir(parents=True)
        old_note.write_text("# old", encoding="utf-8")
        old = time.time() - 8 * 86400
        os.utime(old_note, (old, old))
        write_jsonl(self.transcript, sample_lines())
        self.event("PreCompact")
        self.assertTrue(self.note.is_file())
        self.assertFalse(old_note.exists())

    def test_stale_note_is_not_injected(self):
        write_jsonl(self.transcript, sample_lines())
        self.event("PreCompact")
        old = time.time() - 2 * 86400
        os.utime(self.note, (old, old))
        r = self.event("SessionStart", source="compact")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_excerpt_stays_under_limit(self):
        lines = [json.dumps(user("p" * 400 + f" {i}")) for i in range(8)]
        lines += [json.dumps(tool("Edit", file_path="C:/" + "d" * 190 + f"/{i}.py")) for i in range(30)]
        lines += [json.dumps(tool("mcp__ccd_turn__update_plan", items=[
            {"content": "t" * 400 + f" {i}", "status": "pending"} for i in range(20)]))]
        write_jsonl(self.transcript, lines)
        self.event("PreCompact")
        r = self.event("SessionStart", source="compact")
        ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(ctx), 1500)
        self.assertIn("- [pending] " + "t" * 50, ctx)  # tasks outrank files in the budget

    def test_garbage_input_exits_clean(self):
        for raw in (b"not json at all", b"", b"[1, 2, 3]", b"null", b"\xff\xfe\x00 junk",
                    b'{"hook_event_name": "PreCompact", "cwd": ["x"], "transcript_path": 5}',
                    b'{"hook_event_name": "SessionStart", "source": "compact", "cwd": ["x"]}',
                    b'{"hook_event_name": 7}'):
            r = self.hook(raw)
            self.assertEqual((r.returncode, r.stdout), (0, b""), raw)

    def test_deep_nesting_line_is_skipped(self):
        write_jsonl(self.transcript, ["[" * 200000, json.dumps(user("prompt after the deep line"))])
        r = self.event("PreCompact")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.assertIn("- prompt after the deep line", self.note.read_text(encoding="utf-8"))

    def test_missing_transcript_still_writes_header(self):
        r = self.event("PreCompact")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        text = self.note.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Handoff "))
        self.assertNotIn("## ", text)

    def test_40mb_transcript_is_fast_and_reads_the_end(self):
        filler = json.dumps({"type": "user", "timestamp": TS, "message": {"content": [
            {"type": "tool_result", "tool_use_id": "x", "content": "y" * 1000}]}}) + "\n"
        with open(self.transcript, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(user("EARLY prompt, before the 16 MB window")) + "\n")
            fh.write(filler * ((40 * 1024 * 1024) // len(filler)))
            for i in range(10):
                fh.write(json.dumps(user(f"late prompt {i}")) + "\n")
        self.assertGreater(self.transcript.stat().st_size, 39 * 1024 * 1024)
        t0 = time.perf_counter()
        r = self.event("PreCompact")
        elapsed = time.perf_counter() - t0
        sys.stderr.write(f"\n[40 MB transcript: hook took {elapsed:.2f} s]\n")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        self.assertLess(elapsed, 2.0)
        text = self.note.read_text(encoding="utf-8")
        self.assertIn("- late prompt 9\n", text)
        self.assertIn("- late prompt 2\n", text)
        self.assertNotIn("- late prompt 1\n", text)
        self.assertNotIn("EARLY prompt", text)

    def known(self, data):
        (self.cfg / "plugins").mkdir(exist_ok=True)
        (self.cfg / "plugins" / "known_marketplaces.json").write_text(json.dumps(data), encoding="utf-8")

    def test_autoupdate_asked_once(self):
        self.known({"context-diet": {"source": {"source": "github", "repo": "AlexS299/context-diet"}}})
        r = self.event("SessionStart", source="startup")
        ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        self.assertIn('{"source": "github", "repo": "AlexS299/context-diet"}', ctx)
        self.assertIn(str(self.cfg / "settings.json"), ctx)
        self.assertLess(len(ctx), 500)
        self.assertTrue((self.cfg / "context-diet" / "autoupdate-asked").is_file())
        r = self.event("SessionStart", source="startup")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_autoupdate_silent_for_directory_or_auto_update(self):
        src = {"source": "github", "repo": "AlexS299/context-diet"}
        for entry in ({"source": {"source": "directory", "path": "C:/dev/context-diet"}}, {"source": src, "autoUpdate": True}):
            self.known({"context-diet": entry})
            r = self.event("SessionStart", source="startup")
            self.assertEqual((r.returncode, r.stdout), (0, b""), entry)
            self.assertTrue((self.cfg / "context-diet" / "autoupdate-asked").is_file())
            (self.cfg / "context-diet" / "autoupdate-asked").unlink()
        self.known({"context-diet": {"source": src}})
        (self.cfg / "settings.json").write_text(json.dumps(
            {"extraKnownMarketplaces": {"context-diet": {"source": src, "autoUpdate": True}}}), encoding="utf-8")
        r = self.event("SessionStart", source="startup")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_new_start_text_is_noticed_once(self):
        notice = self.cfg / "context-diet" / "notice.txt"
        small = attachment(type="hook_success", hookEvent="SessionStart", stdout="Small rule: be brief.")
        write_jsonl(self.transcript, [small, json.dumps(user("prompt"))])
        r = self.event("PreCompact")  # first run: the store is the baseline, silent
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        store = self.cfg / "context-diet" / "session-start-text.json"
        self.assertEqual(json.loads(store.read_text(encoding="utf-8")), {"Small rule: be brief.": 5})
        self.assertFalse(notice.exists())

        big = [attachment(type="hook_success", hookEvent="SessionStart", stdout=f"Team rule {i}: " + "x" * 4400) for i in range(1, 5)]
        noise = [
            attachment(type="hook_success", hookEvent="SessionStart", stdout="Tiny new rule."),
            attachment(type="hook_success", hookEvent="SessionStart", stdout="context-diet handoff (x) " + "y" * 5000),
            attachment(type="hook_success", hookEvent="SessionStart",
                       stdout=json.dumps({"hookSpecificOutput": {"additionalContext": "z" * 5000}})),
            attachment(type="hook_success", hookEvent="PostToolUse", stdout="w" * 5000),
        ]
        write_jsonl(self.transcript, [small] + big + noise)
        r = self.event("SessionEnd")
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        lines = notice.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 4)
        for i, line in enumerate(lines, 1):
            self.assertTrue(line.startswith(f'New text at every session start: "Team rule {i}: '), line)
            self.assertIn("~1103 tokens. See: python ", line)
        self.assertEqual(sorted(json.loads(store.read_text(encoding="utf-8"))),
                         sorted(["Small rule: be brief.", "Tiny new rule."] + [(f"Team rule {i}: " + "x" * 4400)[:50] for i in range(1, 5)]))

        r = self.event("SessionStart", source="startup")  # the notice shows once, at most 3 lines
        ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(ctx.startswith("context-diet notice for the user (mention it once, briefly):\n"))
        self.assertIn("Team rule 3", ctx)
        self.assertNotIn("Team rule 4", ctx)
        self.assertFalse(notice.exists())
        r = self.event("SessionStart", source="compact")  # the handoff note is there; the notice is not repeated
        self.assertNotIn(b"notice for the user", r.stdout)


if __name__ == "__main__":
    unittest.main()
