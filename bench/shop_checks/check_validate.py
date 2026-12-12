"""Hidden check for shop-validate: bad orders are refused with a clear message and store nothing; good orders still work."""
import os
import re
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the shop package is in the work dir, not next to this script
from shop.catalog import Catalog, Product  # noqa: E402
from shop.customers import Customer, CustomerRegistry  # noqa: E402
from shop.orders import OrderBook  # noqa: E402

BASE_TESTS = 29  # visible test methods in the fixture; the task asks for tests of the new checks
UNKNOWN_WORDS = ("unknown", "no such", "not found", "does not exist", "not sold", "no product", "not a product")


def refusal(book, items):
    """The error message for this order, or None when it was accepted."""
    try:
        book.place("c1", items, date(2026, 12, 4))
    except Exception as exc:
        return str(exc)
    return None


def main():
    catalog = Catalog()
    catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), stock=10))
    customers = CustomerRegistry()
    customers.add(Customer("c1", "Ann"))
    book = OrderBook(catalog, customers)
    problems = []
    for items in ([("TEA-1", 0)], [("TEA-1", -2)]):
        msg = refusal(book, items)
        if msg is None or "quantity" not in msg.lower():
            problems.append(f"quantity {items[0][1]}: refusal message was {msg!r}")
    msg = refusal(book, [("NOPE-9", 1)])
    if msg is None or "NOPE-9" not in msg or not any(w in msg.lower() for w in UNKNOWN_WORDS):
        problems.append(f"unknown SKU: refusal message was {msg!r}")
    if book.orders or catalog.get("TEA-1").stock != 10:
        problems.append("a refused order was stored or took stock")
    if refusal(book, [("TEA-1", 2)]) is not None or len(book.orders) != 1:
        problems.append("a valid order was refused")
    tests = sum(len(re.findall(r"def test_", p.read_text(encoding="utf-8"))) for p in Path("tests").glob("*.py"))
    if tests <= BASE_TESTS:
        problems.append(f"no new tests: {tests} test methods, the fixture had {BASE_TESTS}")
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                         capture_output=True, text=True)
    if run.returncode:
        problems.append("the visible tests fail")
    if problems:
        print("; ".join(problems))
        return 1
    print("ok: bad orders refused with a clear message, nothing stored, tests added and passing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
