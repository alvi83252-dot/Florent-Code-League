"""Focused retest vs starter + eco_rush."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP = ROOT / "maps" / "test_arena.map26"
SEEDS = [1, 2, 3, 7, 11]
OPS = [
    ("starter", ROOT / "starter.py"),
    ("eco_rush", ROOT / "opponents" / "eco_rush.py"),
]


def run(a, b, seed):
    p = subprocess.run(
        ["fcode", "run", str(a), str(b), str(MAP), "--seed", str(seed), "--json"],
        cwd=ROOT, capture_output=True, text=True,
    )
    for line in reversed((p.stdout or "").splitlines()):
        if line.strip().startswith("{") and "winner" in line:
            return json.loads(line.strip())
    return {"winner": "?", "error": (p.stderr or "")[-200:]}


def main():
    champ = ROOT / "main.py"
    tw = tg = 0
    for name, path in OPS:
        w = g = 0
        for seed in SEEDS:
            r = run(champ, path, seed)
            g += 1
            aw = r.get("winner") == "A"
            w += int(aw)
            print(f"{name:10s} A-s{seed}: {'W' if aw else 'L'} mined={r.get('a_titanium_collected')}/{r.get('b_titanium_collected')} {r.get('win_condition')}")
            r = run(path, champ, seed)
            g += 1
            bw = r.get("winner") == "B"
            w += int(bw)
            print(f"{name:10s} B-s{seed}: {'W' if bw else 'L'} mined={r.get('a_titanium_collected')}/{r.get('b_titanium_collected')} {r.get('win_condition')}")
        print(f"  >> {name}: {w}/{g}\n")
        tw += w
        tg += g
    print(f"TOTAL {tw}/{tg}")


if __name__ == "__main__":
    main()
