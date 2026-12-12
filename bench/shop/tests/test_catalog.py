import unittest
from decimal import Decimal

from shop.catalog import Catalog, Product


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog()
        self.catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), stock=10))
        self.catalog.add(Product("CUP-1", "Mug", Decimal("7.00"), stock=2))

    def test_get_returns_the_product(self):
        self.assertEqual(self.catalog.get("TEA-1").name, "Green tea")

    def test_duplicate_sku_is_refused(self):
        with self.assertRaises(ValueError):
            self.catalog.add(Product("TEA-1", "Other tea", Decimal("1.00"), stock=1))

    def test_take_stock_reduces_stock(self):
        self.catalog.take_stock([("TEA-1", 4)])
        self.assertEqual(self.catalog.get("TEA-1").stock, 6)

    def test_take_stock_is_all_or_nothing(self):
        with self.assertRaises(ValueError):
            self.catalog.take_stock([("TEA-1", 3), ("CUP-1", 5)])
        self.assertEqual(self.catalog.get("TEA-1").stock, 10)

    def test_take_stock_counts_a_repeated_sku_together(self):
        with self.assertRaises(ValueError):
            self.catalog.take_stock([("CUP-1", 1), ("CUP-1", 2)])

    def test_take_stock_of_a_known_sku_leaves_others_alone(self):
        self.catalog.take_stock([("CUP-1", 1)])
        self.assertEqual(self.catalog.get("TEA-1").stock, 10)

    def test_products_keep_the_order_they_were_added(self):
        self.assertEqual([p.sku for p in self.catalog.products()], ["TEA-1", "CUP-1"])

    def test_unknown_sku_raises_key_error(self):
        with self.assertRaises(KeyError):
            self.catalog.get("NOPE-9")


if __name__ == "__main__":
    unittest.main()
