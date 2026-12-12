"""Hidden check for shop-rename: the sku field is product_code everywhere in shop/ and tests/, and nothing breaks."""
import ast
import dataclasses
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, os.getcwd())  # the shop package is in the work dir, not next to this script
from shop.catalog import Catalog, Product  # noqa: E402
from shop.customers import Customer, CustomerRegistry  # noqa: E402
from shop.orders import OrderBook  # noqa: E402


def old_names(path):
    """Names in one file that still have 'sku' as a word: identifiers, attributes, arguments, one-word strings."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, (ast.Name, ast.Attribute)):
            found.append(node.id if isinstance(node, ast.Name) else node.attr)
        elif isinstance(node, ast.arg):
            found.append(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            found.append(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("test"):
            found.append(node.name)  # test names are descriptions, not references to the field
        elif isinstance(node, ast.alias):
            found.append(node.asname or node.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip().lower() == "sku":
            found.append(node.value)
    return sorted({n for n in found if {"sku", "skus"} & set(n.lower().split("_"))})


def main():
    problems = []
    for path in [*Path("shop").glob("*.py"), *Path("tests").glob("*.py")]:
        hits = old_names(path)
        if hits:
            problems.append(f"{path.as_posix()} still uses {hits}")
    if "product_code" not in [f.name for f in dataclasses.fields(Product)]:
        problems.append("Product has no product_code field")
    run = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                         capture_output=True, text=True)
    if run.returncode:
        problems.append("the visible tests fail: " + run.stderr.strip().splitlines()[-1])
    catalog = Catalog()
    catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), 10))
    customers = CustomerRegistry()
    customers.add(Customer("c1", "Ann"))
    book = OrderBook(catalog, customers)
    order = book.place("c1", [("TEA-1", 2)], date(2026, 12, 1))
    if order.total != Decimal("9.90") or catalog.get("TEA-1").stock != 8:
        problems.append(f"an order of 2 x TEA-1 gave total {order.total} and stock {catalog.get('TEA-1').stock}")
    if problems:
        print("; ".join(problems))
        return 1
    print("ok: sku renamed to product_code, tests pass, orders work")
    return 0


if __name__ == "__main__":
    sys.exit(main())
