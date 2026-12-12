"""Reference for shop-validate (runs in the work dir): refuse bad quantities and unknown SKUs, and test them."""
from pathlib import Path


def edit(path, old, new):
    p = Path(path)
    text = p.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert text.count(old) == 1, f"{path}: anchor not found once"
    p.write_text(text.replace(old, new), encoding="utf-8")


edit("shop/catalog.py", "    def products(self):\n",
     "    def has(self, sku):\n"
     '        """True if we sell this SKU."""\n'
     "        return sku in self._products\n\n"
     "    def products(self):\n")
edit("shop/orders.py", "        customer = self.customers.get(customer_id)\n",
     "        for sku, quantity in items:\n"
     "            if quantity < 1:\n"
     '                raise ValueError(f"quantity must be at least 1, got {quantity} for {sku!r}")\n'
     "            if not self.catalog.has(sku):\n"
     '                raise ValueError(f"unknown SKU {sku!r}: we do not sell it")\n'
     "        customer = self.customers.get(customer_id)\n")
Path("tests/test_validation.py").write_text('''import unittest
from datetime import date
from decimal import Decimal

from shop.catalog import Catalog, Product
from shop.customers import Customer, CustomerRegistry
from shop.orders import OrderBook


class ValidationTest(unittest.TestCase):
    def setUp(self):
        catalog = Catalog()
        catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), stock=10))
        customers = CustomerRegistry()
        customers.add(Customer("c1", "Ann"))
        self.book = OrderBook(catalog, customers)

    def test_zero_quantity_is_refused(self):
        with self.assertRaisesRegex(ValueError, "quantity"):
            self.book.place("c1", [("TEA-1", 0)], date(2026, 12, 1))

    def test_negative_quantity_is_refused(self):
        with self.assertRaisesRegex(ValueError, "quantity"):
            self.book.place("c1", [("TEA-1", -2)], date(2026, 12, 1))

    def test_unknown_sku_is_refused(self):
        with self.assertRaisesRegex(ValueError, "unknown SKU"):
            self.book.place("c1", [("NOPE-9", 1)], date(2026, 12, 1))

    def test_refused_order_stores_nothing(self):
        with self.assertRaises(ValueError):
            self.book.place("c1", [("TEA-1", 0)], date(2026, 12, 1))
        self.assertEqual((self.book.orders, self.book.catalog.get("TEA-1").stock), ([], 10))


if __name__ == "__main__":
    unittest.main()
''', encoding="utf-8")
