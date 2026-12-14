"""Publish guard: compare the new catalog with the one in a given file.

Usage: guard.py <old catalog.json.gz>   -> exit 1 (and a message) if the new dist/catalog.json.gz
lost more than 5% of its packages, or if it has no packages at all.
"""
import gzip, sys
from common import *

MAX_LOSS = 0.05


def count(path):
    p = Path(path)
    if not p.exists():
        return 0
    return len(json.loads(gzip.decompress(p.read_bytes())).get("packages", {}))


def lost_too_much(old_n, new_n, limit=MAX_LOSS):
    return new_n == 0 and old_n > 0 or (old_n > 0 and (old_n - new_n) / old_n > limit)


def main():
    old_n, new_n = count(sys.argv[1]), count(ROOT / "dist" / "catalog.json.gz")
    print(f"packages: {old_n} -> {new_n}")
    if lost_too_much(old_n, new_n):
        print(f"GUARD: the new catalog lost {old_n - new_n} packages (more than {MAX_LOSS:.0%}); not publishing dist/")
        sys.exit(1)


if __name__ == "__main__":
    main()
