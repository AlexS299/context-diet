import unittest
from datetime import date
from decimal import Decimal

from shop import reports
from shop.catalog import Catalog, Product
from shop.customers import Customer, CustomerRegistry
from shop.orders import OrderBook


class ReportsTest(unittest.TestCase):
    def setUp(self):
        catalog = Catalog()
        catalog.add(Product("TEA-1", "Green tea", Decimal("4.50"), stock=100))
        catalog.add(Product("CUP-1", "Mug", Decimal("7.00"), stock=100))
        customers = CustomerRegistry()
        customers.add(Customer("c1", "Ann"))
        customers.add(Customer("c2", "Bo"))
        self.book = OrderBook(catalog, customers)
        self.book.place("c1", [("TEA-1", 2)], date(2026, 11, 30))
        self.book.place("c1", [("TEA-1", 1), ("CUP-1", 1)], date(2026, 12, 2))
        self.book.place("c2", [("CUP-1", 3)], date(2026, 12, 9))

    def test_monthly_sales_counts_only_that_month(self):
        report = reports.monthly_sales(self.book.orders, 2026, 12)
        self.assertEqual(report["orders"], 2)
        self.assertEqual(report["subtotal"], Decimal("32.50"))
        self.assertEqual(report["total"], Decimal("35.75"))

    def test_monthly_sales_of_an_empty_month_is_zero(self):
        report = reports.monthly_sales(self.book.orders, 2027, 1)
        self.assertEqual((report["orders"], report["total"]), (0, Decimal("0")))

    def test_revenue_by_customer_of_no_orders_is_empty(self):
        self.assertEqual(reports.revenue_by_customer([]), {})

    def test_top_products_most_units_first(self):
        self.assertEqual(reports.top_products(self.book.orders), [("CUP-1", 4), ("TEA-1", 3)])

    def test_revenue_by_customer(self):
        self.assertEqual(reports.revenue_by_customer(self.book.orders),
                         {"c1": Decimal("22.55"), "c2": Decimal("23.10")})


if __name__ == "__main__":
    unittest.main()
