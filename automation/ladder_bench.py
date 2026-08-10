"""Drive a multi-pass ranker cohort against the top N ladder teams.

``top_ten.py`` queues exactly one unrated match per opponent, and one match is
five games. To get more games per opponent this runs it repeatedly against
separate state directories -- one per pass -- and paces itself around the
platform's five-requests-per-ten-minutes limit.

Unrated matches always use the team's **active** submission, so activate the
version under test before starting.

    python3.13 automation/ladder_bench.py --label v26 --top 16 --passes 2

That is 16 opponents x 2 passes x 5 games = 160 games, and takes roughly an
hour of wall clock because of the rate limit. Re-running is safe and idempotent:
each pass resumes from its own state file.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
TOP_TEN = ROOT / "automation" / "top_ten.py"


def pass_paths(label: str, index: int) -> dict[str, Path]:
    return {
        "state": ROOT / "analysis_data" / f"bench_{label}_p{index}" / "state.json",
        "replays": ROOT / "real_matches" / f"bench_{label}_p{index}",
        "reports": ROOT / "analysis_data" / f"bench_{label}_p{index}",
    }


def read_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        return {}


def pass_progress(path: Path) -> tuple[int, int, int]:
    """Return (opponents, queued, games collected) for one pass."""

    state = read_state(path)
    opponents = state.get("opponents") or []
    queued = sum(1 for o in opponents if o.get("queued_match_id"))
    games = sum(len(o.get("games") or {}) for o in opponents)
    return len(opponents), queued, games


def invoke(paths: dict[str, Path], top: int, queue: bool, fcode: str, python: str) -> None:
    command = [
        python,
        str(TOP_TEN),
        "--top",
        str(top),
        "--collect",
        "--max-queues",
        "5",
        "--fcode",
        fcode,
        "--state",
        str(paths["state"]),
        "--replay-root",
        str(paths["replays"]),
        "--report-root",
        str(paths["reports"]),
    ]
    if queue:
        command.insert(4, "--queue")
    completed = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for line in completed.stderr.splitlines():
        if line.strip():
            print(f"    {line}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="names the state/report directories")
    parser.add_argument("--top", type=int, default=16)
    parser.add_argument("--passes", type=int, default=2)
    parser.add_argument("--interval", type=int, default=630, help="seconds between queue rounds")
    parser.add_argument("--rounds", type=int, default=40, help="safety cap on queue/collect rounds")
    parser.add_argument("--fcode", default="fcode")
    parser.add_argument("--python", default=sys.executable)
    args = parser.parse_args()

    passes = [pass_paths(args.label, index) for index in range(1, args.passes + 1)]
    target_games = args.top * 5 * args.passes

    for round_number in range(1, args.rounds + 1):
        collected = 0
        pending_queue = False
        for index, paths in enumerate(passes, start=1):
            total, queued, games = pass_progress(paths["state"])
            needs_queue = total == 0 or queued < args.top
            invoke(paths, args.top, needs_queue, args.fcode, args.python)
            total, queued, games = pass_progress(paths["state"])
            collected += games
            pending_queue = pending_queue or queued < args.top
            print(f"  pass {index}: {queued}/{args.top} matches queued, {games} games collected")
        print(f"round {round_number}: {collected}/{target_games} games", flush=True)
        if collected >= target_games:
            print("benchmark complete")
            return 0
        # Queueing is what the platform rate-limits; polling alone is cheap, so
        # only wait the full window when there are still matches to request.
        time.sleep(args.interval if pending_queue else 90)
    print("stopped at the round cap with the benchmark incomplete", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
