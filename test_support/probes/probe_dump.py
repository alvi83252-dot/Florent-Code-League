"""Probe: dump the core's full vision as a grid so layouts can be planned."""

import json
import os

from fcode import Controller, EntityType, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_dump.jsonl")


class Player:
    def __init__(self):
        self.done = False

    def run(self, ct: Controller) -> None:
        if self.done or ct.get_entity_type() != EntityType.CORE:
            return
        self.done = True
        core = ct.get_position()
        tiles = []
        for pos in ct.get_nearby_tiles():
            tiles.append(
                {
                    "p": [pos.x, pos.y],
                    "env": ct.get_tile_env(pos).value,
                    "bld": ct.get_tile_building_id(pos),
                }
            )
        with open(LOG, "w") as handle:
            handle.write(
                json.dumps(
                    {
                        "core": [core.x, core.y],
                        "map": [ct.get_map_width(), ct.get_map_height()],
                        "tiles": tiles,
                    }
                )
                + "\n"
            )
