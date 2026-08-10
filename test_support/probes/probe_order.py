"""Probe: can one builder both move and act in the same round?

A single builder keeps the team rich, so titanium never confounds the result.
Phase 1 tries build-then-move; phase 2 tries move-then-build.
"""

import json
import os

from fcode import Controller, Direction, EntityType, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_order.jsonl")
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


class Player:
    def __init__(self):
        self.spawned = 0
        self.step = 0

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            if self.spawned == 0 and ct.get_action_cooldown() == 0:
                core = ct.get_position()
                for dy in range(-1, 3):
                    for dx in range(-1, 3):
                        pos = Position(core.x + dx, core.y + dy)
                        if ct.can_spawn(pos):
                            ct.spawn_builder(pos)
                            self.spawned = 1
                            return
            return
        if kind != EntityType.BUILDER_BOT or self.step >= 24:
            return

        pos = ct.get_position()
        record = {
            "step": self.step,
            "round": ct.get_current_round(),
            "pos": [pos.x, pos.y],
            "res": ct.get_global_resources(),
            "acd0": ct.get_action_cooldown(),
            "mcd0": ct.get_move_cooldown(),
            "can_move0": [d.value for d in CARDINALS if ct.can_move(d)],
        }

        if self.step < 12:
            record["order"] = "build_then_move"
            record["built"] = self._build(ct, pos)
            record["can_move_mid"] = [d.value for d in CARDINALS if ct.can_move(d)]
            record["moved"] = self._move(ct)
        else:
            record["order"] = "move_then_build"
            record["moved"] = self._move(ct)
            mid = ct.get_position()
            record["can_build_mid"] = [
                d.value for d in CARDINALS if ct.can_build_conveyor(mid.add(d), Direction.NORTH)
            ]
            record["built"] = self._build(ct, mid)

        record["acd1"] = ct.get_action_cooldown()
        record["mcd1"] = ct.get_move_cooldown()
        record["pos1"] = list(ct.get_position())
        emit(record)
        self.step += 1

    def _build(self, ct: Controller, pos: Position):
        if ct.get_action_cooldown() != 0:
            return "acd"
        for direction in CARDINALS:
            site = pos.add(direction)
            if ct.can_build_conveyor(site, Direction.NORTH):
                ct.build_conveyor(site, Direction.NORTH)
                return direction.value
        return None

    def _move(self, ct: Controller):
        for direction in CARDINALS:
            if ct.can_move(direction):
                ct.move(direction)
                return direction.value
        return None
