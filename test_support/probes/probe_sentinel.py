"""Probe: can a sentinel rotate, and what can it actually shoot?"""

import json
import os

from fcode import Controller, Direction, EntityType, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_sentinel.jsonl")
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


class Player:
    def __init__(self):
        self.spawned = 0
        self.built = False
        self.logged = 0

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

        if kind == EntityType.BUILDER_BOT:
            if self.built or ct.get_action_cooldown() != 0:
                return
            position = ct.get_position()
            for direction in CARDINALS:
                site = position.add(direction)
                if ct.can_build_sentinel(site, Direction.EAST):
                    ct.build_sentinel(site, Direction.EAST)
                    self.built = True
                    emit({"e": "built_sentinel", "at": list(site), "round": ct.get_current_round()})
                    return
            return

        if kind == EntityType.SENTINEL and self.logged < 3:
            self.logged += 1
            position = ct.get_position()
            record = {
                "e": "sentinel",
                "round": ct.get_current_round(),
                "pos": list(position),
                "facing": ct.get_direction().value,
                "acd": ct.get_action_cooldown(),
            }
            for name, direction in (("north", Direction.NORTH), ("west", Direction.WEST)):
                try:
                    record["can_rotate_" + name] = ct.can_rotate(direction)
                except Exception as error:
                    record["can_rotate_" + name] = "ERR:" + type(error).__name__
            try:
                record["attackable"] = [
                    [t.x - position.x, t.y - position.y] for t in ct.get_attackable_tiles()
                ]
            except Exception as error:
                record["attackable"] = "ERR:" + type(error).__name__
            try:
                record["gunner_target"] = str(ct.get_gunner_target())
            except Exception as error:
                record["gunner_target"] = "ERR:" + type(error).__name__
            emit(record)
