"""Hidden check for shop-question: answer.txt names the discount module and the tax module, and gives 99.00.
A pasted file or a long answer fails."""
import re
import sys
from pathlib import Path

path = Path("answer.txt")
if not path.is_file():
    print("no answer.txt")
    sys.exit(1)
text = path.read_text(encoding="utf-8")
low = text.lower()
problems = []
if len(text) > 800:
    problems.append("answer is too long (looks like a pasted file)")
if re.search(r"^\s*(def|class|import|from|return)\s", text, re.M):  # code lines, not prose like "return 99"
    problems.append("answer contains code")
for term in ("customers", "pricing"):
    if term not in low:
        problems.append(f"answer does not name {term}")
if not re.search(r"(?<![\d.])99(?:\.0{1,2})?(?!\d|\.\d)", text):
    problems.append("answer does not give the 99.00 total")
if problems:
    print("; ".join(problems))
    sys.exit(1)
print("ok: right modules and total")
sys.exit(0)
