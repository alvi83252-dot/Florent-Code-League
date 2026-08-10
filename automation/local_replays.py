#!/usr/bin/env python3.13
"""Run local games and keep the replays, so the replay audits can be reused.

The local mirror is not a strength signal -- that was settled and written down
in IMPROVEMENT_ANALYSIS.md section 7 -- but it does answer *mechanism*
questions honestly: whether a barrier gets placed, how many turns after the cut
it lands, whether a lane reconnects. Those are exactly the questions
``economy_audit.py`` asks of ranked replays, and asking them of a candidate
before submitting it is the difference between shipping a fix and shipping a
hope.

We always sit in seat A, so the audits take ``--side 0``.

    python3.13 automation/local_replays.py --out /tmp/seal_check
    python3.13 automation/economy_audit.py /tmp/seal_check --side 0
"""

from __future__ import annotations

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MAPS = (
    "antler",
    "archipelago",
    "drumlin",
    "fjordgate",
    "heart",
    "hive",
    "jackpot",
    "lighthouse",
)


def play(
    fcode: str,
    bot_a: Path,
    bot_b: Path,
    map_path: Path,
    seed: int,
    replay: Path,
    tle: int,
    timeout: int,
) -> str:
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
        subprocess.run(
            command,
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"timeout {map_path.stem} seed {seed}"
    return f"ok {map_path.stem} seed {seed}" if replay.is_file() else f"no replay {map_path.stem}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bot", type=Path, default=ROOT / "submission" / "main.py")
    parser.add_argument(
        "--opponent", type=Path, default=ROOT / "old" / "candidates" / "v40_full_instruction_set.py"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--maps", nargs="*", default=list(DEFAULT_MAPS))
    parser.add_argument("--seeds", type=int, default=2)
    parser.add_argument("--tle", type=int, default=1200)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--workers", type=int, default=4)
    arguments = parser.parse_args()

    arguments.out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for name in arguments.maps:
        map_path = ROOT / "maps" / f"{name}.map26"
        if not map_path.is_file():
            print(f"missing map {map_path}")
            continue
        for seed in range(arguments.seeds):
            replay = arguments.out / f"{name}_{seed}_A.replay26"
            jobs.append((map_path, seed, replay))

    with ThreadPoolExecutor(max_workers=arguments.workers) as pool:
        results = pool.map(
            lambda job: play(
                "fcode",
                arguments.bot,
                arguments.opponent,
                job[0],
                job[1],
                job[2],
                arguments.tle,
                arguments.timeout,
            ),
            jobs,
        )
        for line in results:
            print(line)


if __name__ == "__main__":
    main()
