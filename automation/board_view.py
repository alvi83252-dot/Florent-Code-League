#!/usr/bin/env python3.13
"""Render the board of a real game at a chosen turn, as text.

Aggregate statistics hide layout. This reconstructs entity positions from the
replay stream and draws them, so placement can actually be looked at rather than
inferred from medians.

    python3.13 automation/board_view.py <replay> --turn 120 --us 0

Legend: our things are UPPERCASE, theirs lowercase.
    C/c core        G/g gunner      S/s sentinel    L/l launcher
    H/h harvester   =/- conveyor    X/x barrier     B/b builder
    * ore           # wall          . floor
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "test_support"))

import replay_report as RR  # noqa: E402

GLYPH = {
    "core": "C", "gunner": "G", "sentinel": "S", "launcher": "L",
    "harvester": "H", "conveyor": "=", "barrier": "X", "builder": "B",
    "splitter": "T",
}


def snapshot(path: Path, turn: int):
    data = path.read_bytes()
    map_data = None
    turns = []
    for number, wire, value in RR.fields(data):
        if number == 1 and wire == 2:
            map_data = bytes(value)
        elif number == 3 and wire == 2:
            turns.append(bytes(value))
    parsed = RR.parse_map(map_data)
    entities: dict[int, dict] = {}
    for core in parsed["cores"]:
        entities[int(core["id"])] = {
            "id": int(core["id"]), "team": int(core["team"]),
            "type": "core", "position": core["position"],
        }
    for index, frame in enumerate(turns):
        if index > turn:
            break
        for number, wire, value in RR.fields(frame):
            if number != 1 or wire != 2:
                continue
            for kind, kw, kv in RR.fields(bytes(value)):
                if kw != 2:
                    continue
                payload = bytes(kv)
                if kind == 1:
                    raw = RR.message(payload, 1)
                    if raw is None:
                        continue
                    entity = RR.parse_entity(raw)
                    entities[int(entity["id"])] = entity
                elif kind == 2:
                    entity = entities.get(RR.scalar(payload, 1))
                    if entity is not None:
                        entity["position"] = RR.position(RR.message(payload, 2))
                elif kind == 3:
                    entities.pop(RR.scalar(payload, 1), None)
    return parsed, entities


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("replay", type=Path)
    parser.add_argument("--turn", type=int, default=120)
    parser.add_argument("--us", type=int, default=0)
    arguments = parser.parse_args()

    parsed, entities = snapshot(arguments.replay, arguments.turn)
    width, height = parsed["width"], parsed["height"]
    grid = [["." for _ in range(width)] for _ in range(height)]

    counts = {0: {}, 1: {}}
    for entity in entities.values():
        position = entity.get("position")
        if not position:
            continue
        x, y = position
        if not (0 <= x < width and 0 <= y < height):
            continue
        glyph = GLYPH.get(str(entity["type"]), "?")
        team = int(entity["team"])
        if team != arguments.us:
            glyph = glyph.lower() if glyph != "=" else "-"
        counts[team][str(entity["type"])] = counts[team].get(str(entity["type"]), 0) + 1
        if str(entity["type"]) == "core":
            for dy in range(2):
                for dx in range(2):
                    if 0 <= x + dx < width and 0 <= y + dy < height:
                        grid[y + dy][x + dx] = glyph
        else:
            grid[y][x] = glyph

    print(f"{arguments.replay.name}  turn {arguments.turn}   "
          f"(UPPERCASE = us, team {arguments.us})")
    print("   " + "".join(str(x % 10) for x in range(width)))
    for y, row in enumerate(grid):
        print(f"{y:2d} " + "".join(row))
    print()
    for team in (arguments.us, 1 - arguments.us):
        who = "US  " if team == arguments.us else "THEM"
        summary = ", ".join(f"{k}={v}" for k, v in sorted(counts[team].items()))
        print(f"{who}: {summary}")


if __name__ == "__main__":
    main()
