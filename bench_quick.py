"""Quick benchmark: 3 seeds × both sides vs each opponent."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "maps" / "test_arena.map26"
SEEDS = [1, 2, 3, 7]

OPPONENTS = [
    ("starter", ROOT / "starter.py"),
    ("eco_rush", ROOT / "opponents" / "eco_rush.py"),
    ("fortress", ROOT / "opponents" / "fortress.py"),
    ("aggressor", ROOT / "opponents" / "aggressor.py"),
]


def run_match(bot_a: Path, bot_b: Path, seed: int) -> dict:
    cmd = [
        "fcode", "run",
        str(bot_a), str(bot_b), str(MAP),
        "--seed", str(seed), "--json",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    for line in reversed((proc.stdout or "").strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and "winner" in line:
            return json.loads(line)
    err = ((proc.stderr or "") + "\n" + (proc.stdout or ""))[-500:]
    return {"winner": "?", "error": err, "returncode": proc.returncode}


def main() -> None:
    champ = ROOT / "main.py"
    print(f"Map={MAP.name} seeds={SEEDS}")
    total_w = total_g = 0
    for name, path in OPPONENTS:
        wins = 0
        games = 0
        for seed in SEEDS:
            r = run_match(champ, path, seed)
            games += 1
            aw = r.get("winner") == "A"
            wins += int(aw)
            print(
                f"vs {name:10s} A-s{seed}: {'W' if aw else 'L'} "
                f"{r.get('win_condition')} mined={r.get('a_titanium_collected')}/{r.get('b_titanium_collected')}"
            )
            r = run_match(path, champ, seed)
            games += 1
            bw = r.get("winner") == "B"
            wins += int(bw)
            print(
                f"vs {name:10s} B-s{seed}: {'W' if bw else 'L'} "
                f"{r.get('win_condition')} mined={r.get('a_titanium_collected')}/{r.get('b_titanium_collected')}"
            )
        total_w += wins
        total_g += games
        print(f"  >> {name}: {wins}/{games}\n")
    print(f"TOTAL {total_w}/{total_g} ({100*total_w/total_g:.0f}%)")


if __name__ == "__main__":
    main()
