"""Reference answer for shop-question (runs in the work dir): writes answer.txt."""
from pathlib import Path

Path("answer.txt").write_text(
    "customers.py decides the gold discount (10%). pricing.py adds the tax: it takes the discount off first, "
    "then charges 10% tax on the 90.00 left, so a gold member pays 99.00 for a 100.00 basket.\n",
    encoding="utf-8")
