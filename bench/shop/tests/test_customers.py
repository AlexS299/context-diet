import unittest
from decimal import Decimal

from shop.customers import Customer, CustomerRegistry


class CustomersTest(unittest.TestCase):
    def test_tier_sets_the_discount_rate(self):
        self.assertEqual(Customer("c1", "Ann", "gold").discount_rate(), Decimal("0.10"))
        self.assertEqual(Customer("c2", "Bo").discount_rate(), Decimal("0"))

    def test_registry_returns_the_customer_added(self):
        registry = CustomerRegistry()
        ann = Customer("c1", "Ann")
        registry.add(ann)
        self.assertIs(registry.get("c1"), ann)

    def test_duplicate_customer_id_is_refused(self):
        registry = CustomerRegistry()
        registry.add(Customer("c1", "Ann"))
        with self.assertRaises(ValueError):
            registry.add(Customer("c1", "Bo"))

    def test_unknown_customer_raises_key_error(self):
        with self.assertRaises(KeyError):
            CustomerRegistry().get("c9")


if __name__ == "__main__":
    unittest.main()
