"""Parallel paired local A/B benchmark for two bot sources.

Every (map, seed) pair is played twice, once with the candidate as seat A and
once as seat B, so seat bias cancels exactly.  Local results are a diagnostic
only: promotion still requires ``automation/version_gate.py``.

Example:

    python3.13 automation/local_ab.py submission/main.py baseline.py \
      --seeds 101 202 --jobs 8 --json report.json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAPS = (
    "antler",
    "archipelago",
    "atoll",
    "drumlin",
    "eider",
    "fjordgate",
    "heart",
    "hive",
    "jackpot",
    "lighthouse",
    "meander",
    "moonrise",
    "nordkap",
    "saga",
    "snowflake",
)

JSON_LINE = re.compile(r"^\{.*\"winner\".*\}$")


def parse_result(output: str) -> dict[str, Any] | None:
    for line in reversed(output.splitlines()):
        line = line.strip()
        if JSON_LINE.match(line):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


def play(
    fcode: str, bot_a: Path, bot_b: Path, map_path: Path, seed: int, tle: int, timeout: int
) -> dict[str, Any] | None:
    with tempfile.TemporaryDirectory() as scratch:
        replay = Path(scratch) / "game.replay26"
        command = [
            fcode,
            "run",
            str(bot_a),
            str(bot_b),
            str(map_path),
            "--seed",
            str(seed),
            "--tle",
            str(tle),
            "--replay",
            str(replay),
            "--json",
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return None
    return parse_result(completed.stdout)


def run_pair(
    fcode: str,
    candidate: Path,
    baseline: Path,
    map_path: Path,
    seed: int,
    seat: str,
    tle: int,
    timeout: int,
) -> dict[str, Any]:
    bot_a, bot_b = (candidate, baseline) if seat == "A" else (baseline, candidate)
    result = play(fcode, bot_a, bot_b, map_path, seed, tle, timeout)
    record: dict[str, Any] = {"map": map_path.stem, "seed": seed, "seat": seat}
    if result is None:
        record["error"] = "no-result"
        return record
    ours, theirs = ("a", "b") if seat == "A" else ("b", "a")
    record.update(
        won=result.get("winner") == seat,
        turns=result.get("turns"),
        win_condition=result.get("win_condition"),
        resign_message=result.get("resign_message"),
        collected=result.get(f"{ours}_titanium_collected", 0),
        opponent_collected=result.get(f"{theirs}_titanium_collected", 0),
        units=result.get(f"{ours}_units", 0),
        opponent_units=result.get(f"{theirs}_units", 0),
        buildings=result.get(f"{ours}_buildings", 0),
        opponent_buildings=result.get(f"{theirs}_buildings", 0),
    )
    return record


def summarise(games: list[dict[str, Any]]) -> dict[str, Any]:
    played = [game for game in games if "error" not in game]
    wins = sum(1 for game in played if game["won"])
    per_map: dict[str, dict[str, Any]] = defaultdict(lambda: {"wins": 0, "games": 0, "margin": 0})
    for game in played:
        bucket = per_map[game["map"]]
        bucket["games"] += 1
        bucket["wins"] += int(game["won"])
        bucket["margin"] += game["collected"] - game["opponent_collected"]
    for bucket in per_map.values():
        bucket["margin"] = round(bucket["margin"] / bucket["games"], 1)

    def mean(key_ours: str, key_theirs: str) -> tuple[float, float]:
        if not played:
            return 0.0, 0.0
        return (
            round(sum(game[key_ours] for game in played) / len(played), 1),
            round(sum(game[key_theirs] for game in played) / len(played), 1),
        )

    seats = {
        seat: {
            "games": sum(1 for game in played if game["seat"] == seat),
            "wins": sum(1 for game in played if game["seat"] == seat and game["won"]),
        }
        for seat in ("A", "B")
    }
    collected, opponent_collected = mean("collected", "opponent_collected")
    buildings, opponent_buildings = mean("buildings", "opponent_buildings")
    units, opponent_units = mean("units", "opponent_units")
    return {
        "games": len(played),
        "errors": len(games) - len(played),
        "wins": wins,
        "losses": len(played) - wins,
        "win_rate": round(wins / len(played), 3) if played else 0.0,
        "mean_collected": {"own": collected, "opponent": opponent_collected},
        "mean_collection_margin": round(collected - opponent_collected, 1),
        "mean_buildings": {"own": buildings, "opponent": opponent_buildings},
        "mean_units": {"own": units, "opponent": opponent_units},
        "by_seat": seats,
        "by_map": dict(sorted(per_map.items())),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--maps", nargs="*", default=list(DEFAULT_MAPS))
    parser.add_argument("--seeds", nargs="*", type=int, default=[101, 202])
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--tle", type=int, default=0, help="0 disables the turn limit")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--fcode", default="fcode")
    parser.add_argument("--json", type=Path, help="write the full report here")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    candidate = args.candidate.resolve()
    baseline = args.baseline.resolve()
    for path in (candidate, baseline):
        if not path.is_file():
            parser.error(f"missing bot source: {path}")

    jobs: list[tuple[Path, int, str]] = []
    for name in args.maps:
        map_path = (ROOT / "maps" / f"{name}.map26").resolve()
        if not map_path.is_file():
            parser.error(f"missing map: {map_path}")
        for seed in args.seeds:
            jobs.extend([(map_path, seed, "A"), (map_path, seed, "B")])

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [
            pool.submit(
                run_pair, args.fcode, candidate, baseline, map_path, seed, seat, args.tle, args.timeout
            )
            for map_path, seed, seat in jobs
        ]
        games = []
        for index, future in enumerate(futures, start=1):
            games.append(future.result())
            if not args.quiet:
                print(f"\r{index}/{len(futures)} games", end="", file=sys.stderr, flush=True)
    if not args.quiet:
        print(file=sys.stderr)

    report = {
        "candidate": str(candidate),
        "baseline": str(baseline),
        "tle": args.tle,
        "seeds": args.seeds,
        "summary": summarise(games),
        "games": games,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(report["summary"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
