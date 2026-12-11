"""Rebuild the README figures from tokscope output.

  python scripts/tokscope.py --json > /tmp/r30.json
  python scripts/tokscope.py --days 230 --json > /tmp/r230.json    # for the by-month baseline
  python assets/build.py /tmp/r30.json /tmp/r230.json

Writes assets/*.svg (light and dark) and assets/numbers.json (percentages and token counts only, no money).
"""
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import card  # noqa: E402

r = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
months = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))["baseline_by_month"] if len(sys.argv) > 2 else {}
for name, t in card.THEMES.items():
    (HERE / f"banner-{name}.svg").write_text(card.banner(t), encoding="utf-8")
    (HERE / f"spend-{name}.svg").write_text(card.spend_chart(r["parts"], t), encoding="utf-8")
    (HERE / f"savings-{name}.svg").write_text(card.savings_chart(r, t), encoding="utf-8")
    if len(months) >= 3:
        (HERE / f"baseline-{name}.svg").write_text(card.baseline_chart(months, t), encoding="utf-8")
(HERE / "card.svg").write_text(card.render(r, 30), encoding="utf-8")
keep = {k: r[k] for k in ("sessions", "subagent_runs", "calls", "parts", "baseline", "baseline_sub", "avg_context",
                          "share_over_200k", "share_over_400k", "calls_per_session", "rebuild_share", "compactions",
                          "calibration", "settings", "total_saving")}
keep["sims"] = {k: {"saving": v["saving"]} for k, v in r["sims"].items()}
keep["baseline_by_month"] = months or r["baseline_by_month"]
(HERE / "numbers.json").write_text(json.dumps(keep, indent=2), encoding="utf-8")
print("wrote", ", ".join(sorted(p.name for p in HERE.glob("*.svg"))))
