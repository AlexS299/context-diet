"""Reference fix for shop-speed (runs in the work dir): one pass over the orders, same totals."""
from pathlib import Path

FAST = '''def revenue_by_customer(orders):
    """Total paid per customer id, over the given orders."""
    totals = defaultdict(lambda: ZERO)
    for order in orders:
        totals[order.customer_id] += order.total
    return dict(totals)
'''
path = Path("shop/reports.py")
text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
head, found, _ = text.partition("def revenue_by_customer(orders):")
assert found, "revenue_by_customer not found"
path.write_text(head + FAST, encoding="utf-8")
