#!/usr/bin/env python3.13
"""Per-version ranked results straight from the platform match history.

Replaces the ad-hoc ``fcode match list --json | python3 -c ...`` pipelines that
were retyped for every question this session. The ladder record carries the
submission version on each match, so version comparisons need no local
bookkeeping and no collector.

Two important measurement rules are baked in:

* the top-five cohort is **saturated** -- those teams are rated 1900-2070
  against our ~1550, so a 400-point gap predicts roughly 5% whatever we change.
  Use ``--band`` to compare in the range that can actually separate versions;
* unrated matches always use whichever submission was *active*, so a version
  column is only meaningful for matches played while it was live.

    python3.13 automation/ranked_report.py                  # all versions, all bands
    python3.13 automation/ranked_report.py --versions 32 34 35
    python3.13 automation/ranked_report.py --opponents      # per-opponent grid
"""

from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys

OUR_TEAM_ID = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"
BANDS = (
    ("top5 1900+", 1900, 10_000),
    ("6-10 1750-1900", 1750, 1900),
    ("mid 1600-1750", 1600, 1750),
    ("low <1600", 0, 1600),
)


def fetch(limit: int = 100) -> list[dict]:
    result = subprocess.run(
        ["fcode", "match", "list", "--mine", "--limit", str(limit), "--json"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        sys.exit(f"fcode match list failed: {result.stderr.strip()}")
    payload = json.loads(result.stdout)
    return payload["matches"] if isinstance(payload, dict) else payload


def rows(matches: list[dict]):
    for match in matches:
        if match.get("status") != "complete":
            continue
        ours_is_a = match.get("teamAId") == OUR_TEAM_ID
        version = match["teamAVersion"] if ours_is_a else match["teamBVersion"]
        won, lost = (
            (match["scoreA"], match["scoreB"])
            if ours_is_a
            else (match["scoreB"], match["scoreA"])
        )
        if won is None or lost is None or version is None:
            continue
        yield {
            "version": version,
            "kind": match.get("triggeredBy"),
            "opponent": (match["teamBName"] if ours_is_a else match["teamAName"]),
            "rating": int(
                (match["teamBRating"] if ours_is_a else match["teamARating"]) or 0
            ),
            "won": won,
            "lost": lost,
            "elo": (match["eloDeltaA"] if ours_is_a else match["eloDeltaB"]) or 0.0,
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--versions", nargs="*", type=int)
    parser.add_argument("--opponents", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    arguments = parser.parse_args()

    data = list(rows(fetch(arguments.limit)))
    if arguments.versions:
        data = [row for row in data if row["version"] in arguments.versions]
    if not data:
        sys.exit("no completed matches found")
    versions = sorted({row["version"] for row in data})

    if arguments.opponents:
        grid: dict = collections.defaultdict(
            lambda: collections.defaultdict(lambda: [0, 0])
        )
        rating: dict[str, int] = {}
        for row in data:
            grid[row["opponent"]][row["version"]][0] += row["won"]
            grid[row["opponent"]][row["version"]][1] += row["lost"]
            rating[row["opponent"]] = row["rating"]
        print(f"{'opponent':26s}{'rating':>7s}  " + "".join(f"v{v:<7d}" for v in versions))
        for opponent in sorted(grid, key=lambda name: -rating[name]):
            cells = ""
            for version in versions:
                won, lost = grid[opponent][version]
                cells += (f"{won}-{lost}".ljust(8) if won + lost else "  -     ")
            print(f"{opponent[:26]:26s}{rating[opponent]:7d}  {cells}")
        return

    print("game win rate by opponent strength band\n")
    print(f"{'ver':6s}" + "".join(f"{name:>18s}" for name, _, _ in BANDS) + f"{'ladder elo':>12s}")
    for version in versions:
        cells = ""
        for _, low, high in BANDS:
            won = sum(r["won"] for r in data if r["version"] == version and low <= r["rating"] < high)
            lost = sum(r["lost"] for r in data if r["version"] == version and low <= r["rating"] < high)
            cells += (
                f"{won}-{lost} ({100 * won / (won + lost):.0f}%)".rjust(18)
                if won + lost
                else "-".rjust(18)
            )
        elo = sum(r["elo"] for r in data if r["version"] == version and r["kind"] == "ladder")
        print(f"v{str(version):<5s}{cells}{elo:+12.1f}")
    print("\nOnly ranked games decide strength; the local mirror is retired as a")
    print("signal (see IMPROVEMENT_ANALYSIS.md section 7).")


if __name__ == "__main__":
    main()
