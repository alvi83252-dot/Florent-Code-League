#!/usr/bin/env python3
"""Compare two versions on matches played *after* a cutoff.

`version_compare` pools a version's whole history, which is wrong whenever the
opponents have moved.  They do: v40 scored 11-24 against five teams on 8 August
and 4-26 against the same five teams a day later without a line of it changing.
Only games played inside the same short window are comparable, so this filters
on `createdAt` and refuses to mix eras.

    python3 automation/fresh_h2h.py 40 46 --since 2026-08-09T00:35:00Z
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import defaultdict
from math import comb

TEAM = "Powerpuff Girls"


def pull(pages: int = 3) -> list[dict]:
    out: list[dict] = []
    cursor: str | None = None
    for _ in range(pages):
        command = ["fcode", "match", "list", "--mine", "--type", "unrated",
                   "--json", "--limit", "100"]
        if cursor:
            command += ["--cursor", cursor]
        page = json.loads(subprocess.run(command, capture_output=True, text=True).stdout)
        out += page["matches"]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    return out


def fisher(a: int, b: int, c: int, d: int) -> float:
    total, row, col = a + b + c + d, a + b, a + c
    if not total:
        return 1.0

    def probability(x: int) -> float:
        return comb(row, x) * comb(total - row, col - x) / comb(total, col)

    observed = probability(a)
    low, high = max(0, col - (total - row)), min(row, col)
    return sum(probability(x) for x in range(low, high + 1)
               if probability(x) <= observed + 1e-12)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("left", type=int)
    parser.add_argument("right", type=int)
    parser.add_argument("--since", required=True, help="ISO timestamp, e.g. 2026-08-09T00:35:00Z")
    arguments = parser.parse_args()

    per = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    matches = defaultdict(int)
    for match in pull():
        if match["status"] != "complete" or match["createdAt"] < arguments.since:
            continue
        if match["teamAName"] == TEAM:
            version, us, them, opponent = (
                match["teamAVersion"], match["scoreA"], match["scoreB"], match["teamBName"])
        elif match["teamBName"] == TEAM:
            version, us, them, opponent = (
                match["teamBVersion"], match["scoreB"], match["scoreA"], match["teamAName"])
        else:
            continue
        slot = per[version][opponent]
        slot[0] += us
        slot[1] += them
        matches[version] += 1

    left, right = arguments.left, arguments.right
    shared = sorted(set(per[left]) & set(per[right]))
    if not shared:
        print(f"no shared opponent since {arguments.since} "
              f"(v{left}: {matches[left]} matches, v{right}: {matches[right]})")
        return 1

    print(f"games since {arguments.since}\n")
    print(f"{'opponent':<26}{'v'+str(left):>12}{'v'+str(right):>12}")
    for opponent in shared:
        a, b = per[left][opponent], per[right][opponent]
        winner = "  =" if a[0] == b[0] else (f"  v{left}" if a[0] > b[0] else f"  v{right}")
        print(f"{opponent[:25]:<26}{a[0]}/{a[0]+a[1]:<11}{b[0]}/{b[0]+b[1]:<11}{winner}")

    totals = {}
    for version in (left, right):
        won = sum(per[version][o][0] for o in shared)
        lost = sum(per[version][o][1] for o in shared)
        totals[version] = (won, lost)
        print(f"\nv{version}: {won}-{lost} = {won / (won + lost):.1%} "
              f"({matches[version]} matches)")
    (aw, al), (bw, bl) = totals[left], totals[right]
    print(f"two-sided Fisher p = {fisher(aw, al, bw, bl):.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
