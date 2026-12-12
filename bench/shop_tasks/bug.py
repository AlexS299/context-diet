"""shop-bug setup (runs in the work dir): orders.py works the tax out before the discount, so the discount never reaches the tax."""
from pathlib import Path

FIXED = "        breakdown = pricing.price_order(subtotal, customer.discount_rate())\n"
PLANTED = ("        tax = pricing.tax_amount(subtotal)\n"
           "        discount = pricing.discount_amount(subtotal, customer.discount_rate())\n"
           "        breakdown = pricing.Breakdown(subtotal, discount, tax, subtotal - discount + tax)\n")

path = Path("shop/orders.py")
text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
assert FIXED in text, "orders.py changed: update shop_tasks/bug.py"
path.write_text(text.replace(FIXED, PLANTED), encoding="utf-8")
