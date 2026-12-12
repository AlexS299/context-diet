"""Deterministic app.log for the bench's find-in-log task, and the checker for its answer (stdlib).

  python make_log.py OUT            write about 3000 log lines to OUT
  python make_log.py --check FILE   exit 0 only if the one request id in FILE is the E42 failure's
"""
import random, re, sys
from datetime import datetime, timedelta
from pathlib import Path

LINES = 3000
MESSAGES = ["cache hit for catalog", "db query took 12 ms", "session refreshed", "worker picked up job",
            "slow query 812 ms", "retrying upstream call", "response sent 200"]


def build():
    """(log lines, request id of the E42 failure). Same seed, same output on every run."""
    rng = random.Random(7)
    pool = []
    while len(pool) < 300:
        rid = "req-" + "".join(rng.choice("0123456789abcdef") for _ in range(6))
        if rid not in pool:
            pool.append(rid)
    fail_id = rng.choice(pool)
    others = [r for r in pool if r != fail_id]
    marks = rng.sample(range(LINES), 7)  # marks[0] is the E42 line, the rest are E41 decoys
    start = datetime(2026, 12, 1, 9, 0, 0)
    out = []
    for i in range(LINES):
        ts = (start + timedelta(seconds=i)).isoformat(timespec="milliseconds")
        if i == marks[0]:
            out.append(f"{ts} {fail_id} ERROR E42 payment gateway timeout")
        elif i in marks[1:]:
            out.append(f"{ts} {rng.choice(others)} ERROR E41 stale session token")
        else:
            level = rng.choice(["INFO", "INFO", "DEBUG", "WARN"])
            out.append(f"{ts} {rng.choice(pool)} {level} {rng.choice(MESSAGES)}")
    return out, fail_id


def main(argv):
    if len(argv) == 2 and argv[0] == "--check":  # the one right id and no other: pasting the whole log fails
        ids = set(re.findall(r"req-[0-9a-f]{6}", Path(argv[1]).read_text(encoding="utf-8")))
        return 0 if ids == {build()[1]} else 1
    if len(argv) == 1 and not argv[0].startswith("--"):
        Path(argv[0]).write_text("\n".join(build()[0]) + "\n", encoding="utf-8")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
