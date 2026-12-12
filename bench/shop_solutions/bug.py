"""Reference fix for shop-bug (runs in the work dir): price the order with pricing.price_order again."""
from pathlib import Path

FIXED = "        breakdown = pricing.price_order(subtotal, customer.discount_rate())\n"
PLANTED = ("        tax = pricing.tax_amount(subtotal)\n"
           "        discount = pricing.discount_amount(subtotal, customer.discount_rate())\n"
           "        breakdown = pricing.Breakdown(subtotal, discount, tax, subtotal - discount + tax)\n")

path = Path("shop/orders.py")
text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
assert PLANTED in text, "planted block not found"
path.write_text(text.replace(PLANTED, FIXED), encoding="utf-8")
