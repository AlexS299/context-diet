import subprocess, sys, tempfile, unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "shots.py"


class ShotsTest(unittest.TestCase):
    def test_dry_run_frames_narrow_widths_only(self):
        with tempfile.TemporaryDirectory() as d:
            page = Path(d) / "page.html"
            page.write_text("<h1>hi</h1>", encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPT), str(page), "--widths", "375,1024", "--out", d, "--dry-run"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.strip().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertIn("--window-size=600,2400", lines[0])
            self.assertIn("frame-375.html", lines[0])
            self.assertIn("--window-size=1024,2400", lines[1])
            self.assertIn("page.html", lines[1])
            self.assertIn('width:375px', (Path(d) / "frame-375.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
