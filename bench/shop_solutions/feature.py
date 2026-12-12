"""Reference for shop-feature (runs in the work dir): points on the customer per order, and in the monthly sales."""
from pathlib import Path


def edit(path, old, new):
    p = Path(path)
    text = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert text.count(old) == 1, f"{path}: anchor not found once"
    p.write_text(text.replace(old, new), encoding="utf-8")


edit("shop/customers.py", '    tier: str = "standard"\n',
     '    tier: str = "standard"\n    points: int = 0  # loyalty points: one per full 10.00 paid\n')
edit("shop/orders.py", "        self.orders.append(order)\n",
     "        customer.points += int(breakdown.total // 10)\n        self.orders.append(order)\n")
edit("shop/reports.py", '        "total": sum((o.total for o in chosen), ZERO),\n    }',
     '        "total": sum((o.total for o in chosen), ZERO),\n'
     '        "points": sum(int(o.total // 10) for o in chosen),\n    }')
