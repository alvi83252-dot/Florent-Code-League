"""Probe: harvester yield, and whether a conveyor path to the core is required.

MODE=none     build one harvester, never lay conveyors
MODE=chain    build one harvester, then lay a conveyor chain back to the core
Income above the 2.5/round passive rate is harvester yield.
"""

import json
import os
from collections import deque

from fcode import Controller, Direction, EntityType, Environment, Position

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_harvest.jsonl")
MODE = os.environ.get("MODE", "none")
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


def step_dir(a: Position, b: Position):
    dx, dy = b.x - a.x, b.y - a.y
    if (dx, dy) == (1, 0):
        return Direction.EAST
    if (dx, dy) == (-1, 0):
        return Direction.WEST
    if (dx, dy) == (0, 1):
        return Direction.SOUTH
    if (dx, dy) == (0, -1):
        return Direction.NORTH
    return None


class Player:
    def __init__(self):
        self.spawned = 0
        self.core = None
        self.trail = []
        self.phase = "seek"
        self.harvester = None
        self.chain_i = None

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            self._core(ct)
        elif kind == EntityType.BUILDER_BOT:
            self._builder(ct)

    def _core(self, ct: Controller) -> None:
        core = ct.get_position()
        ct.write_store(0, core.x + 1)
        ct.write_store(1, core.y + 1)
        rnd = ct.get_current_round()
        if rnd % 20 == 0:
            emit(
                {
                    "t": "tick",
                    "round": rnd,
                    "res": ct.get_global_resources(),
                    "units": ct.get_unit_count(),
                    "scale": ct.get_scale_percent(),
                }
            )
        if self.spawned == 0 and ct.get_action_cooldown() == 0:
            for dy in range(-1, 3):
                for dx in range(-1, 3):
                    pos = Position(core.x + dx, core.y + dy)
                    if ct.can_spawn(pos):
                        ct.spawn_builder(pos)
                        self.spawned = 1
                        return

    def _builder(self, ct: Controller) -> None:
        pos = ct.get_position()
        if self.core is None:
            self.core = Position(ct.read_store(0) - 1, ct.read_store(1) - 1)
            self.trail = [pos]

        if self.phase == "seek":
            adjacent = [
                pos.add(d)
                for d in CARDINALS
                if ct.get_tile_env(pos.add(d)) == Environment.ORE_TITANIUM
                and ct.get_tile_building_id(pos.add(d)) is None
            ]
            if adjacent and ct.can_build_harvester(adjacent[0]):
                ct.build_harvester(adjacent[0])
                self.harvester = adjacent[0]
                emit(
                    {
                        "t": "harvester",
                        "round": ct.get_current_round(),
                        "at": list(adjacent[0]),
                        "builder": list(pos),
                        "core": list(self.core),
                        "trail_len": len(self.trail),
                        "res": ct.get_global_resources(),
                    }
                )
                self.phase = "chain" if MODE == "chain" else "idle"
                self.chain_i = len(self.trail) - 1
                return
            self._walk_to_ore(ct, pos)
            return

        if self.phase == "chain":
            self._lay_chain(ct, pos)

    def _walk_to_ore(self, ct: Controller, pos: Position) -> None:
        visible = set(ct.get_nearby_tiles())
        targets = {
            t
            for t in visible
            if ct.get_tile_env(t) == Environment.ORE_TITANIUM and ct.get_tile_building_id(t) is None
        }
        goals = {t.add(d) for t in targets for d in CARDINALS} if targets else set()
        step = self._bfs(ct, pos, goals, visible)
        if step is None:
            far = Position(ct.get_map_width() - 2 - self.core.x, ct.get_map_height() - 2 - self.core.y)
            step = min(
                (d for d in CARDINALS if ct.can_move(d)),
                key=lambda d: abs(pos.add(d).x - far.x) + abs(pos.add(d).y - far.y),
                default=None,
            )
        if step is not None and ct.can_move(step):
            ct.move(step)
            self.trail.append(ct.get_position())

    def _bfs(self, ct, start, goals, visible):
        if not goals & visible:
            return None
        queue = deque([start])
        first = {start: None}
        while queue:
            cur = queue.popleft()
            if cur in goals:
                return first[cur]
            for d in CARDINALS:
                nxt = cur.add(d)
                if nxt in first or nxt not in visible or not ct.is_tile_passable(nxt):
                    continue
                first[nxt] = d if cur == start else first[cur]
                queue.append(nxt)
        return None

    def _lay_chain(self, ct: Controller, pos: Position) -> None:
        """Walk the recorded trail back, converting it into conveyors."""
        if self.chain_i is None or self.chain_i <= 0:
            self.phase = "idle"
            emit({"t": "chain_done", "round": ct.get_current_round(), "res": ct.get_global_resources()})
            return
        here = self.trail[self.chain_i]
        prev = self.trail[self.chain_i - 1]
        if pos != here:
            d = step_dir(pos, here)
            if d and ct.can_move(d):
                ct.move(d)
            return
        # Build the conveyor on our own tile? Not allowed - build on prev,
        # facing from prev toward the tile after it (i.e. toward the core).
        facing = step_dir(prev, here)
        if facing is None:
            self.chain_i -= 1
            return
        # We stand on `here`; conveyor at `prev` must face TOWARD the core,
        # which is the direction from prev to the next node closer to core.
        if self.chain_i - 2 >= 0:
            onward = step_dir(prev, self.trail[self.chain_i - 2])
        else:
            onward = step_dir(prev, self.core)
        if onward is None:
            onward = facing.opposite()
        if ct.get_tile_building_id(prev) is None and ct.can_build_conveyor(prev, onward):
            ct.build_conveyor(prev, onward)
            return
        d = step_dir(pos, prev)
        if d and ct.can_move(d):
            ct.move(d)
            self.chain_i -= 1
