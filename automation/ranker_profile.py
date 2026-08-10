#!/usr/bin/env python3
"""Profile elite replay timing without relying on map names or team source code.

The report treats each side of every replay as one sample.  It records when a
team first reaches useful Harvester, Conveyor, and Gunner milestones, plus its
final live assets.  This makes strategic hypotheses testable against actual
top-ranker play while avoiding claims derived from a single map or opponent.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Iterable

SUPPORT_ROOT = Path(__file__).resolve().parents[1] / "test_support"
if str(SUPPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(SUPPORT_ROOT))

from replay_report import parse_replay  # noqa: E402


MILESTONES = {
    "harvester": (1, 2, 3, 5, 8),
    "conveyor": (5, 10, 20, 30, 40),
    "gunner": (1, 3, 5, 10),
}
FINAL_TYPES = ("builder", "harvester", "conveyor", "gunner", "sentinel")


def average(values: Iterable[int]) -> float | None:
    samples = list(values)
    return round(statistics.mean(samples), 2) if samples else None


def median(values: Iterable[int]) -> float | None:
    samples = list(values)
    return float(statistics.median(samples)) if samples else None


def first_reaching_turn(report: dict[str, object], team: int, asset: str, target: int) -> int | None:
    for state in report["timeline"]:  # type: ignore[index]
        if state["counts"][team].get(asset, 0) >= target:  # type: ignore[index]
            return int(state["turn"])
    return None


def profile(paths: list[Path]) -> dict[str, object]:
    reports = [parse_replay(path) for path in paths]
    samples = [(report, team) for report in reports for team in (0, 1)]
    milestones: dict[str, dict[str, dict[str, float | int | None]]] = {}
    for asset, targets in MILESTONES.items():
        asset_profile: dict[str, dict[str, float | int | None]] = {}
        for target in targets:
            reached = [
                turn
                for report, team in samples
                if (turn := first_reaching_turn(report, team, asset, target)) is not None
            ]
            asset_profile[str(target)] = {
                "samples": len(reached),
                "median_turn": median(reached),
                "mean_turn": average(reached),
            }
        milestones[asset] = asset_profile
    return {
        "replays": len(reports),
        "team_samples": len(samples),
        "mean_turns": average(int(report["turns"]) for report in reports),
        "milestones": milestones,
        "mean_final_assets": {
            asset: average(
                int(report["final_counts"][team].get(asset, 0))  # type: ignore[index]
                for report, team in samples
            )
            for asset in FINAL_TYPES
        },
    }


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replays", nargs="*", type=Path)
    parser.add_argument("--directory", type=Path, default=root / "real_matches" / "top_rankers")
    parser.add_argument("--output", type=Path, default=root / "analysis_data" / "ranker_profile.json")
    arguments = parser.parse_args()
    paths = arguments.replays or sorted(arguments.directory.glob("*.replay26"))
    if not paths:
        parser.error("no replay files found")
    result = profile(paths)
    arguments.output.parent.mkdir(parents=True, exist_ok=True)
    arguments.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
