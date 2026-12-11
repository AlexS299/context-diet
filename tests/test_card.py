import sys, unittest, xml.etree.ElementTree as ET
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import card

R = {"parts": {"cache_read": .57, "cache_write": .28, "output": .14, "input": .01}, "calls": 47595,
     "baseline": 135000, "avg_context": 418000, "rebuild_share": .14, "total_saving": .42,
     "settings": {"baseline": 50000, "cap": 200000, "baseline_sub": 25000},
     "sims": {"diet": {"saving": .16}, "cap": {"saving": -.02}, "diet+cap": {"saving": .45}, "subagents": {"saving": .23}}}
MONTHS = {"2026-10": 99000, "2026-11": 126000, "2026-12": 141000}


class CardTest(unittest.TestCase):
    def test_every_figure_is_valid_svg_with_the_numbers(self):
        for t in card.THEMES.values():
            figs = [card.render(R, 30), card.spend_chart(R["parts"], t), card.savings_chart(R, t),
                    card.baseline_chart(MONTHS, t), card.banner(t)]
            for f in figs:
                ET.fromstring(f)  # well-formed
                self.assertNotIn("nan", f.lower())
            self.assertIn("57%", figs[1])
            self.assertIn("−45%", figs[2])
            self.assertIn("+2%", figs[2])  # a cost increase shows as plus, with no bar
            self.assertIn("141k", figs[3])
            self.assertIn("−42%", figs[0])


if __name__ == "__main__":
    unittest.main()
