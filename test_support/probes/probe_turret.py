"""Probe: raw attack patterns of each turret type, per facing."""

import json
import os

from fcode import Controller, Direction, EntityType, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_turret.jsonl")


class Player:
    def __init__(self):
        self.done = False

    def run(self, ct: Controller) -> None:
        if self.done or ct.get_entity_type() != EntityType.CORE:
            return
        self.done = True
        origin = ct.get_position()
        out = {"origin": [origin.x, origin.y], "patterns": {}}
        for kind in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER):
            for facing in (Direction.NORTH, Direction.EAST, Direction.NORTHEAST):
                try:
                    tiles = ct.get_attackable_tiles_from(origin, facing, kind)
                    out["patterns"]["%s/%s" % (kind.value, facing.value)] = sorted(
                        [t.x - origin.x, t.y - origin.y] for t in tiles
                    )
                except Exception as error:
                    out["patterns"]["%s/%s" % (kind.value, facing.value)] = "ERR:%s" % type(error).__name__
        with open(LOG, "w") as handle:
            handle.write(json.dumps(out) + "\n")
