#!/usr/bin/env python3.13
"""Compare two bots on *mechanism*, not on win rate.

The local mirror is retired as a strength signal, because against the top five
our income collapses to zero by turn 200 while against ourselves it never
collapses at all -- so a local win rate measures the wrong game. What local
games still measure honestly is whether a new behaviour physically happens:
does the barrier get placed, does the turret move forward, does the harvester
survive. That is what this reports.

Every metric here was retyped by hand several times this session; it belongs in
a script.

    python3.13 automation/mechanism_report.py submission/main.py old/candidates/v34_forward_turrets.py
    python3.13 automation/mechanism_report.py submission/main.py --opponent test_support/probes/rusher.py
"""

from __future__ import annotations

import argparse
import collections
import statistics
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test_support"))
from replay_report import parse_replay  # noqa: E402


def play(bot: Path, opponent: Path, game_map: Path, seed: int, replay: Path) -> None:
    subprocess.run(
        [
            "fcode", "run", str(bot), str(opponent), str(game_map),
            "--seed", str(seed), "--tle", "0", "--replay", str(replay), "--json",
        ],
        capture_output=True,
        text=True,
        timeout=900,
    )


def measure(replays: list[tuple[Path, int]]) -> dict:
    gunner_to_enemy, barriers, sentinels = [], [], []
    collected, opponent_collected, fires = [], [], []
    killed = collections.Counter()
    lost = collections.Counter()
    wins = core_hits = 0
    for path, us in replays:
        report = parse_replay(path)
        cores = {core["team"]: core["position"] for core in report["map"]["cores"]}
        distance = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1])  # noqa: E731
        for event in report["placement_events"]:
            if event["type"] == "gunner" and event["team"] == us and event["position"]:
                gunner_to_enemy.append(distance(event["position"], cores[1 - us]))
        barriers.append(report["placements"][us].get("barrier", 0))
        sentinels.append(report["placements"][us].get("sentinel", 0))
        fires.append(report["fires"][us])
        collected.append(report["players"][us]["titanium_collected"])
        opponent_collected.append(report["players"][1 - us]["titanium_collected"])
        wins += report["winner"] == us + 1
        core_hits += report["first_core_damage"][1 - us] is not None
        for kind in ("conveyor", "harvester"):
            killed[kind] += report["removals"][1 - us].get(kind, 0)
            lost[kind] += report["removals"][us].get(kind, 0)
    median = lambda values: statistics.median(values) if values else 0  # noqa: E731
    return {
        "games": len(replays),
        "won": wins,
        "their core damaged": f"{core_hits}/{len(replays)}",
        "gunner dist to their core": median(gunner_to_enemy),
        "barriers/game": median(barriers),
        "sentinels/game": median(sentinels),
        "turret shots/game": median(fires),
        "our titanium": median(collected),
        "their titanium": median(opponent_collected),
        "enemy conveyors killed": killed["conveyor"],
        "enemy harvesters killed": killed["harvester"],
        "our conveyors lost": lost["conveyor"],
        "our harvesters lost": lost["harvester"],
    }


def run_side(bot: Path, opponent: Path, maps, seeds, jobs, workdir: Path, both_seats: bool):
    jobs_list = []
    for game_map in maps:
        for seed in seeds:
            a = workdir / f"{game_map.stem}_{seed}_A.replay26"
            jobs_list.append(((bot, opponent, game_map, seed, a), 0))
            if both_seats:
                b = workdir / f"{game_map.stem}_{seed}_B.replay26"
                jobs_list.append(((opponent, bot, game_map, seed, b), 1))
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(lambda item: play(*item[0]), jobs_list))
    return [(args[4], us) for args, us in jobs_list if args[4].exists()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("bots", nargs="+", help="one or more bots to compare")
    parser.add_argument("--opponent", default="old/candidates/v32_ammo_medics.py")
    parser.add_argument("--maps", nargs="*")
    parser.add_argument("--seeds", nargs="*", type=int, default=[101])
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--one-seat", action="store_true", help="skip the mirrored seat")
    arguments = parser.parse_args()

    opponent = (ROOT / arguments.opponent).resolve()
    maps = (
        [ROOT / "maps" / f"{name}.map26" for name in arguments.maps]
        if arguments.maps
        else sorted((ROOT / "maps").glob("*.map26"))[:8]
    )

    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        for bot_path in arguments.bots:
            bot = (ROOT / bot_path).resolve()
            workdir = Path(tmp) / bot.stem
            workdir.mkdir(parents=True, exist_ok=True)
            replays = run_side(
                bot, opponent, maps, arguments.seeds, arguments.jobs,
                workdir, not arguments.one_seat,
            )
            results[bot_path] = measure(replays)

    keys = list(next(iter(results.values())))
    width = max(len(k) for k in keys) + 2
    print(f"opponent: {arguments.opponent}   maps: {len(maps)}   seeds: {arguments.seeds}\n")
    print(" " * width + "".join(f"{Path(name).stem[:20]:>22s}" for name in results))
    for key in keys:
        row = "".join(f"{str(results[name][key]):>22s}" for name in results)
        print(f"{key:{width}s}{row}")
    print("\nMechanism only. Local win rate is not evidence of ladder strength.")


if __name__ == "__main__":
    main()
