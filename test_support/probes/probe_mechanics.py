"""Probe: core footprint, spawn ring, cost scaling, and cooldown interaction.

Writes newline-delimited JSON records to $PROBE_LOG.
"""

import json
import os

from fcode import Controller, Direction, EntityType, Environment, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe.jsonl")
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


class Player:
    def __init__(self):
        self.spawned = 0
        self.logged_ring = False
        self.step = 0

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            self._core(ct)
        elif kind == EntityType.BUILDER_BOT:
            self._builder(ct)

    def _core(self, ct: Controller) -> None:
        core = ct.get_position()
        rnd = ct.get_current_round()
        if not self.logged_ring:
            self.logged_ring = True
            ring = []
            for dy in range(-3, 4):
                for dx in range(-3, 4):
                    pos = Position(core.x + dx, core.y + dy)
                    if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
                        continue
                    ring.append(
                        {
                            "d": [dx, dy],
                            "spawn": ct.can_spawn(pos),
                            "env": ct.get_tile_env(pos).value,
                            "bld": ct.get_tile_building_id(pos),
                            "pass": ct.is_tile_passable(pos),
                        }
                    )
            emit(
                {
                    "t": "core_init",
                    "round": rnd,
                    "core": [core.x, core.y],
                    "map": [ct.get_map_width(), ct.get_map_height()],
                    "ring": ring,
                }
            )
        if rnd % 25 == 0 or self.spawned < 12:
            emit(
                {
                    "t": "core_tick",
                    "round": rnd,
                    "spawned": self.spawned,
                    "units": ct.get_unit_count(),
                    "res": ct.get_global_resources(),
                    "scale": ct.get_scale_percent(),
                    "cost": {
                        "builder": ct.get_builder_bot_cost(),
                        "harvester": ct.get_harvester_cost(),
                        "conveyor": ct.get_conveyor_cost(),
                        "splitter": ct.get_splitter_cost(),
                        "gunner": ct.get_gunner_cost(),
                        "sentinel": ct.get_sentinel_cost(),
                    },
                    "acd": ct.get_action_cooldown(),
                }
            )
        if self.spawned < 12 and ct.get_action_cooldown() == 0:
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    pos = Position(core.x + dx, core.y + dy)
                    if ct.can_spawn(pos):
                        ct.spawn_builder(pos)
                        self.spawned += 1
                        emit({"t": "spawn", "round": rnd, "at": [dx, dy], "n": self.spawned})
                        return

    def _builder(self, ct: Controller) -> None:
        rnd = ct.get_current_round()
        if ct.get_id() % 12 != 1 or self.step > 30:
            return
        pos = ct.get_position()
        record = {
            "t": "builder",
            "round": rnd,
            "id": ct.get_id(),
            "pos": [pos.x, pos.y],
            "acd": ct.get_action_cooldown(),
            "mcd": ct.get_move_cooldown(),
            "step": self.step,
        }
        # Try to build a conveyor on an adjacent empty tile, then move anyway.
        built = None
        if ct.get_action_cooldown() == 0:
            for direction in CARDINALS:
                site = pos.add(direction)
                if ct.can_build_conveyor(site, Direction.NORTH):
                    ct.build_conveyor(site, Direction.NORTH)
                    built = direction.value
                    break
        record["built"] = built
        record["acd_after_build"] = ct.get_action_cooldown()
        record["mcd_after_build"] = ct.get_move_cooldown()
        moved = None
        for direction in CARDINALS:
            if ct.can_move(direction):
                ct.move(direction)
                moved = direction.value
                break
        record["moved"] = moved
        record["acd_after_move"] = ct.get_action_cooldown()
        record["mcd_after_move"] = ct.get_move_cooldown()
        record["pos_after"] = list(ct.get_position())
        emit(record)
        self.step += 1
