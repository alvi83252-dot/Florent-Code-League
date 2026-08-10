#!/usr/bin/env python3
"""Compare two submission versions on the opponents they both faced.

``cohort_report`` lists what each version scored; this answers whether the
difference means anything.  It restricts both versions to their shared
opponents -- a pooled win rate across differently composed cohorts compares
opponent lists as much as bots, which is how a v46 unrated record read as
30.6% when its cohort-only record was 16.7% -- and reports a two-sided Fisher
exact test on the game counts.

    python3 automation/version_compare.py 46 48
"""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import defaultdict
from math import comb

TEAM = "Powerpuff Girls"


def pull(pages: int = 6) -> list[dict]:
    out: list[dict] = []
    cursor: str | None = None
    for _ in range(pages):
        command = ["fcode", "match", "list", "--mine", "--json", "--limit", "100"]
        if cursor:
            command += ["--cursor", cursor]
        page = json.loads(subprocess.run(command, capture_output=True, text=True).stdout)
        out += page["matches"]
        cursor = page.get("next_cursor")
        if not cursor:
            break
    return out


def rows(matches: list[dict]) -> list[dict]:
    result = []
    for match in matches:
        if match["status"] != "complete":
            continue
        if match["teamAName"] == TEAM:
            version, us, them, opponent = (
                match["teamAVersion"], match["scoreA"], match["scoreB"], match["teamBName"],
            )
        elif match["teamBName"] == TEAM:
            version, us, them, opponent = (
                match["teamBVersion"], match["scoreB"], match["scoreA"], match["teamAName"],
            )
        else:
            continue
        if version is None:
            continue
        result.append(
            {
                "version": version,
                "rated": match["triggeredBy"] == "ladder",
                "us": us,
                "them": them,
                "opponent": opponent,
            }
        )
    return result


def fisher(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact on a 2x2 of game counts."""

    total, row, col = a + b + c + d, a + b, a + c
    if not total:
        return 1.0

    def probability(x: int) -> float:
        return comb(row, x) * comb(total - row, col - x) / comb(total, col)

    observed = probability(a)
    low, high = max(0, col - (total - row)), min(row, col)
    return sum(
        probability(x) for x in range(low, high + 1) if probability(x) <= observed + 1e-12
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=int)
    parser.add_argument("candidate", type=int)
    parser.add_argument("--rated", action="store_true", help="compare ladder games instead")
    arguments = parser.parse_args()

    data = [r for r in rows(pull()) if r["rated"] == arguments.rated]
    per = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for row in data:
        slot = per[row["version"]][row["opponent"]]
        slot[0] += row["us"]
        slot[1] += row["them"]

    base, cand = arguments.baseline, arguments.candidate
    shared = sorted(set(per[base]) & set(per[cand]))
    if not shared:
        print(f"no opponent faced by both v{base} and v{cand}")
        return 1

    print(f"{'opponent':<26}{'v'+str(base):>10}{'v'+str(cand):>10}")
    for opponent in shared:
        a, b = per[base][opponent], per[cand][opponent]
        mark = ""
        if b[0] > a[0]:
            mark = "  +"
        elif b[0] < a[0]:
            mark = "  -"
        print(f"{opponent[:25]:<26}{a[0]}/{a[0]+a[1]:<9}{b[0]}/{b[0]+b[1]:<9}{mark}")

    totals = {}
    for version in (base, cand):
        won = sum(per[version][o][0] for o in shared)
        lost = sum(per[version][o][1] for o in shared)
        totals[version] = (won, lost)
        print(f"v{version}: {won}-{lost} = {won / (won + lost):.1%} over {len(shared)} opponents")
    (aw, al), (bw, bl) = totals[base], totals[cand]
    print(f"two-sided Fisher p = {fisher(aw, al, bw, bl):.4f}")

    only = sorted(set(per[cand]) - set(per[base]))
    if only:
        extra = ", ".join(f"{o} {per[cand][o][0]}/{sum(per[cand][o])}" for o in only)
        print(f"v{cand} also played (no v{base} baseline, excluded above): {extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
