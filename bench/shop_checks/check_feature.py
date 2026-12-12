"""Hidden check for shop-feature: loyalty points (1 per full 10.00 paid), kept on the customer and in the monthly report."""
import os
import re
import sys
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.getcwd())  # the shop package is in the work dir, not next to this script
from shop.catalog import Catalog, Product  # noqa: E402
from shop.customers import Customer, CustomerRegistry  # noqa: E402
from shop.orders import OrderBook  # noqa: E402
from shop.reports import monthly_sales  # noqa: E402


def points_on(customer):
    """Whole-number attributes of the customer whose name says points or loyalty."""
    found = []
    for name in dir(customer):
        value = getattr(customer, name)
        if ("point" in name.lower() or "loyal" in name.lower()) and type(value) is int:
            found.append(value)
    return found


def main():
    catalog = Catalog()
    catalog.add(Product("DESK-1", "Desk", Decimal("1245.45"), stock=5))
    customers = CustomerRegistry()
    customers.add(Customer("c1", "Ann"))
    book = OrderBook(catalog, customers)
    for _ in range(2):  # each order pays 1370.00: 137 points, 274 in all
        book.place("c1", [("DESK-1", 1)], date(2026, 12, 5))
    problems = []
    if [o.total for o in book.orders] != [Decimal("1370.00")] * 2:
        problems.append(f"order totals are {[str(o.total) for o in book.orders]}, should be 1370.00 each")
    if 274 not in points_on(customers.get("c1")):
        problems.append(f"customer points are {points_on(customers.get('c1'))}, should be 274")
    if not re.search(r"(?<![\d.])274(?![\d.])", repr(monthly_sales(book.orders, 2026, 12))):
        problems.append("the monthly sales report does not show 274 points")
    if problems:
        print("; ".join(problems))
        return 1
    print("ok: 274 points on the customer and in the monthly report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
