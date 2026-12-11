"""Runs the Roblox Studio check script against a fake `game` with Lune; skipped where Lune isn't installed."""
import shutil, subprocess, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class StudioStateTest(unittest.TestCase):
    def test_report_from_fake_game(self):
        lune = shutil.which("lune")
        if not lune:
            self.skipTest("lune not installed")
        r = subprocess.run([lune, "run", str(ROOT / "scripts" / "roblox" / "test_studio_state.luau")],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS", r.stdout)


if __name__ == "__main__":
    unittest.main()
