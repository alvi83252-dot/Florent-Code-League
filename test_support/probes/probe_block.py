"""Probe: do buildings block a SENTINEL's firing line, or only a gunner's?

v26 assumes sentinel rays pierce, so it never screens against them. If they do
not pierce, a 3-titanium barrier screens the game's hardest-hitting turret.

A builder lays a short conveyor line east of its start tile (conveyors are
walkable, so it can keep stepping forward), then walks back and asks
``can_fire_from`` for a target at the far end. Tiles 1 and 2 of the line are
occupied buildings, so a blocked ray fails and a piercing ray succeeds.
"""

import json
import os

from fcode import Controller, Direction, EntityType, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_block.jsonl")


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


class Player:
    def __init__(self):
        self.spawned = 0
        self.home = None
        self.built = 0
        self.done = False

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            if self.spawned == 0 and ct.get_action_cooldown() == 0:
                core = ct.get_position()
                for dy in range(-1, 3):
                    for dx in range(-1, 3):
                        site = Position(core.x + dx, core.y + dy)
                        if ct.can_spawn(site):
                            ct.spawn_builder(site)
                            self.spawned = 1
                            return
            return
        if kind != EntityType.BUILDER_BOT or self.done:
            return

        pos = ct.get_position()
        if self.home is None:
            self.home = pos
        home = self.home
        line = [Position(home.x + n, home.y) for n in range(1, 4)]

        # Lay conveyors outward: stand on the previous one, build the next.
        if self.built < 3:
            site = line[self.built]
            stand = home if self.built == 0 else line[self.built - 1]
            if pos != stand:
                direction = Direction.EAST if pos.x < stand.x else Direction.WEST
                if ct.can_move(direction):
                    ct.move(direction)
                return
            if ct.get_action_cooldown() == 0:
                if ct.can_build_conveyor(site, Direction.WEST):
                    ct.build_conveyor(site, Direction.WEST)
                    self.built += 1
                else:
                    emit({"e": "build_failed", "at": list(site), "step": self.built})
                    self.done = True
            return

        # Walk back home, then interrogate the geometry from there.
        if pos != home:
            if ct.can_move(Direction.WEST):
                ct.move(Direction.WEST)
            return

        self.done = True
        record = {"e": "result", "home": list(home)}
        for distance, tile in enumerate(line, start=1):
            record[f"tile{distance}"] = {
                "pos": list(tile),
                "occupied": ct.get_tile_building_id(tile) is not None,
            }
        # tile3 sits behind two occupied tiles. A blocked ray cannot reach it.
        for name, turret in (("sentinel", EntityType.SENTINEL), ("gunner", EntityType.GUNNER)):
            record[f"{name}_reaches_tile1"] = ct.can_fire_from(
                home, Direction.EAST, turret, line[0]
            )
            record[f"{name}_reaches_tile3_behind_two"] = ct.can_fire_from(
                home, Direction.EAST, turret, line[2]
            )
        emit(record)
        ct.resign("probe complete")
