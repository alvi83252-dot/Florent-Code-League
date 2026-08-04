"""Florent Code League — competitive bot for the real fcode API.

Lesson from the starter: titanium_collected only climbs when ore is harvested
AND conveyor chains deliver stacks to the core. This bot rushes harvesters,
paves a corridor home (not the whole map), then layers gunners/sentinels and
sends a strike builder.
"""

from __future__ import annotations

import random

from fcode import Controller, Direction, EntityType, Environment, GameConstants, Position

DIRECTIONS = [d for d in Direction if d != Direction.CENTRE]
CARDINALS = [Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST]

SLOT_CORE_X = 0
SLOT_CORE_Y = 1
SLOT_HARVESTER_COUNT = 2
SLOT_ORE_LOCATION = 3
SLOT_GUNNER_COUNT = 4
SLOT_ROLE_CLAIM = 5
SLOT_ATTACK_STAGE = 6
SLOT_THREAT = 7
SLOT_SENTINEL_COUNT = 8
SLOT_CONVEYOR_COUNT = 9

MAX_BUILDERS = 5
TARGET_HARVESTERS = 5
DEFENSE_HARVESTERS = 3
ATTACK_HARVESTERS = 4
ATTACK_GUNNERS = 2
MAX_GUNNERS = 5
MAX_SENTINELS = 2
MAX_CONVEYORS = 55
AMMO_PEACE = 20
AMMO_THREAT = 44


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
        self.role_id: int | None = None
        self.explore_i = 0
        self.local_stage = 0
        self.pave_home = False  # after placing a harvester, pave while walking home

    def run(self, ct: Controller) -> None:
        etype = ct.get_entity_type()
        if etype == EntityType.CORE:
            self._run_core(ct)
        elif etype == EntityType.BUILDER_BOT:
            self._run_builder(ct)
        elif etype == EntityType.GUNNER:
            self._run_gunner(ct)
        elif etype == EntityType.SENTINEL:
            self._run_sentinel(ct)

    # ==================================================================
    # Core
    # ==================================================================

    def _run_core(self, ct: Controller) -> None:
        pos = ct.get_position()
        ct.write_store(SLOT_CORE_X, pos.x)
        ct.write_store(SLOT_CORE_Y, pos.y)

        threat = self._sense_threat(ct, pos)
        ct.write_store(SLOT_THREAT, 1 if threat else 0)

        target_ammo = AMMO_THREAT if threat else AMMO_PEACE
        ammo = ct.get_global_ammo()
        if ammo < target_ammo:
            reserve = ct.get_builder_bot_cost() if self.num_spawned < 3 else ct.get_harvester_cost()
            spare = ct.get_global_resources() - reserve
            amount = min(target_ammo - ammo, max(0, spare))
            if amount > 0 and ct.can_convert_ammo(amount):
                ct.convert_ammo(amount)

        harv = ct.read_store(SLOT_HARVESTER_COUNT)
        guns = ct.read_store(SLOT_GUNNER_COUNT)
        stage = ct.read_store(SLOT_ATTACK_STAGE)
        if harv >= ATTACK_HARVESTERS and guns >= ATTACK_GUNNERS and stage < 1:
            ct.write_store(SLOT_ATTACK_STAGE, 1)
        elif stage >= 1 and ct.get_current_round() % 50 == 0 and stage < 3:
            ct.write_store(SLOT_ATTACK_STAGE, min(3, stage + 1))

        if self.num_spawned >= MAX_BUILDERS or not ct.can_act():
            return

        want = 3
        if harv >= 1:
            want = 4
        if harv >= DEFENSE_HARVESTERS or threat:
            want = MAX_BUILDERS
        if self.num_spawned >= want:
            return
        if ct.get_global_resources() < ct.get_builder_bot_cost():
            return

        dirs = list(DIRECTIONS)
        random.shuffle(dirs)
        for d in dirs:
            spawn_pos = pos.add(d)
            if ct.can_spawn(spawn_pos):
                ct.spawn_builder(spawn_pos)
                self.num_spawned += 1
                return

    def _sense_threat(self, ct: Controller, core: Position) -> bool:
        my = ct.get_team()
        for eid in ct.get_nearby_entities():
            try:
                if ct.get_team(eid) == my:
                    continue
                if ct.get_entity_type(eid) in (
                    EntityType.BUILDER_BOT,
                    EntityType.GUNNER,
                    EntityType.SENTINEL,
                    EntityType.CORE,
                ):
                    if core.distance_squared(ct.get_position(eid)) <= 36:
                        return True
            except Exception:
                continue
        return False

    # ==================================================================
    # Builder
    # ==================================================================

    def _run_builder(self, ct: Controller) -> None:
        pos = ct.get_position()
        if self.core_pos is None:
            self._read_core_pos(ct)
        if self.role_id is None:
            # Core spawns at most one bot/round, so claims do not collide.
            rid = ct.read_store(SLOT_ROLE_CLAIM)
            ct.write_store(SLOT_ROLE_CLAIM, rid + 1)
            self.role_id = rid

        if self.last_pos == pos:
            self.stuck += 1
        else:
            self.stuck = 0
        self.last_pos = pos

        role = self._role()
        harv = ct.read_store(SLOT_HARVESTER_COUNT)
        force_eco = harv < TARGET_HARVESTERS

        if ct.can_act():
            self._try_sabotage(ct)

        if ct.can_act():
            if self._try_build_harvester(ct):
                # Stay in the ore field — only the adjacent output conveyor is required
                # immediately. Further chain links are laid opportunistically while moving.
                self.target = None
            elif force_eco or role == "economy":
                pass
            elif role == "defense":
                if not self._try_build_gunner(ct):
                    if not self._try_build_sentinel(ct):
                        self._try_build_barrier(ct)
            else:
                if max(ct.read_store(SLOT_ATTACK_STAGE), self.local_stage) >= 1:
                    self._try_build_forward_turret(ct)
                else:
                    self._try_build_gunner(ct)

        if ct.can_act():
            self._try_heal(ct)

        self._move(ct, "economy" if force_eco else role)
        self._share_ore(ct)

    def _role(self) -> str:
        rid = self.role_id or 0
        if rid <= 2:
            return "economy"
        if rid == 3:
            return "defense"
        return "strike"

    def _read_core_pos(self, ct: Controller) -> None:
        x = ct.read_store(SLOT_CORE_X)
        y = ct.read_store(SLOT_CORE_Y)
        if x > 0 or y > 0:
            self.core_pos = Position(x, y)

    def _try_build_harvester(self, ct: Controller) -> bool:
        cost = ct.get_harvester_cost()
        if ct.get_global_resources() < cost:
            return False
        pos = ct.get_position()
        for d in DIRECTIONS:
            build_pos = pos.add(d)
            if ct.can_build_harvester(build_pos):
                ct.build_harvester(build_pos)
                ct.write_store(SLOT_HARVESTER_COUNT, ct.read_store(SLOT_HARVESTER_COUNT) + 1)
                if ct.can_act():
                    self._place_output_conveyor(ct, build_pos)
                return True
        return False

    def _place_output_conveyor(self, ct: Controller, harvester_pos: Position) -> None:
        if self.core_pos is None:
            return
        if ct.read_store(SLOT_CONVEYOR_COUNT) >= MAX_CONVEYORS:
            return
        if ct.get_global_resources() < ct.get_conveyor_cost():
            return
        facing = nearest_cardinal(harvester_pos.direction_to(self.core_pos))
        conv_pos = harvester_pos.add(facing)
        if ct.can_build_conveyor(conv_pos, facing):
            ct.build_conveyor(conv_pos, facing)
            ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)

    def _pave_step_toward_core(self, ct: Controller) -> bool:
        """Lay one conveyor on / toward the next tile closer to the core."""
        if self.core_pos is None:
            return False
        if ct.read_store(SLOT_CONVEYOR_COUNT) >= MAX_CONVEYORS:
            return False
        if ct.get_global_resources() < ct.get_conveyor_cost() + 10:
            return False
        pos = ct.get_position()
        facing = nearest_cardinal(pos.direction_to(self.core_pos))
        if facing == Direction.CENTRE:
            return False
        # Prefer paving the tile we stand on is impossible (occupied by us as bot
        # but building under bot allows conveyors in some engines). Starter paves
        # the *next* tile before moving onto it.
        step = pos.add(facing)
        if ct.is_tile_empty(step) and ct.can_build_conveyor(step, facing):
            ct.build_conveyor(step, facing)
            ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)
            return True
        # Also try current tile if empty of buildings (bot may stand on empty).
        if ct.get_tile_building_id(pos) is None and ct.can_build_conveyor(pos, facing):
            ct.build_conveyor(pos, facing)
            ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)
            return True
        return False

    def _try_build_gunner(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_HARVESTER_COUNT) < DEFENSE_HARVESTERS:
            return False
        if ct.read_store(SLOT_GUNNER_COUNT) >= MAX_GUNNERS:
            return False
        if self.core_pos is None or ct.get_position().distance_squared(self.core_pos) > 20:
            return False
        if ct.get_global_resources() < ct.get_gunner_cost() + 15:
            return False
        pos = ct.get_position()
        facing = pos.direction_to(self.core_pos).opposite()
        if facing == Direction.CENTRE:
            facing = random.choice(DIRECTIONS)
        for build_pos in sorted((pos.add(d) for d in DIRECTIONS), key=lambda p: -p.distance_squared(self.core_pos)):
            if ct.can_build_gunner(build_pos, facing):
                ct.build_gunner(build_pos, facing)
                ct.write_store(SLOT_GUNNER_COUNT, ct.read_store(SLOT_GUNNER_COUNT) + 1)
                return True
        return False

    def _try_build_sentinel(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_GUNNER_COUNT) < 2:
            return False
        if ct.read_store(SLOT_SENTINEL_COUNT) >= MAX_SENTINELS:
            return False
        if self.core_pos is None or ct.get_position().distance_squared(self.core_pos) > 18:
            return False
        if ct.get_global_resources() < ct.get_sentinel_cost() + 25:
            return False
        pos = ct.get_position()
        facing = pos.direction_to(self.core_pos).opposite()
        if facing == Direction.CENTRE:
            facing = random.choice(DIRECTIONS)
        for d in DIRECTIONS:
            build_pos = pos.add(d)
            if ct.can_build_sentinel(build_pos, facing):
                ct.build_sentinel(build_pos, facing)
                ct.write_store(SLOT_SENTINEL_COUNT, ct.read_store(SLOT_SENTINEL_COUNT) + 1)
                return True
        return False

    def _try_build_barrier(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_GUNNER_COUNT) < 3:
            return False
        if ct.get_global_resources() < ct.get_barrier_cost() + 40:
            return False
        pos = ct.get_position()
        for d in CARDINALS:
            build_pos = pos.add(d)
            if ct.can_build_barrier(build_pos):
                ct.build_barrier(build_pos)
                return True
        return False

    def _try_build_forward_turret(self, ct: Controller) -> bool:
        enemy = self._enemy_core(ct)
        if enemy is None:
            return False
        pos = ct.get_position()
        facing = pos.direction_to(enemy)
        if facing == Direction.CENTRE:
            return False
        if ct.get_global_resources() >= ct.get_gunner_cost() + 20:
            for d in DIRECTIONS:
                p = pos.add(d)
                if p.distance_squared(enemy) <= pos.distance_squared(enemy) and ct.can_build_gunner(p, facing):
                    ct.build_gunner(p, facing)
                    ct.write_store(SLOT_GUNNER_COUNT, ct.read_store(SLOT_GUNNER_COUNT) + 1)
                    self.local_stage = max(self.local_stage, 2)
                    return True
        if ct.get_global_resources() >= ct.get_sentinel_cost() + 25:
            for d in DIRECTIONS:
                p = pos.add(d)
                if ct.can_build_sentinel(p, facing):
                    ct.build_sentinel(p, facing)
                    ct.write_store(SLOT_SENTINEL_COUNT, ct.read_store(SLOT_SENTINEL_COUNT) + 1)
                    self.local_stage = max(self.local_stage, 3)
                    return True
        return False

    def _try_heal(self, ct: Controller) -> None:
        if ct.get_global_resources() < 1:
            return
        pos = ct.get_position()
        for d in DIRECTIONS:
            check = pos.add(d)
            if ct.can_heal(check):
                ct.heal(check)
                return

    def _try_sabotage(self, ct: Controller) -> bool:
        if ct.get_global_resources() < GameConstants.BUILDER_BOT_ATTACK_COST:
            return False
        pos = ct.get_position()
        my = ct.get_team()
        for d in CARDINALS:
            check = pos.add(d)
            bid = ct.get_tile_building_id(check)
            if bid is None:
                continue
            try:
                if ct.get_team(bid) != my and ct.can_fire(check):
                    ct.fire(check)
                    return True
            except Exception:
                continue
        return False

    # --- movement ---

    def _move(self, ct: Controller, role: str) -> None:
        if ct.get_move_cooldown() != 0:
            return
        pos = ct.get_position()
        if self.target is None or pos == self.target or self.stuck >= 3:
            self.target = self._pick_target(ct, role)
            self.stuck = 0
        if self.target is None:
            return

        desired = pos.cardinal_direction_to(self.target)
        if desired == Direction.CENTRE:
            return
        perp = [d for d in CARDINALS if d not in (desired, desired.opposite())]
        random.shuffle(perp)
        for d in [desired, *perp, desired.opposite()]:
            if self._try_move(ct, d):
                return

    def _try_move(self, ct: Controller, d: Direction) -> bool:
        if d == Direction.CENTRE:
            return False
        pos = ct.get_position()
        next_pos = pos.add(d)

        # Starter-style paving: every empty step gets a conveyor facing the core.
        # Cap total conveyors so cost scaling does not explode.
        if (
            self.core_pos is not None
            and ct.can_act()
            and ct.is_tile_empty(next_pos)
            and ct.read_store(SLOT_CONVEYOR_COUNT) < MAX_CONVEYORS
            and ct.get_global_resources() >= ct.get_conveyor_cost() + ct.get_harvester_cost()
        ):
            facing = nearest_cardinal(next_pos.direction_to(self.core_pos))
            if ct.can_build_conveyor(next_pos, facing):
                ct.build_conveyor(next_pos, facing)
                ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)

        if ct.can_move(d):
            ct.move(d)
            return True
        return False

    def _pick_target(self, ct: Controller, role: str) -> Position:
        pos = ct.get_position()
        ore = self._nearest_ore(ct)
        harv = ct.read_store(SLOT_HARVESTER_COUNT)

        if ore is not None and (role == "economy" or harv < TARGET_HARVESTERS):
            return ore

        if role == "defense" and self.core_pos is not None:
            if pos.distance_squared(self.core_pos) > 8:
                return self.core_pos
            enemy = self._enemy_core(ct) or Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            dx = max(-3, min(3, enemy.x - self.core_pos.x))
            dy = max(-3, min(3, enemy.y - self.core_pos.y))
            if dx == 0 and dy == 0:
                dx = 3
            return Position(self.core_pos.x + dx, self.core_pos.y + dy)

        if role == "strike":
            mid = Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            enemy = self._enemy_core(ct) or mid
            if harv < ATTACK_HARVESTERS:
                return ore if ore is not None else self._explore(ct)
            if pos.distance_squared(mid) > 10 and self.local_stage < 2:
                self.local_stage = max(self.local_stage, 1)
                return mid
            self.local_stage = max(self.local_stage, 2)
            return enemy

        shared = unpack_pos(ct.read_store(SLOT_ORE_LOCATION))
        if shared is not None and pos.distance_squared(shared) > 4:
            if (not ct.is_in_vision(shared)) or (
                ct.get_tile_env(shared) == Environment.ORE_TITANIUM
                and ct.get_tile_building_id(shared) is None
            ):
                return shared

        if ore is not None:
            return ore
        return self._explore(ct)

    def _nearest_ore(self, ct: Controller) -> Position | None:
        pos = ct.get_position()
        best = None
        best_d = 10**9
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) != Environment.ORE_TITANIUM:
                continue
            if ct.get_tile_building_id(tile) is not None:
                continue
            d = pos.distance_squared(tile)
            if d < best_d:
                best, best_d = tile, d
        return best

    def _explore(self, ct: Controller) -> Position:
        w, h = ct.get_map_width(), ct.get_map_height()
        pts = [
            Position(w // 4, h // 4),
            Position(3 * w // 4, h // 4),
            Position(w // 4, 3 * h // 4),
            Position(3 * w // 4, 3 * h // 4),
            Position(w // 2, h // 2),
            Position(w // 2, h // 4),
            Position(w // 4, h // 2),
            Position(3 * w // 4, h // 2),
        ]
        if self.core_pos is not None:
            pts.sort(key=lambda p: -p.distance_squared(self.core_pos))
        self.explore_i = (self.explore_i + 1) % len(pts)
        base = pts[self.explore_i]
        return Position(
            max(1, min(w - 2, base.x + random.randint(-2, 2))),
            max(1, min(h - 2, base.y + random.randint(-2, 2))),
        )

    def _enemy_core(self, ct: Controller) -> Position | None:
        my = ct.get_team()
        for eid in ct.get_nearby_entities():
            try:
                if ct.get_entity_type(eid) == EntityType.CORE and ct.get_team(eid) != my:
                    return ct.get_position(eid)
            except Exception:
                continue
        if self.core_pos is None:
            return None
        return Position(
            ct.get_map_width() - 1 - self.core_pos.x,
            ct.get_map_height() - 1 - self.core_pos.y,
        )

    def _share_ore(self, ct: Controller) -> None:
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                ct.write_store(SLOT_ORE_LOCATION, pack_pos(tile))
                return

    # ==================================================================
    # Turrets
    # ==================================================================

    def _run_gunner(self, ct: Controller) -> None:
        target = ct.get_gunner_target()
        if target is not None and ct.can_fire(target):
            ct.fire(target)
            return
        if not ct.can_act() or ct.get_global_resources() < GameConstants.GUNNER_ROTATE_COST + 40:
            return
        me = ct.get_position()
        my = ct.get_team()
        best = None
        best_d = 10**9
        for eid in ct.get_nearby_entities():
            try:
                if ct.get_team(eid) == my:
                    continue
                if ct.get_entity_type(eid) not in (
                    EntityType.BUILDER_BOT,
                    EntityType.GUNNER,
                    EntityType.SENTINEL,
                    EntityType.CORE,
                ):
                    continue
                p = ct.get_position(eid)
                d = me.distance_squared(p)
                if d < best_d:
                    best, best_d = p, d
            except Exception:
                continue
        if best is None:
            return
        face = me.direction_to(best)
        if face != Direction.CENTRE and ct.can_rotate(face):
            ct.rotate(face)

    def _run_sentinel(self, ct: Controller) -> None:
        if not ct.can_act():
            return
        my = ct.get_team()
        me = ct.get_position()
        try:
            pattern = ct.get_attackable_tiles()
        except Exception:
            pattern = []
        best = None
        best_d = 10**9
        for pos in pattern:
            bot = ct.get_tile_builder_bot_id(pos)
            bid = ct.get_tile_building_id(pos)
            enemy = False
            try:
                if bot is not None and ct.get_team(bot) != my:
                    enemy = True
                elif bid is not None and ct.get_team(bid) != my:
                    enemy = True
            except Exception:
                continue
            if enemy and ct.can_fire(pos):
                d = me.distance_squared(pos)
                if d < best_d:
                    best, best_d = pos, d
        if best is not None:
            ct.fire(best)
            return
        for eid in ct.get_nearby_entities():
            try:
                if ct.get_team(eid) == my:
                    continue
                pos = ct.get_position(eid)
                if ct.can_fire(pos):
                    ct.fire(pos)
                    return
            except Exception:
                continue
