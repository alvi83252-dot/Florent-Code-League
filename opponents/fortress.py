"""Opponent: Fortress — heavy gunner/sentinel ring, then slow push."""

from __future__ import annotations

import random

from fcode import Controller, Direction, EntityType, Environment, GameConstants, Position

DIRECTIONS = [d for d in Direction if d != Direction.CENTRE]
CARDINALS = [Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST]

SLOT_CORE_X, SLOT_CORE_Y, SLOT_HARV, SLOT_ORE, SLOT_GUNS = 0, 1, 2, 3, 4
MAX_BUILDERS = 5


def pack_pos(pos: Position) -> int:
    return ((pos.x + 1) << 16) | (pos.y + 1)


def unpack_pos(val: int) -> Position | None:
    if val == 0:
        return None
    return Position((val >> 16) - 1, (val & 0xFFFF) - 1)


def nearest_cardinal(d: Direction) -> Direction:
    return {
        Direction.NORTH: Direction.NORTH,
        Direction.NORTHEAST: Direction.NORTH,
        Direction.EAST: Direction.EAST,
        Direction.SOUTHEAST: Direction.EAST,
        Direction.SOUTH: Direction.SOUTH,
        Direction.SOUTHWEST: Direction.SOUTH,
        Direction.WEST: Direction.WEST,
        Direction.NORTHWEST: Direction.WEST,
        Direction.CENTRE: Direction.NORTH,
    }[d]


class Player:
    def __init__(self) -> None:
        self.num_spawned = 0
        self.target: Position | None = None
        self.last_pos: Position | None = None
        self.stuck = 0
        self.core_pos: Position | None = None
        self.role = None

    def run(self, ct: Controller) -> None:
        et = ct.get_entity_type()
        if et == EntityType.CORE:
            self._core(ct)
        elif et == EntityType.BUILDER_BOT:
            self._builder(ct)
        elif et == EntityType.GUNNER:
            t = ct.get_gunner_target()
            if t is not None and ct.can_fire(t):
                ct.fire(t)
            elif ct.can_act() and ct.get_global_resources() > 80:
                me = ct.get_position()
                my = ct.get_team()
                for eid in ct.get_nearby_entities():
                    try:
                        if ct.get_team(eid) != my:
                            face = me.direction_to(ct.get_position(eid))
                            if face != Direction.CENTRE and ct.can_rotate(face):
                                ct.rotate(face)
                                return
                    except Exception:
                        pass
        elif et == EntityType.SENTINEL:
            if not ct.can_act():
                return
            my = ct.get_team()
            for eid in ct.get_nearby_entities():
                try:
                    if ct.get_team(eid) != my:
                        p = ct.get_position(eid)
                        if ct.can_fire(p):
                            ct.fire(p)
                            return
                except Exception:
                    pass

    def _core(self, ct: Controller) -> None:
        pos = ct.get_position()
        ct.write_store(SLOT_CORE_X, pos.x)
        ct.write_store(SLOT_CORE_Y, pos.y)
        ammo = ct.get_global_ammo()
        if ammo < 36:
            spare = ct.get_global_resources() - 40
            amt = min(36 - ammo, max(0, spare))
            if amt > 0 and ct.can_convert_ammo(amt):
                ct.convert_ammo(amt)
        if self.num_spawned >= MAX_BUILDERS or not ct.can_act():
            return
        want = 3 if ct.read_store(SLOT_HARV) < 3 else MAX_BUILDERS
        if self.num_spawned >= want:
            return
        if ct.get_global_resources() < ct.get_builder_bot_cost():
            return
        dirs = list(DIRECTIONS)
        random.shuffle(dirs)
        for d in dirs:
            sp = pos.add(d)
            if ct.can_spawn(sp):
                ct.spawn_builder(sp)
                self.num_spawned += 1
                return

    def _builder(self, ct: Controller) -> None:
        pos = ct.get_position()
        if self.core_pos is None:
            x, y = ct.read_store(SLOT_CORE_X), ct.read_store(SLOT_CORE_Y)
            if x or y:
                self.core_pos = Position(x, y)
        if self.role is None:
            self.role = "eco" if (ct.read_store(4) if False else ct.get_id() % 5) < 3 else "def"
            # Stable-ish split using store claim
            rid = ct.read_store(5)
            ct.write_store(5, rid + 1)
            self.role = "eco" if rid <= 2 else "def"

        if self.last_pos == pos:
            self.stuck += 1
        else:
            self.stuck = 0
        self.last_pos = pos

        harv = ct.read_store(SLOT_HARV)
        if ct.can_act() and ct.get_global_resources() >= ct.get_harvester_cost():
            for d in DIRECTIONS:
                bp = pos.add(d)
                if ct.can_build_harvester(bp):
                    ct.build_harvester(bp)
                    ct.write_store(SLOT_HARV, harv + 1)
                    if self.core_pos and ct.can_act():
                        face = nearest_cardinal(bp.direction_to(self.core_pos))
                        cp = bp.add(face)
                        if ct.can_build_conveyor(cp, face):
                            ct.build_conveyor(cp, face)
                    self.target = None
                    break

        if ct.can_act() and (self.role == "def" or harv >= 3) and self.core_pos:
            if pos.distance_squared(self.core_pos) <= 22 and ct.get_global_resources() >= ct.get_gunner_cost() + 20:
                face = pos.direction_to(self.core_pos).opposite()
                if face == Direction.CENTRE:
                    face = random.choice(DIRECTIONS)
                for d in DIRECTIONS:
                    bp = pos.add(d)
                    if ct.read_store(SLOT_GUNS) < 6 and ct.can_build_gunner(bp, face):
                        ct.build_gunner(bp, face)
                        ct.write_store(SLOT_GUNS, ct.read_store(SLOT_GUNS) + 1)
                        break
                    if ct.read_store(SLOT_GUNS) >= 2 and ct.can_build_sentinel(bp, face):
                        if ct.get_global_resources() >= ct.get_sentinel_cost() + 25:
                            ct.build_sentinel(bp, face)
                            break

        if ct.can_act() and ct.get_global_resources() >= 1:
            for d in DIRECTIONS:
                if ct.can_heal(pos.add(d)):
                    ct.heal(pos.add(d))
                    break

        if ct.get_move_cooldown() == 0:
            if self.target is None or pos == self.target or self.stuck >= 3:
                self.target = self._pick(ct)
                self.stuck = 0
            if self.target:
                desired = pos.cardinal_direction_to(self.target)
                perp = [d for d in CARDINALS if d not in (desired, desired.opposite())]
                random.shuffle(perp)
                for d in [desired, *perp, desired.opposite()]:
                    if d == Direction.CENTRE:
                        continue
                    nxt = pos.add(d)
                    if ct.is_tile_empty(nxt) and self.core_pos and ct.can_act():
                        face = nearest_cardinal(nxt.direction_to(self.core_pos))
                        if ct.can_build_conveyor(nxt, face) and ct.get_global_resources() >= ct.get_conveyor_cost() + 20:
                            ct.build_conveyor(nxt, face)
                    if ct.can_move(d):
                        ct.move(d)
                        break

        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                ct.write_store(SLOT_ORE, pack_pos(tile))
                break

    def _pick(self, ct: Controller) -> Position:
        pos = ct.get_position()
        harv = ct.read_store(SLOT_HARV)
        best, best_d = None, 10**9
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                d = pos.distance_squared(tile)
                if d < best_d:
                    best, best_d = tile, d
        if best and (self.role == "eco" or harv < 4):
            return best
        if self.role == "def" and self.core_pos:
            if pos.distance_squared(self.core_pos) > 10:
                return self.core_pos
            enemy = Position(ct.get_map_width() - 1 - self.core_pos.x, ct.get_map_height() - 1 - self.core_pos.y)
            return Position(
                self.core_pos.x + max(-3, min(3, enemy.x - self.core_pos.x)),
                self.core_pos.y + max(-3, min(3, enemy.y - self.core_pos.y)),
            )
        shared = unpack_pos(ct.read_store(SLOT_ORE))
        if shared:
            return shared
        w, h = ct.get_map_width(), ct.get_map_height()
        return Position(random.randrange(w), random.randrange(h))
