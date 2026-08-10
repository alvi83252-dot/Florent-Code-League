"""Probe: execute an exact scripted build plan and watch titanium flow.

PLAN is JSON: a list of steps, each one of
    ["goto", x, y]                 walk until standing on (x, y)
    ["harvester", x, y]            build a harvester on (x, y)
    ["barrier", x, y]              build a barrier on (x, y)
    ["conveyor", x, y, "north"]    build a conveyor on (x, y) facing north
    ["splitter", x, y, "north"]
WATCH is a JSON list of [x, y] tiles whose stored resource is logged each tick.
"""

import json
import os
from collections import deque

from fcode import Controller, Direction, EntityType, Position, Team

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_plan.jsonl")
# PLAN_A / PLAN_B let one file script both sides of a two-team experiment,
# which is required for anything about interaction (theft, denial, blocking).
PLAN = json.loads(os.environ.get("PLAN", "[]"))
PLAN_A = json.loads(os.environ.get("PLAN_A", "[]"))
PLAN_B = json.loads(os.environ.get("PLAN_B", "[]"))
WATCH = [tuple(p) for p in json.loads(os.environ.get("WATCH", "[]"))]
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


class Player:
    def __init__(self):
        self.spawned = 0
        self.index = 0
        self.stalls = 0

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            self._core(ct)
        elif kind == EntityType.BUILDER_BOT:
            self._builder(ct)

    def _core(self, ct: Controller) -> None:
        rnd = ct.get_current_round()
        if rnd % 20 == 0:
            watch = []
            for x, y in WATCH:
                pos = Position(x, y)
                # A watch tile can be outside this core's vision, which raises
                # rather than returning None. Both teams run this probe, so the
                # far core must not die on the other side's watch list.
                bid = None
                item = None
                try:
                    bid = ct.get_tile_building_id(pos)
                    if bid is not None:
                        stored = ct.get_stored_resource(bid)
                        item = stored.value if stored is not None else None
                except Exception:
                    item = "unseen"
                watch.append({"p": [x, y], "bld": bid, "item": item})
            emit(
                {
                    "t": "tick",
                    "round": rnd,
                    "res": ct.get_global_resources(),
                    "units": ct.get_unit_count(),
                    "watch": watch,
                }
            )
        if self.spawned == 0 and ct.get_action_cooldown() == 0:
            core = ct.get_position()
            for dy in range(-1, 3):
                for dx in range(-1, 3):
                    pos = Position(core.x + dx, core.y + dy)
                    if ct.can_spawn(pos):
                        ct.spawn_builder(pos)
                        self.spawned = 1
                        return

    def _plan(self, ct: Controller):
        if PLAN_A or PLAN_B:
            return PLAN_A if ct.get_team() == Team.A else PLAN_B
        return PLAN

    def _builder(self, ct: Controller) -> None:
        plan = self._plan(ct)
        if self.index >= len(plan):
            return
        step = plan[self.index]
        kind = step[0]
        pos = ct.get_position()
        target = Position(step[1], step[2])

        if kind == "goto":
            if pos == target:
                self._advance(ct, "arrived")
                return
            self._walk(ct, pos, target)
            return

        if ct.get_action_cooldown() != 0:
            return
        ok = False
        if kind == "harvester":
            ok = ct.can_build_harvester(target)
            if ok:
                ct.build_harvester(target)
        elif kind == "barrier":
            ok = ct.can_build_barrier(target)
            if ok:
                ct.build_barrier(target)
        else:
            facing = Direction(step[3])
            builder = ct.can_build_conveyor if kind == "conveyor" else ct.can_build_splitter
            maker = ct.build_conveyor if kind == "conveyor" else ct.build_splitter
            ok = builder(target, facing)
            if ok:
                maker(target, facing)
        emit(
            {
                "t": "build",
                "round": ct.get_current_round(),
                "step": step,
                "from": list(pos),
                "ok": ok,
                "res": ct.get_global_resources(),
            }
        )
        if ok:
            self._advance(ct, "built")
        else:
            self.stalls += 1
            if self.stalls > 8:
                self._advance(ct, "gave-up")

    def _advance(self, ct, why):
        self.index += 1
        self.stalls = 0
        if self.index == len(self._plan(ct)):
            emit({"t": "plan_done", "round": ct.get_current_round(), "why": why})

    def _walk(self, ct: Controller, pos: Position, target: Position) -> None:
        visible = set(ct.get_nearby_tiles())
        step = None
        if target in visible:
            queue = deque([pos])
            first = {pos: None}
            while queue:
                cur = queue.popleft()
                if cur == target:
                    step = first[cur]
                    break
                for d in CARDINALS:
                    nxt = cur.add(d)
                    if nxt in first or nxt not in visible or not ct.is_tile_passable(nxt):
                        continue
                    first[nxt] = d if cur == pos else first[cur]
                    queue.append(nxt)
        if step is None:
            candidates = [d for d in CARDINALS if ct.can_move(d)]
            if not candidates:
                return
            step = min(
                candidates,
                key=lambda d: abs(pos.add(d).x - target.x) + abs(pos.add(d).y - target.y),
            )
        if ct.can_move(step):
            ct.move(step)
