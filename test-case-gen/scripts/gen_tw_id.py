#!/usr/bin/env python3
"""Generate synthetic Taiwan national ID numbers (身分證字號) with valid or invalid checksums.

Usage:
  python3 gen_tw_id.py [count] [--invalid] [--seed N] [--check ID ...]

Examples:
  python3 gen_tw_id.py 5             # 5 valid IDs
  python3 gen_tw_id.py 2 --invalid   # 2 IDs with a wrong check digit
  python3 gen_tw_id.py --check A123456789
"""
import argparse
import random
import sys

# Letter -> two-digit code (official mapping)
LETTER_CODES = {
    "A": 10, "B": 11, "C": 12, "D": 13, "E": 14, "F": 15, "G": 16, "H": 17, "I": 34, "J": 18,
    "K": 19, "L": 20, "M": 21, "N": 22, "O": 35, "P": 23, "Q": 24, "R": 25, "S": 26, "T": 27,
    "U": 28, "V": 29, "W": 32, "X": 30, "Y": 31, "Z": 33,
}
WEIGHTS = [1, 9, 8, 7, 6, 5, 4, 3, 2, 1]  # for the 2 letter digits + first 8 digits


def check_digit(first9: str) -> int:
    code = LETTER_CODES[first9[0]]
    digits = [code // 10, code % 10] + [int(c) for c in first9[1:]]
    total = sum(d * w for d, w in zip(digits, WEIGHTS[:10]))
    return (10 - total % 10) % 10


def is_valid(nid: str) -> bool:
    nid = nid.strip().upper()
    if len(nid) != 10 or nid[0] not in LETTER_CODES or nid[1] not in "12" or not nid[1:].isdigit():
        return False
    return check_digit(nid[:9]) == int(nid[9])


def generate(rng: random.Random, valid: bool = True) -> str:
    first9 = rng.choice(list(LETTER_CODES)) + rng.choice("12") + "".join(rng.choice("0123456789") for _ in range(7))
    cd = check_digit(first9)
    if not valid:
        cd = (cd + rng.randint(1, 9)) % 10
    return first9 + str(cd)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("count", nargs="?", type=int, default=1)
    p.add_argument("--invalid", action="store_true", help="generate IDs with a wrong check digit")
    p.add_argument("--seed", type=int, help="random seed for reproducible output")
    p.add_argument("--check", nargs="+", metavar="ID", help="validate the given IDs instead")
    a = p.parse_args()

    if a.check:
        ok = True
        for nid in a.check:
            v = is_valid(nid)
            ok &= v
            print(f"{nid}\t{'valid' if v else 'INVALID'}")
        return 0 if ok else 1

    rng = random.Random(a.seed)
    seen = set()
    while len(seen) < a.count:
        nid = generate(rng, valid=not a.invalid)
        if nid not in seen:
            seen.add(nid)
            print(nid)
    return 0


if __name__ == "__main__":
    sys.exit(main())
