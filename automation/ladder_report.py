#!/usr/bin/env python3.13
"""Rating performance per bot version, from the automatic ladder.

This is the deciding measurement for the project, and the reason is sample
size. The unrated benchmark against a five-opponent cohort is 25 games, which
cannot separate a 12% bot from a 20% bot (a two-sided Fisher test on 3-22
against 5-20 gives p around 0.7). Every version from v33 to v37 scored 10-15%
on that cohort while v32 scored 20%, and none of those differences is real
evidence.

The ladder plays continuously, for free, against opponents near our own rating,
and reports an Elo delta per match. Elo per match over fifty-odd matches is
therefore both better powered and closer to the thing we actually care about.

    python3.13 automation/ladder_report.py
    python3.13 automation/ladder_report.py --pages 6   # deeper history
"""

from __future__ import annotations

import argparse
import collections
import json
import statistics
import subprocess
import time

OWN_TEAM_ID = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"


def pull(pages: int) -> list[dict]:
    matches: dict[str, dict] = {}
    cursor: str | None = None
    for _ in range(pages):
        command = ["fcode", "match", "list", "--mine", "--limit", "100", "--json"]
        if cursor:
            command += ["--cursor", cursor]
        result = subprocess.run(command, capture_output=True, text=True)
        try:
            payload = json.loads(result.stdout)
        except Exception:
            break
        rows = payload.get("matches", [])
        if not rows:
            break
        for match in rows:
            matches.setdefault(match["id"], match)
        cursor = payload.get("nextCursor") or payload.get("cursor")
        if not cursor:
            break
        time.sleep(0.3)
    return list(matches.values())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=4)
    parser.add_argument("--kind", choices=["ladder", "unrated", "both"], default="both")
    arguments = parser.parse_args()

    matches = pull(arguments.pages)
    kinds = ("ladder", "unrated") if arguments.kind == "both" else (arguments.kind,)

    for kind in kinds:
        buckets: dict[int, dict] = collections.defaultdict(
            lambda: {"gw": 0, "gl": 0, "mw": 0, "ml": 0, "elo": 0.0, "n": 0, "opp": []}
        )
        for match in matches:
            if match.get("status") != "complete" or match.get("triggeredBy") != kind:
                continue
            ours_is_a = match["teamAId"] == OWN_TEAM_ID
            version = match["teamAVersion"] if ours_is_a else match["teamBVersion"]
            won, lost = (
                (match["scoreA"], match["scoreB"])
                if ours_is_a
                else (match["scoreB"], match["scoreA"])
            )
            if won is None or version is None:
                continue
            bucket = buckets[version]
            bucket["gw"] += won
            bucket["gl"] += lost
            bucket["n"] += 1
            bucket["mw"] += won > lost
            bucket["ml"] += lost > won
            bucket["elo"] += (
                match["eloDeltaA"] if ours_is_a else match["eloDeltaB"]
            ) or 0.0
            bucket["opp"].append(
                (match["teamBRating"] if ours_is_a else match["teamARating"]) or 0
            )

        if not buckets:
            continue
        print(f"\n{kind.upper()}")
        print(
            f"{'ver':6s}{'matches':>9s}{'matchWL':>10s}{'games':>12s}"
            f"{'game%':>8s}{'elo':>10s}{'elo/match':>11s}{'medopp':>8s}"
        )
        for version in sorted(buckets):
            bucket = buckets[version]
            games = bucket["gw"] + bucket["gl"]
            if games == 0:
                continue
            match_wl = f"{bucket['mw']}-{bucket['ml']}"
            game_wl = f"{bucket['gw']}-{bucket['gl']}"
            per_match = bucket["elo"] / bucket["n"] if bucket["n"] else 0.0
            print(
                f"v{str(version):<5s}{bucket['n']:9d}{match_wl:>10s}{game_wl:>12s}"
                f"{100 * bucket['gw'] / games:7.1f}%{bucket['elo']:+10.1f}"
                f"{per_match:+11.2f}{statistics.median(bucket['opp']):8.0f}"
            )
        if kind == "ladder":
            print(
                "\nDecision rule: keep the active bot only if its elo/match is clearly\n"
                "above the incumbent's over a comparable number of matches. Fewer than\n"
                "about 30 matches is noise -- v33 and v36 each show a single 5-0 match."
            )


if __name__ == "__main__":
    main()
