"""Probe: can we siphon an enemy harvester by parking our own conveyor by it?

Conveyors accept input from any side (measured). If that is team-agnostic, a
single conveyor placed beside an enemy harvester would divert its output into
our network -- stealing income rather than merely denying it.

Both roles live in this one file because ``fcode run`` shares a process:

* Team A is the victim. It builds a harvester on the nearest ore and a belt
  home, so the harvester is definitely producing.
* Team B is the thief. It walks toward A, finds an enemy harvester, parks one
  conveyor beside it, and then reports whether that conveyor ever holds
  titanium.

A non-empty ``stored`` on the thief tile proves the siphon works.
"""

import json
import os
from collections import deque

from fcode import Controller, Direction, EntityType, Environment, Position, Team

LOG = os.environ.get("PROBE_LOG", "/tmp/probe_steal.jsonl")
# STEAL=0 disables the thief so the victim's income can be measured clean.
STEAL = os.environ.get("STEAL", "1") == "1"
CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)


def emit(record):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(record) + "\n")


def step_dir(a: Position, b: Position):
    dx, dy = b.x - a.x, b.y - a.y
    return {(1, 0): Direction.EAST, (-1, 0): Direction.WEST,
            (0, 1): Direction.SOUTH, (0, -1): Direction.NORTH}.get((dx, dy))


class Player:
    def __init__(self):
        self.spawned = 0
        self.core = None
        self.trail = []
        self.phase = "seek"
        self.chain = None
        self.thief_tile = None
        self.reported = 0

    def run(self, ct: Controller) -> None:
        try:
            kind = ct.get_entity_type()
            if kind == EntityType.CORE:
                self._core(ct)
            elif kind == EntityType.BUILDER_BOT:
                if ct.get_team() == Team.A:
                    self._victim(ct)
                else:
                    self._thief(ct)
        except Exception:
            return

    def _core(self, ct: Controller) -> None:
        core = ct.get_position()
        ct.write_store(0, core.x + 1)
        ct.write_store(1, core.y + 1)
        if self.spawned < 2 and ct.get_action_cooldown() == 0:
            for dy in range(-1, 3):
                for dx in range(-1, 3):
                    if 0 <= dx <= 1 and 0 <= dy <= 1:
                        continue
                    site = Position(core.x + dx, core.y + dy)
                    if ct.can_spawn(site):
                        ct.spawn_builder(site)
                        self.spawned += 1
                        return
        # Report the thief tile's contents from the Core, which sees it only
        # if close; the thief reports too.
        return

    # ------------------------------------------------------------------

    def _victim(self, ct: Controller) -> None:
        """Build one connected harvester so there is income worth stealing."""

        pos = ct.get_position()
        if self.core is None:
            self.core = Position(ct.read_store(0) - 1, ct.read_store(1) - 1)
            self.trail = [pos]
        if self.phase == "seek":
            for direction in CARDINALS:
                ore = pos.add(direction)
                try:
                    if (
                        ct.get_tile_env(ore) == Environment.ORE_TITANIUM
                        and ct.get_tile_building_id(ore) is None
                        and ct.can_build_harvester(ore)
                    ):
                        ct.build_harvester(ore)
                        emit({"e": "victim_harvester", "at": list(ore), "round": ct.get_current_round()})
                        self.phase = "belt"
                        self.chain = len(self.trail) - 1
                        return
                except Exception:
                    continue
            self._walk_to_ore(ct, pos)
            return
        if self.phase == "belt":
            self._lay(ct, pos)

    def _walk_to_ore(self, ct: Controller, pos: Position) -> None:
        visible = set(ct.get_nearby_tiles())
        goals = set()
        for tile in visible:
            try:
                if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                    goals.update(tile.add(d) for d in CARDINALS)
            except Exception:
                continue
        step = self._bfs(ct, pos, goals, visible)
        if step is None:
            step = next((d for d in CARDINALS if ct.can_move(d)), None)
        if step is not None and ct.can_move(step):
            ct.move(step)
            self.trail.append(ct.get_position())

    def _bfs(self, ct, start, goals, visible):
        if not goals & visible:
            return None
        q = deque([start]); first = {start: None}
        while q:
            cur = q.popleft()
            if cur in goals:
                return first[cur]
            for d in CARDINALS:
                nxt = cur.add(d)
                if nxt in first or nxt not in visible:
                    continue
                try:
                    if not ct.is_tile_passable(nxt):
                        continue
                except Exception:
                    continue
                first[nxt] = d if cur == start else first[cur]
                q.append(nxt)
        return None

    def _lay(self, ct: Controller, pos: Position) -> None:
        if self.chain is None or self.chain <= 0:
            return
        here = self.trail[self.chain]
        prev = self.trail[self.chain - 1]
        if pos != here:
            d = step_dir(pos, here)
            if d and ct.can_move(d):
                ct.move(d)
            return
        onward = step_dir(prev, self.trail[self.chain - 2]) if self.chain >= 2 else step_dir(prev, self.core)
        if onward and ct.get_tile_building_id(prev) is None and ct.can_build_conveyor(prev, onward):
            ct.build_conveyor(prev, onward)
            return
        d = step_dir(pos, prev)
        if d and ct.can_move(d):
            ct.move(d)
            self.chain -= 1

    # ------------------------------------------------------------------

    def _thief(self, ct: Controller) -> None:
        """Park one conveyor beside an enemy harvester and watch it."""

        if not STEAL:
            return
        pos = ct.get_position()
        if self.core is None:
            self.core = Position(ct.read_store(0) - 1, ct.read_store(1) - 1)

        if self.thief_tile is not None:
            if ct.get_current_round() % 20 == 0 and self.reported < 12:
                self.reported += 1
                stored = None
                try:
                    bid = ct.get_tile_building_id(self.thief_tile)
                    if bid is not None:
                        res = ct.get_stored_resource(bid)
                        stored = res.value if res is not None else None
                except Exception as error:
                    stored = "ERR:" + type(error).__name__
                emit({
                    "e": "thief_watch", "round": ct.get_current_round(),
                    "tile": list(self.thief_tile), "stored": stored,
                    "our_collected_hint": ct.get_global_resources(),
                })
            return

        own = ct.get_team()
        victim = None
        for tile in ct.get_nearby_tiles():
            try:
                bid = ct.get_tile_building_id(tile)
                if (
                    bid is not None
                    and ct.get_team(bid) != own
                    and ct.get_entity_type(bid) == EntityType.HARVESTER
                ):
                    victim = tile
                    break
            except Exception:
                continue

        if victim is not None and ct.get_action_cooldown() == 0:
            for direction in CARDINALS:
                site = victim.add(direction)
                if abs(site.x - pos.x) + abs(site.y - pos.y) != 1:
                    continue
                away = site.direction_to(self.core)
                if away == Direction.CENTRE:
                    away = Direction.NORTH
                if ct.can_build_conveyor(site, away):
                    ct.build_conveyor(site, away)
                    self.thief_tile = site
                    emit({
                        "e": "thief_placed", "round": ct.get_current_round(),
                        "beside_enemy_harvester": list(victim), "our_conveyor": list(site),
                    })
                    return

        target = victim or Position(
            ct.get_map_width() - 2 - self.core.x, ct.get_map_height() - 2 - self.core.y
        )
        order = sorted(CARDINALS, key=lambda d: abs(pos.add(d).x - target.x) + abs(pos.add(d).y - target.y))
        for direction in order:
            if ct.can_move(direction):
                ct.move(direction)
                return
