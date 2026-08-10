#!/usr/bin/env python3
"""Side-by-side audit of real ladder replays: our numbers against theirs.

``ranker_profile`` pools both teams into one distribution, which answers "what
does play at this level look like" but not "what are they doing that we are
not".  This report keeps the two sides apart for every game, so a deficit shows
up as a column rather than being averaged away against our own samples.

Our seat is read from the match record (``--seat A``/``B``) because the replay
itself carries only team indices.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

SUPPORT_ROOT = Path(__file__).resolve().parents[1] / "test_support"
if str(SUPPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(SUPPORT_ROOT))

from replay_report import parse_replay  # noqa: E402


def at_turn(report: dict, team: int, turn: int, asset: str) -> int:
    """Live count of ``asset`` at ``turn``, or the last known count if the game
    ended earlier -- a game that ends at turn 90 has not "got to zero"."""
    timeline = report["timeline"]
    if not timeline:
        return 0
    state = timeline[min(turn, len(timeline) - 1)]
    return int(state["counts"][team].get(asset, 0))


def core_hp_at(report: dict, team: int, turn: int) -> int:
    hp = 500
    for when, value in report["core_hp_timeline"][team]:
        if when <= turn:
            hp = value
    return hp


def summarise(paths: list[Path], seats: dict[str, int]) -> dict:
    per_side: list[dict[str, list]] = [defaultdict(list), defaultdict(list)]
    wins = 0
    games = 0
    for path in paths:
        report = parse_replay(path)
        match_id = path.name.split("_game")[0]
        us = seats.get(match_id)
        if us is None:
            continue
        them = 1 - us
        games += 1
        won = report["winner"] == us
        wins += bool(won)
        for slot, team in ((0, us), (1, them)):
            bucket = per_side[slot]
            bucket["titanium_collected"].append(report["players"][team]["titanium_collected"])
            for asset in ("harvester", "conveyor", "builder", "gunner", "sentinel", "barrier", "splitter"):
                bucket[f"built_{asset}"].append(report["placements"][team].get(asset, 0))
                bucket[f"lost_{asset}"].append(report["removals"][team].get(asset, 0))
            for turn in (30, 60, 100, 150, 250):
                bucket[f"harvester@{turn}"].append(at_turn(report, team, turn, "harvester"))
                bucket[f"conveyor@{turn}"].append(at_turn(report, team, turn, "conveyor"))
                bucket[f"builder@{turn}"].append(at_turn(report, team, turn, "builder"))
                bucket[f"turret@{turn}"].append(
                    at_turn(report, team, turn, "gunner") + at_turn(report, team, turn, "sentinel")
                )
                bucket[f"corehp@{turn}"].append(core_hp_at(report, team, turn))
            bucket["fires"].append(report["fires"][team])
            first = report["first_core_damage"][team]
            bucket["first_core_damage"].append(first if first is not None else report["turns"])
            bucket["final_corehp"].append(core_hp_at(report, team, 10**9))
        per_side[0]["turns"].append(report["turns"])
    return {"games": games, "wins": wins, "sides": per_side}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--seats", required=True, help="JSON: {match_id: 0|1}")
    parser.add_argument("--label", default="")
    args = parser.parse_args()

    seats = json.loads(Path(args.seats).read_text())
    paths = sorted(Path(args.folder).glob("*.replay26"))
    result = summarise(paths, seats)
    sides = result["sides"]
    print(f"== {args.label or args.folder}: {result['wins']}/{result['games']} games won ==")
    print(f"{'metric':<24}{'US':>10}{'THEM':>10}{'delta':>10}")
    for key in sides[0]:
        if key == "turns":
            continue
        ours = sides[0].get(key) or [0]
        theirs = sides[1].get(key) or [0]
        a, b = statistics.mean(ours), statistics.mean(theirs)
        flag = ""
        if b and abs(a - b) / max(abs(b), 1e-9) > 0.30:
            flag = "  <<<" if a < b else "  >>>"
        print(f"{key:<24}{a:>10.1f}{b:>10.1f}{a - b:>10.1f}{flag}")
    if sides[0]["turns"]:
        print(f"{'mean game length':<24}{statistics.mean(sides[0]['turns']):>10.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
