import unittest
from decimal import Decimal

from shop import pricing


class PricingTest(unittest.TestCase):
    def test_money_rounds_half_up_to_cents(self):
        self.assertEqual(pricing.money(Decimal("1.005")), Decimal("1.01"))

    def test_discount_amount(self):
        self.assertEqual(pricing.discount_amount(Decimal("80.00"), Decimal("0.05")), Decimal("4.00"))

    def test_discount_amount_of_a_zero_rate_is_zero(self):
        self.assertEqual(pricing.discount_amount(Decimal("80.00"), Decimal("0")), Decimal("0.00"))

    def test_tax_amount_uses_the_default_rate(self):
        self.assertEqual(pricing.tax_amount(Decimal("50.00")), Decimal("5.00"))

    def test_price_order_without_discount(self):
        b = pricing.price_order(Decimal("100.00"), Decimal("0"))
        self.assertEqual((b.discount, b.tax, b.total), (Decimal("0.00"), Decimal("10.00"), Decimal("110.00")))

    def test_price_order_takes_the_discount_before_tax(self):
        b = pricing.price_order(Decimal("100.00"), Decimal("0.10"))
        self.assertEqual((b.discount, b.tax, b.total), (Decimal("10.00"), Decimal("9.00"), Decimal("99.00")))

    def test_price_order_silver_rounds_the_tax_to_cents(self):
        b = pricing.price_order(Decimal("33.33"), Decimal("0.05"))
        self.assertEqual((b.discount, b.tax, b.total), (Decimal("1.67"), Decimal("3.17"), Decimal("34.83")))


if __name__ == "__main__":
    unittest.main()
