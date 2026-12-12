"""Prices, discounts and sales tax. Money is Decimal, rounded to cents half up, the way receipts show it."""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

TAX_RATE = Decimal("0.10")
CENT = Decimal("0.01")


def money(amount):
    """Round an amount to cents."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def discount_amount(subtotal, rate):
    """Money taken off a subtotal. rate is a fraction: Decimal("0.10") takes 10 percent."""
    return money(subtotal * rate)


def tax_amount(taxable, rate=TAX_RATE):
    """Sales tax on an amount that is already net of any discount."""
    return money(taxable * rate)


@dataclass(frozen=True)
class Breakdown:
    """The receipt lines for one order: goods, discount, tax and what the customer pays."""

    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal


def price_order(subtotal, discount_rate):
    """Discount first, then tax on what is left. Tax is never charged on the discount itself."""
    discount = discount_amount(subtotal, discount_rate)
    tax = tax_amount(subtotal - discount)
    return Breakdown(subtotal, discount, tax, subtotal - discount + tax)
