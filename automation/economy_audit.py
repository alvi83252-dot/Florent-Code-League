#!/usr/bin/env python3.13
"""Measure the two statistics that decide Relay Siege games.

**Connection rate.** ``titanium_collected`` counts only harvested titanium --
an idle bot collects 0 over 400 turns while its held titanium rises 500 -> 1500,
so passive income is excluded. A connected harvester yields exactly 2.5/turn,
which makes ``collected per turn / 2.5`` a direct count of *connected*
harvesters rather than an estimate. Comparing that against harvesters alive
shows how much of the economy we own but are not delivering from.

**Rebuild rate.** For every destroyed conveyor, whether a replacement later
appeared on the same tile, and how long it took. Against the top five we
rebuild 9.3% after a median 52 turns; they rebuild 90.3% after 1. Since a
conveyor costs 3 titanium and destroying one costs three gunner shots at 4
ammo each -- 12 titanium, ammo being 1:1 -- rebuilding always wins the trade,
and this number says whether we are taking it.

    python3.13 automation/economy_audit.py real_matches/v35_ladder --side-file /tmp/v35ids.txt
    python3.13 automation/economy_audit.py <dir>            # infers side from match metadata
    python3.13 automation/economy_audit.py <dir> --side 0   # local games: we are team 0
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

OWN_TEAM_ID = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"
CONNECTED_YIELD = 2.5
WINDOWS = ((0, 50), (50, 100), (100, 150), (150, 200), (200, 300))


def load_sides(side_file: Path | None) -> dict[str, int]:
    if side_file is None or not side_file.is_file():
        return {}
    sides = {}
    for line in side_file.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            sides[parts[0]] = int(parts[1])
    return sides


def load_match_metadata(scratch: Path) -> dict[str, dict]:
    matches: dict[str, dict] = {}
    for path in scratch.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except Exception:
            continue
        rows = data.get("matches", data) if isinstance(data, dict) else data
        if not isinstance(rows, list):
            continue
        for match in rows:
            if isinstance(match, dict) and "id" in match:
                matches.setdefault(match["id"], match)
    return matches


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--side-file", type=Path, default=None)
    parser.add_argument("--side", type=int, default=None, help="fixed team index")
    parser.add_argument("--scratch", type=Path, default=None)
    parser.add_argument("--label", default=None)
    arguments = parser.parse_args()

    sides = load_sides(arguments.side_file)
    metadata = load_match_metadata(arguments.scratch) if arguments.scratch else {}

    rows = []
    for path in sorted(glob.glob(f"{arguments.folder}/*.replay26")):
        stem = Path(path).stem
        match_id = stem.split("_game_")[0]
        if arguments.side is not None:
            team = arguments.side
        elif match_id in sides:
            team = sides[match_id]
        elif match_id in metadata:
            team = 0 if metadata[match_id].get("teamAId") == OWN_TEAM_ID else 1
        elif stem.endswith("_A"):
            team = 0
        elif stem.endswith("_B"):
            team = 1
        else:
            continue
        rows.append((parse_replay(Path(path)), team))

    if not rows:
        print(f"no replays resolved in {arguments.folder}")
        return

    label = arguments.label or arguments.folder
    won = sum(1 for report, team in rows if report["winner"] == team)
    print(f"{label}: {len(rows)} games, won {won} ({100 * won / len(rows):.0f}%)\n")

    print("CONNECTION (harvesters delivering, from collected/2.5)")
    print("turns        alive us/them      connected us/them      rate us/them")
    for low, high in WINDOWS:
        alive_us, alive_them, conn_us, conn_them = [], [], [], []
        for report, team in rows:
            other = 1 - team
            window = [t for t in report["timeline"] if low <= t["turn"] < high]
            if len(window) < 2:
                continue
            span = window[-1]["turn"] - window[0]["turn"]
            if span <= 0:
                continue
            for index, bucket in ((team, conn_us), (other, conn_them)):
                delta = (
                    window[-1]["players"][index]["titanium_collected"]
                    - window[0]["players"][index]["titanium_collected"]
                )
                bucket.append(delta / span / CONNECTED_YIELD)
            alive_us.append(
                statistics.median([t["counts"][team].get("harvester", 0) for t in window])
            )
            alive_them.append(
                statistics.median([t["counts"][other].get("harvester", 0) for t in window])
            )
        if not alive_us:
            continue
        au, at = statistics.median(alive_us), statistics.median(alive_them)
        cu, ct = statistics.median(conn_us), statistics.median(conn_them)
        print(
            f"{low:3d}-{high:3d}      {au:4.1f} / {at:4.1f}          {cu:4.1f} / {ct:4.1f}"
            f"           {100 * cu / au if au else 0:3.0f}% / {100 * ct / at if at else 0:3.0f}%"
        )

    print("\nREBUILD (destroyed conveyors replaced on the same tile)")
    destroyed = collections.Counter()
    rebuilt = collections.Counter()
    delays: dict[str, list[int]] = collections.defaultdict(list)
    seal_total = 0
    seal_done = 0
    seal_delays: list[int] = []
    sealed_rebuilt = [0, 0]  # [sealed cuts, of which rebuilt]
    bare_rebuilt = [0, 0]
    for report, team in rows:
        # Seal rate: of the enemy conveyors we removed, how many did we then
        # cover with a barrier? This is the direct test of cut-then-wall, and
        # its consequence is the rebuild split printed underneath.
        enemy_cuts: dict[tuple, list[int]] = collections.defaultdict(list)
        for event in report["removal_events"]:
            if event["team"] == 1 - team and event["type"] == "conveyor" and event["position"]:
                enemy_cuts[tuple(event["position"])].append(event["turn"])
        our_walls: dict[tuple, list[int]] = collections.defaultdict(list)
        for event in report["placement_events"]:
            if event["team"] == team and event["type"] == "barrier" and event["position"]:
                our_walls[tuple(event["position"])].append(event["turn"])
        their_rebuilds: dict[tuple, list[int]] = collections.defaultdict(list)
        for event in report["placement_events"]:
            if event["team"] == 1 - team and event["type"] == "conveyor" and event["position"]:
                their_rebuilds[tuple(event["position"])].append(event["turn"])
        for position, turns in enemy_cuts.items():
            for turn in turns:
                seal_total += 1
                walls = [t for t in our_walls.get(position, []) if t >= turn]
                back = [t for t in their_rebuilds.get(position, []) if t > turn]
                if walls:
                    seal_done += 1
                    seal_delays.append(min(walls) - turn)
                    sealed_rebuilt[0] += 1
                    sealed_rebuilt[1] += 1 if back else 0
                else:
                    bare_rebuilt[0] += 1
                    bare_rebuilt[1] += 1 if back else 0
        for index, who in ((team, "US"), (1 - team, "THEM")):
            gone: dict[tuple, list[int]] = collections.defaultdict(list)
            for event in report["removal_events"]:
                if event["team"] == index and event["type"] == "conveyor" and event["position"]:
                    gone[tuple(event["position"])].append(event["turn"])
            made: dict[tuple, list[int]] = collections.defaultdict(list)
            for event in report["placement_events"]:
                if event["team"] == index and event["type"] == "conveyor" and event["position"]:
                    made[tuple(event["position"])].append(event["turn"])
            for position, turns in gone.items():
                for turn in turns:
                    destroyed[who] += 1
                    later = [t for t in made.get(position, []) if t > turn]
                    if later:
                        rebuilt[who] += 1
                        delays[who].append(min(later) - turn)
    for who in ("US", "THEM"):
        if not destroyed[who]:
            continue
        median_delay = statistics.median(delays[who]) if delays[who] else float("nan")
        print(
            f"   {who:5s} destroyed {destroyed[who]:5d}   rebuilt {rebuilt[who]:5d}"
            f" ({100 * rebuilt[who] / destroyed[who]:5.1f}%)   median delay {median_delay:.0f} turns"
        )

    print("\nSEAL (enemy conveyors we cut, then walled)")
    if seal_total:
        delay = statistics.median(seal_delays) if seal_delays else float("nan")
        print(
            f"   cut {seal_total:5d}   sealed {seal_done:5d}"
            f" ({100 * seal_done / seal_total:5.1f}%)   median delay {delay:.0f} turns"
        )
        for label, pair in (("sealed", sealed_rebuilt), ("bare  ", bare_rebuilt)):
            if pair[0]:
                print(
                    f"   {label} cuts {pair[0]:5d}   they rebuilt {pair[1]:5d}"
                    f" ({100 * pair[1] / pair[0]:5.1f}%)"
                )
    else:
        print("   we cut no enemy conveyors")


if __name__ == "__main__":
    main()
