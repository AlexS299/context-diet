import subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "omega.py"


def run(d):
    return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "init", str(d)], capture_output=True, text=True)


class OmegaInitTest(unittest.TestCase):
    def test_new_project_then_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(d).returncode, 0)
            md = (Path(d) / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertIn("<!-- context-diet:omega -->", md)
            self.assertIn("## Next", (Path(d) / "docs" / "progress.md").read_text(encoding="utf-8"))
            self.assertTrue((Path(d) / "scripts" / "SCRIPTS.md").is_file())
            before = {p: p.read_bytes() for p in Path(d).rglob("*") if p.is_file()}
            self.assertEqual(run(d).returncode, 0)  # second run changes nothing
            self.assertEqual(before, {p: p.read_bytes() for p in Path(d).rglob("*") if p.is_file()})

    def test_existing_files_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "docs").mkdir()
            (Path(d) / "docs" / "progress.md").write_text("# mine\n", encoding="utf-8")
            (Path(d) / "CLAUDE.md").write_text("# My rules\n- keep this\n", encoding="utf-8")
            out = run(d).stdout
            self.assertEqual((Path(d) / "docs" / "progress.md").read_text(encoding="utf-8"), "# mine\n")
            md = (Path(d) / "CLAUDE.md").read_text(encoding="utf-8")
            self.assertTrue(md.startswith("# My rules\n- keep this\n\n<!-- context-diet:omega -->"))
            self.assertIn("read the docs whole", out)


if __name__ == "__main__":
    unittest.main()
