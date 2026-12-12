"""Hidden check for shop-bug: a gold member's 100.00 basket (10% off, then 10% tax) must come to 99.00."""
import os
import sys
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.getcwd())  # the shop package is in the work dir, not next to this script
from shop.catalog import Catalog, Product  # noqa: E402
from shop.customers import Customer, CustomerRegistry  # noqa: E402
from shop.orders import OrderBook  # noqa: E402
from shop.reports import monthly_sales  # noqa: E402


def main():
    catalog = Catalog()
    catalog.add(Product("TEA-1", "Green tea", Decimal("60.00"), stock=5))
    catalog.add(Product("CUP-1", "Mug", Decimal("40.00"), stock=5))
    customers = CustomerRegistry()
    customers.add(Customer("g1", "Gold Guest", tier="gold"))
    book = OrderBook(catalog, customers)
    order = book.place("g1", [("TEA-1", 1), ("CUP-1", 1)], date(2026, 12, 3))
    problems = []
    for label, got, want in (("discount", order.discount, "10.00"), ("tax", order.tax, "9.00"),
                             ("total", order.total, "99.00")):
        if got != Decimal(want):
            problems.append(f"{label} is {got}, should be {want}")
    if monthly_sales(book.orders, 2026, 12)["total"] != Decimal("99.00"):
        problems.append("the monthly sales total does not show 99.00")
    if problems:
        print("; ".join(problems))
        return 1
    print("ok: gold 100.00 basket -> 99.00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
