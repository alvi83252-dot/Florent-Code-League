"""Opponent: Aggressor — early gunners + mid-map push to pressure cores."""

from __future__ import annotations

import random

from fcode import Controller, Direction, EntityType, Environment, Position

DIRECTIONS = [d for d in Direction if d != Direction.CENTRE]
CARDINALS = [Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST]

SLOT_CORE_X, SLOT_CORE_Y, SLOT_HARV, SLOT_ORE = 0, 1, 2, 3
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
        self.role_id = None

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
        elif et == EntityType.SENTINEL:
            if ct.can_act():
                my = ct.get_team()
                for eid in ct.get_nearby_entities():
                    try:
                        if ct.get_team(eid) != my and ct.can_fire(ct.get_position(eid)):
                            ct.fire(ct.get_position(eid))
                            return
                    except Exception:
                        pass

    def _core(self, ct: Controller) -> None:
        pos = ct.get_position()
        ct.write_store(SLOT_CORE_X, pos.x)
        ct.write_store(SLOT_CORE_Y, pos.y)
        if ct.get_global_ammo() < 28:
            spare = ct.get_global_resources() - 30
            amt = min(28 - ct.get_global_ammo(), max(0, spare))
            if amt and ct.can_convert_ammo(amt):
                ct.convert_ammo(amt)
        if self.num_spawned >= MAX_BUILDERS or not ct.can_act():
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
        if self.role_id is None:
            self.role_id = ct.read_store(5)
            ct.write_store(5, self.role_id + 1)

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

        # After 2 harvesters, attackers push and plant forward gunners.
        attacking = self.role_id is not None and self.role_id >= 3 and harv >= 2
        if ct.can_act() and attacking and ct.get_global_resources() >= ct.get_gunner_cost() + 10:
            enemy = self._enemy(ct)
            face = pos.direction_to(enemy) if enemy else random.choice(DIRECTIONS)
            if face == Direction.CENTRE:
                face = random.choice(DIRECTIONS)
            for d in DIRECTIONS:
                bp = pos.add(d)
                if ct.can_build_gunner(bp, face):
                    ct.build_gunner(bp, face)
                    break
                if ct.can_build_sentinel(bp, face) and ct.get_global_resources() >= ct.get_sentinel_cost() + 20:
                    ct.build_sentinel(bp, face)
                    break

        # Sabotage
        if ct.can_act() and ct.get_global_resources() >= 2:
            my = ct.get_team()
            for d in CARDINALS:
                check = pos.add(d)
                bid = ct.get_tile_building_id(check)
                if bid is not None:
                    try:
                        if ct.get_team(bid) != my and ct.can_fire(check):
                            ct.fire(check)
                            break
                    except Exception:
                        pass

        if ct.get_move_cooldown() == 0:
            if self.target is None or pos == self.target or self.stuck >= 3:
                self.target = self._pick(ct, attacking)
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
                        if ct.can_build_conveyor(nxt, face) and ct.get_global_resources() >= ct.get_conveyor_cost() + 15:
                            ct.build_conveyor(nxt, face)
                    if ct.can_move(d):
                        ct.move(d)
                        break

        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                ct.write_store(SLOT_ORE, pack_pos(tile))
                break

    def _enemy(self, ct: Controller) -> Position | None:
        if self.core_pos is None:
            return None
        return Position(ct.get_map_width() - 1 - self.core_pos.x, ct.get_map_height() - 1 - self.core_pos.y)

    def _pick(self, ct: Controller, attacking: bool) -> Position:
        pos = ct.get_position()
        best, best_d = None, 10**9
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                d = pos.distance_squared(tile)
                if d < best_d:
                    best, best_d = tile, d
        if best and not attacking:
            return best
        if attacking:
            mid = Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            if pos.distance_squared(mid) > 12:
                return mid
            return self._enemy(ct) or mid
        shared = unpack_pos(ct.read_store(SLOT_ORE))
        if shared:
            return shared
        w, h = ct.get_map_width(), ct.get_map_height()
        return Position(random.randrange(w), random.randrange(h))
