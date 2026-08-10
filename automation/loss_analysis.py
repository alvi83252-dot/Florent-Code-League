#!/usr/bin/env python3.13
"""Why do we lose? A comparative post-mortem over every replay we hold.

The decisive method here is comparing our **wins against our losses**, not our
losses against the opponent. Both sides of a lost game differ in dozens of ways;
only the win/loss split isolates which of those differences actually decides the
result.

    python3.13 automation/loss_analysis.py real_matches/v35_ladder --side-file /tmp/v35ids.txt
    python3.13 automation/loss_analysis.py real_matches/v42 --side-file /tmp/v42ids.txt
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test_support"))

from replay_report import parse_replay  # noqa: E402

OWN = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"
UNITS = ("builder", "gunner", "sentinel", "launcher", "core")
WINDOWS = ((0, 50), (50, 100), (100, 150), (150, 200), (200, 300))


def load_sides(path: Path | None) -> dict[str, int]:
    sides: dict[str, int] = {}
    if path and path.is_file():
        for line in path.read_text().splitlines():
            parts = line.split()
            if len(parts) >= 2:
                sides[parts[0]] = int(parts[1])
    return sides


def summarise(report, team: int) -> dict:
    other = 1 - team
    timeline = report["timeline"]
    out: dict = {}
    out["won"] = report["winner"] == team
    out["turns"] = report["turns"]
    # How the game ended: our core dead, theirs dead, or neither.
    ours = report["core_hp_timeline"][team]
    theirs = report["core_hp_timeline"][other]
    out["our_core_final"] = ours[-1][1] if ours else 500
    out["their_core_final"] = theirs[-1][1] if theirs else 500
    out["collected"] = report["players"][team]["titanium_collected"]
    out["their_collected"] = report["players"][other]["titanium_collected"]
    for low, high in WINDOWS:
        window = [t for t in timeline if low <= t["turn"] < high]
        if len(window) < 2:
            continue
        span = window[-1]["turn"] - window[0]["turn"]
        if span <= 0:
            continue
        for key, index in (("us", team), ("them", other)):
            delta = (
                window[-1]["players"][index]["titanium_collected"]
                - window[0]["players"][index]["titanium_collected"]
            )
            out[f"income_{key}_{low}"] = delta / span
        out[f"units_us_{low}"] = statistics.median(
            [sum(t["counts"][team].get(k, 0) for k in UNITS) for t in window]
        )
        out[f"units_them_{low}"] = statistics.median(
            [sum(t["counts"][other].get(k, 0) for k in UNITS) for t in window]
        )
        out[f"harv_us_{low}"] = statistics.median(
            [t["counts"][team].get("harvester", 0) for t in window]
        )
        out[f"harv_them_{low}"] = statistics.median(
            [t["counts"][other].get("harvester", 0) for t in window]
        )
    for key, index in (("us", team), ("them", other)):
        for kind in ("conveyor", "harvester", "gunner", "builder", "barrier"):
            out[f"placed_{key}_{kind}"] = report["placements"][index].get(kind, 0)
            out[f"lost_{key}_{kind}"] = report["removals"][index].get(kind, 0)
    out["fires_us"] = report["fires"][team]
    out["fires_them"] = report["fires"][other]
    first_us = report["first_core_damage"][team]
    first_them = report["first_core_damage"][other]
    out["first_dmg_us"] = first_us if first_us is not None else 10**6
    out["first_dmg_them"] = first_them if first_them is not None else 10**6
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folders", nargs="+")
    parser.add_argument("--side-file", type=Path, default=None)
    parser.add_argument("--scratch", type=Path, default=None)
    arguments = parser.parse_args()

    sides = load_sides(arguments.side_file)
    meta: dict[str, dict] = {}
    if arguments.scratch:
        for path in arguments.scratch.glob("*.json"):
            try:
                data = json.loads(path.read_text())
            except Exception:
                continue
            rows = data.get("matches", data) if isinstance(data, dict) else data
            if isinstance(rows, list):
                for match in rows:
                    if isinstance(match, dict) and "id" in match:
                        meta.setdefault(match["id"], match)

    rows = []
    for folder in arguments.folders:
        for path in sorted(glob.glob(f"{folder}/*.replay26")):
            stem = Path(path).stem
            match_id = stem.split("_game_")[0]
            if match_id in sides:
                team = sides[match_id]
            elif match_id in meta:
                team = 0 if meta[match_id].get("teamAId") == OWN else 1
            else:
                continue
            rows.append(summarise(parse_replay(Path(path)), team))

    if not rows:
        print("no games resolved")
        return
    wins = [r for r in rows if r["won"]]
    losses = [r for r in rows if not r["won"]]
    print(f"{len(rows)} games: {len(wins)} won, {len(losses)} lost\n")

    print("=== HOW GAMES END ===")
    for label, group in (("WON", wins), ("LOST", losses)):
        if not group:
            continue
        core_killed = sum(1 for r in group if r["their_core_final"] <= 0)
        core_lost = sum(1 for r in group if r["our_core_final"] <= 0)
        print(
            f"  {label:5s} n={len(group):3d}  we destroyed their Core {core_killed:3d}"
            f"  our Core destroyed {core_lost:3d}"
            f"  neither {len(group)-core_killed-core_lost:3d}"
            f"  median length {statistics.median([r['turns'] for r in group]):.0f}"
        )

    def compare(title: str, key: str, fmt: str = "6.2f") -> None:
        w = [r[key] for r in wins if key in r]
        l = [r[key] for r in losses if key in r]
        if not w or not l:
            return
        mw, ml = statistics.median(w), statistics.median(l)
        gap = ""
        if ml not in (0,):
            ratio = mw / ml if ml else float("inf")
            if ratio >= 1.5 or ratio <= 0.67:
                gap = "   <-- large gap"
        print(f"  {title:34s} won {mw:{fmt}}   lost {ml:{fmt}}{gap}")

    print("\n=== INCOME PER TURN (connected harvesters x 2.5) ===")
    for low, _ in WINDOWS:
        compare(f"turns {low}-{low+50}: ours", f"income_us_{low}")
    print()
    for low, _ in WINDOWS:
        compare(f"turns {low}-{low+50}: theirs", f"income_them_{low}")

    print("\n=== CONCURRENT UNITS (drives the cost scale) ===")
    for low, _ in WINDOWS:
        compare(f"turns {low}-{low+50}: ours", f"units_us_{low}")

    print("\n=== HARVESTERS ALIVE ===")
    for low, _ in WINDOWS:
        compare(f"turns {low}-{low+50}: ours", f"harv_us_{low}")

    print("\n=== BUILD AND LOSS TOTALS ===")
    for kind in ("conveyor", "harvester", "gunner", "builder", "barrier"):
        compare(f"placed {kind}", f"placed_us_{kind}")
    for kind in ("conveyor", "harvester", "gunner"):
        compare(f"lost {kind}", f"lost_us_{kind}")

    print("\n=== COMBAT ===")
    compare("our turret shots", "fires_us")
    compare("their turret shots", "fires_them")
    compare("turn our Core first damaged", "first_dmg_us")
    compare("turn their Core first damaged", "first_dmg_them")
    compare("our titanium collected", "collected")
    compare("their titanium collected", "their_collected")


if __name__ == "__main__":
    main()
