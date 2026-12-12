"""shop-speed setup (runs in the work dir): writes a 20,000-order export and makes revenue_by_customer quadratic."""
import random
from pathlib import Path

rng = random.Random(20261212)
rows = ["customer_id,total"]
for _ in range(20000):
    cents = rng.randrange(100, 200000)
    rows.append(f"c{rng.randrange(2000):04d},{cents // 100}.{cents % 100:02d}")
Path("orders_export.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")

SLOW = '''def revenue_by_customer(orders):
    """Total paid per customer id, over the given orders."""
    return {cid: sum((o.total for o in orders if o.customer_id == cid), ZERO)
            for cid in {o.customer_id for o in orders}}
'''
path = Path("shop/reports.py")
text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
head, found, _ = text.partition("def revenue_by_customer(orders):")
assert found, "reports.py changed: update shop_tasks/speed.py"
path.write_text(head + SLOW, encoding="utf-8")
