"""context-diet scripts hint hook, run as a subprocess against temp config and project dirs: matches, no match, garbage, size cap."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "scripts_hint.py"
SITE = ("- `site_shots.py` — screenshots of a page at 375/1024/1440. Run: `python scripts/site_shots.py URL`. "
        "Keys: screenshot, widths, צילום מסך")
RESIZE = "- `resize_img.py` — shrinks pictures for the web. Keys: thumbnail, compress, תמונה"
PROMPT_EN = "take screenshots of the page at three widths"


class ScriptsHintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "config"
        self.proj = Path(self.tmp.name) / "project"
        self.proj.mkdir()
        self.proj_index = self.proj / "scripts" / "SCRIPTS.md"
        self.global_index = self.cfg / "context-diet" / "scripts" / "SCRIPTS.md"

    def tearDown(self):
        self.tmp.cleanup()

    def write_index(self, path, *lines):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def hook(self, payload):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        env = dict(os.environ, CLAUDE_CONFIG_DIR=str(self.cfg))
        return subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw,
                              capture_output=True, env=env, timeout=60)

    def ask(self, prompt):
        return self.hook({"session_id": "s1", "hook_event_name": "UserPromptSubmit",
                          "prompt": prompt, "cwd": str(self.proj)})

    def context(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        hso = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]
        self.assertEqual(hso["hookEventName"], "UserPromptSubmit")
        return hso["additionalContext"]

    def test_english_prompt_matches_project_index(self):
        self.write_index(self.proj_index, "# Scripts", SITE)
        ctx = self.context(self.ask(PROMPT_EN))
        self.assertIn(SITE.partition("Keys:")[0].rstrip(), ctx)
        self.assertNotIn("Keys:", ctx)  # keys match prompts; they are not shown
        self.assertTrue(ctx.endswith("\nIndexes: " + str(self.proj_index)))

    def test_hebrew_prompt_matches_hebrew_keys(self):
        self.write_index(self.proj_index, SITE)
        self.assertIn("site_shots.py", self.context(self.ask("תעשה צילום מסך לדף")))

    def test_hebrew_prefix_letter_is_stripped(self):
        self.write_index(self.proj_index, SITE)  # "הצילום" only matches "צילום" after the ה is dropped
        self.assertIn("site_shots.py", self.context(self.ask("אני רוצה את הצילום")))

    def test_unrelated_prompt_prints_nothing(self):
        self.write_index(self.proj_index, SITE)
        r = self.ask("fix the login bug in the header")
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_paths_in_run_command_do_not_match(self):
        self.write_index(self.proj_index, "- `tok.py` — token report. Run: `python C:/Users/dev/kit/scripts/tok.py`. Keys: tokens")
        self.assertEqual(self.ask("open C:/Users/dev/kit/scripts/other.py").stdout, b"")

    def test_luau_entry_matches(self):
        self.write_index(self.proj_index, "- `studio_state.luau` — Studio check in one call. Keys: playtest, סטודיו")
        self.assertIn("studio_state.luau", self.context(self.ask("תבדוק בסטודיו את המשחק")))

    def test_task_notification_prints_nothing(self):
        self.write_index(self.proj_index, "- `tok.py` — token report. Keys: tokens, cost")
        self.assertEqual(self.ask("<task-notification> tokens cost </task-notification>").stdout, b"")
        self.assertEqual(self.ask("Another session sent a message:\n<agent-message from=\"x\"> tokens cost").stdout, b"")

    def test_key_words_count_double(self):
        self.write_index(self.proj_index, "- `ping.sh` — checks uptime. Keys: latency")
        self.assertEqual(self.ask("uptime").stdout, b"")  # description word alone scores 1
        self.assertIn("ping.sh", self.context(self.ask("latency")))  # key word alone scores 2

    def test_global_and_project_indexes_both_match(self):
        self.write_index(self.proj_index, SITE)
        self.write_index(self.global_index, RESIZE)
        ctx = self.context(self.ask(PROMPT_EN + " and compress the thumbnail"))
        self.assertIn("site_shots.py", ctx)
        self.assertIn("resize_img.py", ctx)
        self.assertTrue(ctx.endswith("\nIndexes: " + str(self.proj_index) + ", " + str(self.global_index)))

    def test_global_index_alone_matches(self):
        self.write_index(self.proj_index, SITE)
        self.write_index(self.global_index, RESIZE)
        ctx = self.context(self.ask("compress the thumbnail please"))
        self.assertIn("resize_img.py", ctx)
        self.assertTrue(ctx.endswith("\nIndexes: " + str(self.global_index)))

    def test_missing_indexes_print_nothing(self):
        r = self.ask(PROMPT_EN)  # project dir exists, no SCRIPTS.md anywhere
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_missing_cwd_still_reads_global_index(self):
        self.write_index(self.global_index, RESIZE)
        r = self.hook({"hook_event_name": "UserPromptSubmit", "prompt": "compress the thumbnail"})
        self.assertIn("resize_img.py", self.context(r))

    def test_other_events_print_nothing(self):
        self.write_index(self.proj_index, SITE)
        r = self.hook({"hook_event_name": "Stop", "prompt": PROMPT_EN, "cwd": str(self.proj)})
        self.assertEqual((r.returncode, r.stdout), (0, b""))

    def test_garbage_input_exits_clean(self):
        self.write_index(self.proj_index, SITE)
        for raw in (b"not json at all", b"", b"[1, 2, 3]", b"null", b"\xff\xfe\x00 junk",
                    b'{"hook_event_name": "UserPromptSubmit"}',
                    b'{"hook_event_name": "UserPromptSubmit", "prompt": 7, "cwd": ["x"]}'):
            r = self.hook(raw)
            self.assertEqual((r.returncode, r.stdout), (0, b""), raw)

    def test_output_capped_and_top_three_only(self):
        lines = [f"- `tool_{i}.py` — screenshots of a page at three widths, " + "long description " * 20
                 + "Keys: screenshot, widths, צילום מסך" for i in range(50)]
        self.write_index(self.proj_index, *lines)
        ctx = self.context(self.ask(PROMPT_EN))
        self.assertLessEqual(len(ctx), 900)
        entry_lines = [x for x in ctx.split("\n") if x.startswith("- `tool_")]
        self.assertEqual(len(entry_lines), 3)
        self.assertTrue(all(len(x) <= 240 for x in entry_lines))
        self.assertIn("- `tool_0.py`", ctx)  # ties keep file order


if __name__ == "__main__":
    unittest.main()
