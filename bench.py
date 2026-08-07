"""Benchmark main.py against starter + advanced opponents."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "maps" / "test_arena.map26"
SEEDS = [1, 2, 3, 7, 11]

OPPONENTS = [
    ("starter", ROOT / "starter.py"),
    ("eco_rush", ROOT / "opponents" / "eco_rush.py"),
    ("fortress", ROOT / "opponents" / "fortress.py"),
    ("aggressor", ROOT / "opponents" / "aggressor.py"),
]


def run_match(bot_a: Path, bot_b: Path, seed: int) -> dict:
    cmd = [
        "fcode",
        "run",
        str(bot_a),
        str(bot_b),
        str(MAP),
        "--seed",
        str(seed),
        "--json",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = (proc.stdout or "").strip().splitlines()
    # find last JSON line
    for line in reversed(out):
        line = line.strip()
        if line.startswith("{") and "winner" in line:
            return json.loads(line)
    err = (proc.stderr or "")[-500:]
    return {"error": err or proc.stdout[-500:], "winner": "?", "returncode": proc.returncode}


def main() -> None:
    champ = ROOT / "main.py"
    print(f"Map: {MAP.name}  Seeds: {SEEDS}")
    print("=" * 72)
    total_w = total_g = 0
    for name, path in OPPONENTS:
        wins = 0
        games = 0
        details = []
        for seed in SEEDS:
            # Champ as A
            r = run_match(champ, path, seed)
            games += 1
            aw = r.get("winner") == "A"
            if aw:
                wins += 1
            details.append(
                f"  A-seed{seed}: {'WIN' if aw else 'LOSS'} "
                f"cond={r.get('win_condition')} "
                f"tiA={r.get('a_titanium_collected')} tiB={r.get('b_titanium_collected')} "
                f"err={r.get('error', '')[:80]}"
            )
            # Champ as B
            r = run_match(path, champ, seed)
            games += 1
            bw = r.get("winner") == "B"
            if bw:
                wins += 1
            details.append(
                f"  B-seed{seed}: {'WIN' if bw else 'LOSS'} "
                f"cond={r.get('win_condition')} "
                f"tiA={r.get('a_titanium_collected')} tiB={r.get('b_titanium_collected')} "
                f"err={r.get('error', '')[:80]}"
            )
        total_w += wins
        total_g += games
        print(f"\nvs {name}: {wins}/{games}")
        print("\n".join(details))
    print("=" * 72)
    print(f"TOTAL: {total_w}/{total_g} ({100.0 * total_w / total_g:.1f}%)")


if __name__ == "__main__":
    main()
