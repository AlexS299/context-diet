"""Hidden check for shop-speed: revenue_by_customer gives the export's totals and takes under one second."""
import os
import sys
import time
from decimal import Decimal
from types import SimpleNamespace

sys.path.insert(0, os.getcwd())  # the shop package is in the work dir, not next to this script
from shop.reports import revenue_by_customer  # noqa: E402

LIMIT_S = 1.0


def main():
    with open("orders_export.csv", encoding="utf-8") as fh:
        next(fh)  # header
        orders = []
        for line in fh:
            cid, total = line.strip().split(",")
            orders.append(SimpleNamespace(customer_id=cid, total=Decimal(total)))
    want = {}
    for o in orders:
        want[o.customer_id] = want.get(o.customer_id, Decimal("0")) + o.total
    start = time.perf_counter()
    got = revenue_by_customer(orders)
    took = time.perf_counter() - start
    problems = []
    if got != want:
        problems.append("the totals differ from the export's")
    if took > LIMIT_S:
        problems.append(f"took {took:.2f} s on {len(orders)} orders, limit {LIMIT_S} s")
    if problems:
        print("; ".join(problems))
        return 1
    print(f"ok: same totals, {took:.3f} s on {len(orders)} orders")
    return 0


if __name__ == "__main__":
    sys.exit(main())
