"""Reference for shop-rename (runs in the work dir): sku becomes product_code in shop/ and tests/."""
import re
from pathlib import Path

for path in [*Path("shop").glob("*.py"), *Path("tests").glob("*.py")]:
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r"(?<![A-Za-z])sku(?![A-Za-z])", "product_code", text), encoding="utf-8")
