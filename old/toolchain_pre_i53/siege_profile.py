"""Measure how hard an opponent actually sieges our Core.

A local opponent is only a referee for Core defence if its siege resembles the
one that kills us on the ladder.  Measured over the 100 ranked games of
I42/I45, the teams above us produce, per game:

    Gunners planted                        14.82
      within chebyshev 4 of our Core        7.89
      within chebyshev 8 of our Core        4.59   (i.e. the 5-8 band)
    Sentinels planted                       1.20
    first enemy turret within 8 of Core     median turn 17, in 99/100 games

This tool reproduces exactly those figures for any local pairing, so a creep
can be tuned against the real profile instead of against a win rate.  Win rate
alone cannot do it: a creep that stalemates and a creep that besieges can sit
at the same 50%.

    python3.13 automation/siege_profile.py submission/main.py \
        test_support/probes/besieger.py --seeds 101 202 --jobs 14

``candidate`` is the bot whose Core is being besieged; ``opponent`` is the
creep under assessment.  Both seats are played so seat bias cancels.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test_support"))

from replay_report import parse_replay  # noqa: E402

DEFAULT_MAPS = (
    "antler", "archipelago", "atoll", "drumlin", "eider", "fjordgate",
    "heart", "hive", "jackpot", "lighthouse", "meander", "moonrise",
    "nordkap", "saga", "snowflake",
)
TURRETS = ("gunner", "sentinel")

# The ranked figures this is measured against.
RANKED = {
    "gunners_planted": 14.82,
    "gunners_within_4": 7.89,
    "sentinels_planted": 1.20,
    "first_turret_within_8_turn": 17.0,
    "games_with_turret_within_8": 0.99,
}


def chebyshev(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def core_footprint(pos: tuple[int, int]) -> tuple[tuple[int, int], ...]:
    x, y = pos
    return ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))


def profile_replay(path: Path, our_team: int) -> dict[str, Any] | None:
    """Summarise one replay from the perspective of the besieged team."""

    report = parse_replay(path)
    cores = {int(c["team"]): c["position"] for c in report["map"]["cores"]}
    our_core = cores.get(our_team)
    if our_core is None:
        return None
    home = core_footprint(tuple(our_core))
    enemy_team = 1 - our_team

    bands: Counter[str] = Counter()
    turrets = Counter()
    ours = Counter()
    first_within_8: int | None = None
    for event in report["placement_events"]:
        # Our own turret output: the I50 replay audit put us at 8.29 turrets a
        # game against a ranked 15.27, so any change aimed at that gap has to
        # be able to show the count moving.
        if int(event["team"]) == our_team and str(event["type"]) in TURRETS:
            ours[str(event["type"])] += 1
        if int(event["team"]) != enemy_team:
            continue
        kind = str(event["type"])
        if kind not in TURRETS:
            continue
        turrets[kind] += 1
        where = event["position"]
        if where is None:
            continue
        distance = min(chebyshev(tuple(where), tile) for tile in home)
        # Band by turret type: the ranked 7.89 figure counts Gunners only, and
        # folding Sentinels into it silently overstates the match.
        if distance <= 4:
            bands[f"{kind}_within_4"] += 1
        elif distance <= 8:
            bands[f"{kind}_within_5_8"] += 1
        if distance <= 8 and first_within_8 is None:
            first_within_8 = int(event["turn"])

    winner = report["winner"]
    our_core_hp = report["core_hp_timeline"][our_team]
    # Win rate cannot referee a defence on its own: it is confounded by our
    # own offence, and a bot with all defence deleted can win *more* simply by
    # killing the creep first.  Core damage is the quantity the ranked
    # diagnosis is actually about (93% of losses are our Core dying, median
    # turn 230) and it is continuous, so it separates candidates at a far
    # smaller sample size than a binary outcome.
    damage_by_250 = 0
    death_turn: int | None = None
    minimum_hp = 500
    for turn, hp in our_core_hp:
        if turn <= 250:
            damage_by_250 = 500 - hp
        minimum_hp = min(minimum_hp, hp)
        if hp <= 0 and death_turn is None:
            death_turn = turn
    return {
        "map": path.stem,
        "turns": report["turns"],
        "won": winner == our_team,
        "gunners": turrets["gunner"],
        "sentinels": turrets["sentinel"],
        "our_turrets": ours["gunner"] + ours["sentinel"],
        "within_4": bands["gunner_within_4"],
        "within_5_8": bands["gunner_within_5_8"],
        "sentinels_within_4": bands["sentinel_within_4"],
        "first_turret_within_8": first_within_8,
        "our_first_core_damage": report["first_core_damage"][our_team],
        "our_core_destroyed": death_turn is not None,
        "our_core_damage_by_250": max(0, damage_by_250),
        "our_core_min_hp": minimum_hp,
        "our_core_death_turn": death_turn,
        "reached_250": report["turns"] >= 250,
        "our_titanium": report["players"][our_team].get("titanium_collected", 0),
        "their_titanium": report["players"][enemy_team].get("titanium_collected", 0),
        "our_turret_fires": report["fires"][our_team],
        "their_turret_fires": report["fires"][enemy_team],
    }


def play(
    fcode: str, candidate: Path, opponent: Path, map_path: Path, seed: int,
    seat: str, tle: int, timeout: int,
) -> dict[str, Any] | None:
    bot_a, bot_b = (candidate, opponent) if seat == "A" else (opponent, candidate)
    our_team = 0 if seat == "A" else 1
    with tempfile.TemporaryDirectory() as scratch:
        replay = Path(scratch) / f"{map_path.stem}.replay26"
        command = [
            fcode, "run", str(bot_a), str(bot_b), str(map_path),
            "--seed", str(seed), "--tle", str(tle),
            "--replay", str(replay), "--json",
        ]
        try:
            subprocess.run(
                command, cwd=ROOT, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return None
        if not replay.is_file():
            return None
        try:
            record = profile_replay(replay, our_team)
        except Exception:
            return None
    if record is not None:
        record["seat"] = seat
        record["seed"] = seed
    return record


def summarise(games: list[dict[str, Any]]) -> dict[str, Any]:
    if not games:
        return {}
    n = len(games)
    firsts = [g["first_turret_within_8"] for g in games if g["first_turret_within_8"] is not None]

    def mean(key: str) -> float:
        return round(sum(g[key] for g in games) / n, 2)

    losses = [g for g in games if not g["won"]]
    killed = [g for g in losses if g["our_core_destroyed"]]
    deaths = [g["our_core_death_turn"] for g in games if g["our_core_death_turn"] is not None]
    return {
        "games": n,
        "our_win_rate": round(sum(g["won"] for g in games) / n, 3),
        "our_core_destroyed_rate": round(
            sum(g["our_core_destroyed"] for g in games) / n, 3
        ),
        "our_core_death_median_turn": (
            round(statistics.median(deaths), 1) if deaths else None
        ),
        "our_core_damage_by_250": mean("our_core_damage_by_250"),
        "our_core_min_hp": mean("our_core_min_hp"),
        "our_turrets_planted": mean("our_turrets"),
        "gunners_planted": mean("gunners"),
        "gunners_within_4": mean("within_4"),
        "gunners_within_5_8": mean("within_5_8"),
        "sentinels_planted": mean("sentinels"),
        "sentinels_within_4": mean("sentinels_within_4"),
        "games_with_turret_within_8": round(len(firsts) / n, 3),
        "first_turret_within_8_median_turn": (
            round(statistics.median(firsts), 1) if firsts else None
        ),
        "our_first_core_damage_median": (
            round(statistics.median(
                [g["our_first_core_damage"] for g in games
                 if g["our_first_core_damage"] is not None]
            ), 1)
            if any(g["our_first_core_damage"] is not None for g in games) else None
        ),
        "median_turns": round(statistics.median([g["turns"] for g in games]), 1),
        "losses": len(losses),
        "losses_by_core_destruction": (
            round(len(killed) / len(losses), 3) if losses else None
        ),
        "median_turns_in_a_loss": (
            round(statistics.median([g["turns"] for g in losses]), 1) if losses else None
        ),
        "our_titanium": mean("our_titanium"),
        "their_titanium": mean("their_titanium"),
        "our_turret_fires": mean("our_turret_fires"),
        "their_turret_fires": mean("their_turret_fires"),
    }


def render(summary: dict[str, Any]) -> str:
    rows = [
        ("Gunners planted", "gunners_planted", RANKED["gunners_planted"]),
        ("  within chebyshev 4", "gunners_within_4", RANKED["gunners_within_4"]),
        ("  within chebyshev 5-8", "gunners_within_5_8", None),
        ("Sentinels planted", "sentinels_planted", RANKED["sentinels_planted"]),
        ("  within chebyshev 4", "sentinels_within_4", None),
        ("First turret within 8, turn",
         "first_turret_within_8_median_turn", RANKED["first_turret_within_8_turn"]),
        ("Fraction of games with one",
         "games_with_turret_within_8", RANKED["games_with_turret_within_8"]),
    ]
    lines = [f"{'metric':<32}{'measured':>10}{'ranked':>10}"]
    for label, key, target in rows:
        value = summary.get(key)
        shown = "-" if value is None else f"{value:g}"
        goal = "" if target is None else f"{target:g}"
        lines.append(f"{label:<32}{shown:>10}{goal:>10}")
    lines.append("")
    lines.append(f"{'OUR turrets planted':<32}{summary['our_turrets_planted']:>10g}"
                 "      ranked 8.29 v 15.27")
    lines.append(f"{'our win rate':<32}{summary['our_win_rate']:>10.1%}")
    lines.append("")
    lines.append("Core survival (the referee metric)")
    lines.append(f"{'  our Core destroyed, rate':<32}"
                 f"{summary['our_core_destroyed_rate']:>10.1%}")
    lines.append(f"{'  its median death turn':<32}"
                 f"{summary.get('our_core_death_median_turn') or '-':>10}"
                 "      ranked 230")
    lines.append(f"{'  damage taken by turn 250':<32}"
                 f"{summary['our_core_damage_by_250']:>10g}   of 500")
    lines.append(f"{'  lowest Core HP reached':<32}"
                 f"{summary['our_core_min_hp']:>10g}")
    lines.append("")
    lines.append(f"{'our first Core damage, turn':<32}"
                 f"{summary.get('our_first_core_damage_median') or '-':>10}")
    lines.append(f"{'median turns':<32}{summary['median_turns']:>10g}")
    lines.append(f"{'median turns in a loss':<32}"
                 f"{summary.get('median_turns_in_a_loss') or '-':>10}")
    share = summary.get("losses_by_core_destruction")
    lines.append(f"{'losses that are Core death':<32}"
                 f"{('-' if share is None else f'{share:.1%}'):>10}      ranked 93%")
    lines.append(f"{'titanium, ours v theirs':<32}"
                 f"{summary['our_titanium']:>10g}{summary['their_titanium']:>10g}")
    lines.append(f"{'turret fires, ours v theirs':<32}"
                 f"{summary['our_turret_fires']:>10g}{summary['their_turret_fires']:>10g}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="the besieged bot")
    parser.add_argument("opponent", type=Path, help="the creep under assessment")
    parser.add_argument("--maps", nargs="*", default=list(DEFAULT_MAPS))
    parser.add_argument("--seeds", nargs="*", type=int, default=[101, 202])
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--tle", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--fcode", default="fcode")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    jobs = []
    for name in args.maps:
        map_path = (ROOT / "maps" / f"{name}.map26").resolve()
        if not map_path.is_file():
            parser.error(f"missing map: {map_path}")
        for seed in args.seeds:
            jobs.extend([(map_path, seed, "A"), (map_path, seed, "B")])

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [
            pool.submit(
                play, args.fcode, args.candidate.resolve(), args.opponent.resolve(),
                map_path, seed, seat, args.tle, args.timeout,
            )
            for map_path, seed, seat in jobs
        ]
        games = []
        for index, future in enumerate(futures, start=1):
            record = future.result()
            if record is not None:
                games.append(record)
            print(f"\r{index}/{len(futures)} games", end="", file=sys.stderr, flush=True)
    print(file=sys.stderr)

    summary = summarise(games)
    if not summary:
        print("no games produced a readable replay", file=sys.stderr)
        return 1
    print(f"{args.candidate}  besieged by  {args.opponent}")
    print(render(summary))
    if args.json:
        args.json.write_text(json.dumps({"summary": summary, "games": games}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
