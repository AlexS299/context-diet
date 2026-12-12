"""Synthetic config dir: plan picks only unused, unreferenced, old items; apply + restore is lossless."""
import hashlib, io, json, os, sys, tempfile, time, unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import context_audit as ca  # noqa: E402

OLD = time.time() - 200 * 86400
NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def md(path, name, desc, old=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {desc}\n---\nbody\n", encoding="utf-8")
    if old:
        os.utime(path, (OLD, OLD))


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(Path(root).rglob("*")):
        if ".context-diet-archive" in p.parts:
            continue
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


class AuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        c = self.cfg = Path(self.tmp.name)
        os.environ["CLAUDE_CONFIG_DIR"] = str(c)
        for n in ("used-skill", "slash-skill", "ref-skill", "old-skill"):
            md(c / "skills" / n / "SKILL.md", n, f"does {n} things " * 20)
        md(c / "skills" / "new-skill" / "SKILL.md", "new-skill", "fresh", old=False)
        md(c / "commands" / "grp" / "old-cmd.md", "x", "old command")
        md(c / "commands" / "grp" / "used-cmd.md", "x", "used command")
        md(c / "agents" / "used-agent.md", "used-agent", "agent")
        md(c / "agents" / "old-agent.md", "old-agent", "agent " * 50)
        plug = c / "plugins" / "cache" / "mkt"
        md(plug / "deadplug" / "1.0" / "skills" / "a" / "SKILL.md", "a", "dead plugin skill")
        md(plug / "liveplug" / "1.0" / "skills" / "b" / "SKILL.md", "b", "live plugin skill")
        settings = '{\n    "enabledPlugins": {"deadplug@mkt": true, "liveplug@mkt": true},\n    "theme": "dark"\n}\n'
        (c / "settings.json").write_text(settings, encoding="utf-8")
        (c / "CLAUDE.md").write_text("Always use ref-skill for X.\n", encoding="utf-8")
        lines = [
            {"type": "assistant", "timestamp": NOW, "message": {"content": [
                {"type": "tool_use", "name": "Skill", "input": {"skill": "used-skill"}},
                {"type": "tool_use", "name": "Skill", "input": {"skill": "liveplug:b"}},
                {"type": "tool_use", "name": "Agent", "input": {"subagent_type": "used-agent"}},
                {"type": "tool_use", "name": "mcp__srv__do", "input": {}}]}},
            {"type": "user", "timestamp": NOW, "message": {"content": "<command-name>/slash-skill</command-name> <command-name>/grp:used-cmd</command-name>"}},
            {"type": "assistant", "timestamp": "2020-01-01T00:00:00Z", "message": {"content": [
                {"type": "tool_use", "name": "Skill", "input": {"skill": "old-skill"}}]}},
        ]
        (c / "projects" / "p").mkdir(parents=True)
        (c / "projects" / "p" / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        self.plan = c / "plan.json"

    def tearDown(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            ca.main(list(argv))
        return buf.getvalue()

    def test_plan_apply_restore(self):
        out = self.run_cmd("plan", "--out", str(self.plan), "--refs", str(self.cfg / "CLAUDE.md"))
        self.assertIn("MCP servers used", out)
        plan = json.loads(self.plan.read_text(encoding="utf-8"))
        names = sorted(i["name"] for i in plan["items"])
        self.assertEqual(names, ["grp:old-cmd", "old-agent", "old-skill"])  # old use (2020) does not count
        self.assertEqual(plan["plugins"], ["deadplug@mkt"])

        self.plan.unlink()
        (self.cfg / "p.json").write_text(json.dumps(plan), encoding="utf-8")
        before = tree_hash(self.cfg)
        self.run_cmd("apply", str(self.cfg / "p.json"))
        self.assertFalse((self.cfg / "skills" / "old-skill").exists())
        self.assertTrue((self.cfg / "skills" / "used-skill").exists())
        self.assertFalse(json.loads((self.cfg / "settings.json").read_text())["enabledPlugins"]["deadplug@mkt"])
        self.assertNotEqual(tree_hash(self.cfg), before)

        out = self.run_cmd("restore")
        self.assertIn("conflicts: 0", out)
        self.assertEqual(tree_hash(self.cfg), before)  # byte-identical, settings.json included

    def test_only_and_tracked_edits(self):
        self.run_cmd("plan", "--out", str(self.plan), "--refs", str(self.cfg / "CLAUDE.md"))
        before = tree_hash(self.cfg)
        self.run_cmd("apply", str(self.plan))
        mpath = ca.latest_manifest(self.cfg)
        outside = Path(self.tmp.name) / "outside.md"  # stands in for a file outside the archive set
        outside.write_text("old rules", encoding="utf-8")
        before_outside = outside.read_bytes()
        ca.track_edit(mpath, self.cfg / "CLAUDE.md", "trimmed")
        ca.track_move(mpath, outside)
        self.assertFalse(outside.exists())
        self.run_cmd("restore", "--only", "old-skill")
        self.assertTrue((self.cfg / "skills" / "old-skill").is_dir())
        self.assertFalse((self.cfg / "agents" / "old-agent.md").exists())
        self.run_cmd("restore")
        self.assertEqual(outside.read_bytes(), before_outside)
        self.assertEqual((self.cfg / "CLAUDE.md").read_text(encoding="utf-8"), "Always use ref-skill for X.\n")
        self.assertTrue((self.cfg / "agents" / "old-agent.md").exists())

    def test_setup_needs_diet_and_restores_in_order(self):
        with self.assertRaises(SystemExit):
            self.run_cmd("setup")
        self.run_cmd("plan", "--out", str(self.plan), "--refs", str(self.cfg / "CLAUDE.md"))
        before = tree_hash(self.cfg)
        self.run_cmd("apply", str(self.plan))
        sp = self.cfg / "settings.json"
        after_diet = sp.read_bytes()
        self.run_cmd("setup")
        s = json.loads(sp.read_text(encoding="utf-8"))
        self.assertEqual(s["autoCompactWindow"], 200000)
        self.assertIn("lean_status.py", s["statusLine"]["command"])
        self.run_cmd("restore")  # newest open manifest = setup
        self.assertEqual(sp.read_bytes(), after_diet)
        self.run_cmd("restore")  # then the diet
        self.assertEqual(tree_hash(self.cfg), before)

    def fat_baseline(self):
        """A main session whose first call has 133k of context: the fixed baseline."""
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        u = {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 133_000, "output_tokens": 100}
        line = {"type": "assistant", "timestamp": now, "message": {"id": "big", "model": "claude-opus-5-5", "usage": u}}
        (self.cfg / "projects" / "q").mkdir()
        (self.cfg / "projects" / "q" / "big.jsonl").write_text(json.dumps(line, separators=(",", ":")) + "\n", encoding="utf-8")

    def window(self):
        return json.loads((self.cfg / "settings.json").read_text(encoding="utf-8"))["autoCompactWindow"]

    def test_setup_sizes_window_to_fat_baseline(self):
        self.fat_baseline()
        out = self.run_cmd("setup", "--force")
        self.assertEqual(self.window(), 300000)
        self.assertIn("your fixed baseline is 133k per call; a 200k window would compact over and over, using 300k", out)

    def test_setup_explicit_window_kept_with_warning(self):
        self.fat_baseline()
        out = self.run_cmd("setup", "--force", "--window", "200000")
        self.assertEqual(self.window(), 200000)
        self.assertIn("warning: a 200k window is below 300k for your 133k baseline", out)

    def test_setup_without_data_keeps_200k(self):
        out = self.run_cmd("setup", "--force")
        self.assertEqual(self.window(), 200000)
        self.assertNotIn("baseline", out)

    def test_restore_keeps_later_manual_edits(self):
        self.run_cmd("plan", "--out", str(self.plan), "--refs", str(self.cfg / "CLAUDE.md"))
        self.run_cmd("apply", str(self.plan))
        s = json.loads((self.cfg / "settings.json").read_text())
        s["theme"] = "light"
        (self.cfg / "settings.json").write_text(json.dumps(s), encoding="utf-8")
        self.run_cmd("restore")
        s = json.loads((self.cfg / "settings.json").read_text())
        self.assertEqual(s["theme"], "light")
        self.assertTrue(s["enabledPlugins"]["deadplug@mkt"])

    def test_hook_text(self):
        def att(**a):
            return json.dumps({"type": "attachment", "timestamp": NOW, "attachment": a})
        text = "Use the brief style. Keep it short."
        (self.cfg / "projects" / "p" / "h.jsonl").write_text("\n".join([
            att(type="hook_success", hookEvent="SessionStart", hookName="SessionStart:startup", stdout=text),
            att(type="hook_additional_context", hookEvent="UserPromptSubmit", content=["Rule one: plain words.", "Rule two: no emojis."]),
            att(type="hook_success", hookEvent="PostToolUse", stdout="lint ok"),  # not in context
            att(type="hook_success", hookEvent="SessionStart", stdout="  "),  # empty
            att(type="hook_success", hookEvent="SessionStart", stdout='{"hookSpecificOutput": {"additionalContext": "x"}}'),  # JSON: counted via its own attachment
        ]), encoding="utf-8")
        (self.cfg / "projects" / "q").mkdir()
        (self.cfg / "projects" / "q" / "h2.jsonl").write_text(
            att(type="hook_success", hookEvent="SessionStart", stdout=text), encoding="utf-8")
        rows = ca.hook_text(self.cfg, 7)
        self.assertEqual([(r["event"], r["injections"], len(r["sessions"])) for r in rows],
                         [("SessionStart", 2, 2), ("UserPromptSubmit", 1, 1)])
        self.assertEqual(rows[1]["sample"], "Rule one: plain words. Rule two: no emojis.")
        out = self.run_cmd("plan", "--days", "7", "--out", str(self.plan))
        self.assertIn("Hook text added to context in 7 days (report only):", out)
        self.assertIn("Rule one: plain words. Rule two: no emojis.", out)
        self.assertIn("SessionStart hooks: ~", out)
        self.assertIn("(2 sessions;", out)
        self.assertNotIn("Near-duplicate", out)
        hooks = json.loads(self.plan.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual([(h["event"], h["injections"], h["sessions"]) for h in hooks],
                         [("SessionStart", 2, 2), ("UserPromptSubmit", 1, 1)])

    def test_near_duplicates(self):
        r = lambda text, sample, event="SessionStart", sessions=("s1",): dict(text=text, sample=sample, event=event, sessions=set(sessions))
        copy = "Always invoke the matching skill before answering any request"
        rows = [r(copy, "a"), r("Note: " + copy.lower() + ".", "b"), r("Write the least code that fully works", "c"),
                r(copy, "d", event="SubagentStart"), r(copy, "e", sessions=("s9",))]
        self.assertEqual([(x["sample"], y["sample"]) for x, y in ca.near_duplicates(rows)], [("a", "b")])


if __name__ == "__main__":
    unittest.main()
