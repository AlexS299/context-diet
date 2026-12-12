"""Reports over placed orders: monthly sales, best sellers and revenue per customer."""
from collections import defaultdict
from decimal import Decimal

ZERO = Decimal("0")


def monthly_sales(orders, year, month):
    """What the orders placed in one month brought in: a dict with orders, subtotal, discount, tax and total."""
    chosen = [o for o in orders if (o.placed_on.year, o.placed_on.month) == (year, month)]
    return {
        "orders": len(chosen),
        "subtotal": sum((o.subtotal for o in chosen), ZERO),
        "discount": sum((o.discount for o in chosen), ZERO),
        "tax": sum((o.tax for o in chosen), ZERO),
        "total": sum((o.total for o in chosen), ZERO),
    }


def top_products(orders, limit=5):
    """(sku, units) for the best sellers: most units first, ties broken by SKU."""
    units = defaultdict(int)
    for order in orders:
        for line in order.lines:
            units[line.sku] += line.quantity
    return sorted(units.items(), key=lambda item: (-item[1], item[0]))[:limit]


def revenue_by_customer(orders):
    """Total paid per customer id, over the given orders."""
    totals = defaultdict(lambda: ZERO)
    for order in orders:
        totals[order.customer_id] += order.total
    return dict(totals)
