#!/usr/bin/env python3.13
"""Per-opponent unrated results for one or more bot versions.

The ladder report answers "is this version better"; this answers "against
whom", which is what says whether a change helped the games it was aimed at.
Only cohort opponents are counted, so a stray challenge cannot move the total.

    python3.13 automation/cohort_report.py 40 44 45 46
    python3.13 automation/cohort_report.py            # every version seen
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

OWN = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"
ROOT = Path(__file__).resolve().parent.parent


def cohort_names() -> set[str]:
    names = set()
    for line in (ROOT / "automation" / "cohort.txt").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            names.add(parts[1].replace("_", " "))
    return names


def main() -> None:
    wanted = [int(a) for a in sys.argv[1:]]
    names = cohort_names()
    result = subprocess.run(
        ["fcode", "match", "list", "--mine", "--limit", "100", "--json"],
        capture_output=True,
        text=True,
    )
    try:
        matches = json.loads(result.stdout).get("matches", [])
    except Exception:
        print("could not read match list")
        return

    table: dict[int, dict[str, tuple[int, int]]] = {}
    for match in matches:
        if match.get("triggeredBy") != "unrated" or match.get("status") != "complete":
            continue
        ours_a = match.get("teamAId") == OWN
        version = match.get("teamAVersion") if ours_a else match.get("teamBVersion")
        opponent = match.get("teamBName") if ours_a else match.get("teamAName")
        if opponent not in names or version is None:
            continue
        us = match.get("scoreA") if ours_a else match.get("scoreB")
        them = match.get("scoreB") if ours_a else match.get("scoreA")
        if us is None:
            continue
        table.setdefault(version, {})[opponent] = (us, them)

    versions = wanted or sorted(table)
    versions = [v for v in versions if v in table]
    if not versions:
        print("no cohort results for those versions")
        return

    width = max(len(n) for n in names) + 2
    print(f"{'opponent':{width}s}" + "".join(f"v{v:<7d}" for v in versions))
    totals = {v: [0, 0] for v in versions}
    for name in sorted(names):
        row = f"{name:{width}s}"
        for version in versions:
            score = table[version].get(name)
            if score:
                row += f"{score[0]}-{score[1]:<6}"
                totals[version][0] += score[0]
                totals[version][1] += score[1]
            else:
                row += "  -     "
        print(row)
    print(f"{'TOTAL':{width}s}" + "".join(f"{totals[v][0]}-{totals[v][1]:<6}" for v in versions))
    for version in versions:
        won, lost = totals[version]
        played = won + lost
        share = 100 * won / played if played else 0
        print(f"  v{version}: {won}-{lost} = {share:.0f}%  ({played // 5} opponents)")


if __name__ == "__main__":
    main()
