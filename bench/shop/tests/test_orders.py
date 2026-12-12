import unittest
from datetime import date
from decimal import Decimal

from shop.catalog import Catalog, Product
from shop.customers import Customer, CustomerRegistry
from shop.orders import OrderBook


class OrdersTest(unittest.TestCase):
    def setUp(self):
        catalog = Catalog()
        catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), stock=10))
        catalog.add(Product("CUP-1", "Mug", Decimal("7.00"), stock=2))
        customers = CustomerRegistry()
        customers.add(Customer("c1", "Ann"))
        self.book = OrderBook(catalog, customers)

    def test_place_prices_and_stores_the_order(self):
        order = self.book.place("c1", [("TEA-1", 2), ("CUP-1", 1)], date(2026, 12, 1))
        self.assertEqual(order.subtotal, Decimal("16.00"))
        self.assertEqual(order.discount, Decimal("0.00"))
        self.assertEqual(order.tax, Decimal("1.60"))
        self.assertEqual(order.total, Decimal("17.60"))
        self.assertEqual(self.book.orders, [order])

    def test_place_takes_the_stock(self):
        self.book.place("c1", [("CUP-1", 2)], date(2026, 12, 1))
        self.assertEqual(self.book.catalog.get("CUP-1").stock, 0)

    def test_order_ids_count_up(self):
        first = self.book.place("c1", [("TEA-1", 1)], date(2026, 12, 1))
        second = self.book.place("c1", [("TEA-1", 1)], date(2026, 12, 2))
        self.assertEqual((first.order_id, second.order_id), (1, 2))

    def test_unknown_customer_is_refused(self):
        with self.assertRaises(KeyError):
            self.book.place("nobody", [("TEA-1", 1)], date(2026, 12, 1))
        self.assertEqual(self.book.orders, [])

    def test_order_lines_keep_the_unit_price(self):
        order = self.book.place("c1", [("TEA-1", 3)], date(2026, 12, 1))
        self.assertEqual(order.lines[0].amount, Decimal("13.50"))


if __name__ == "__main__":
    unittest.main()
