"""Florent Code League — top-ladder champion (fcode API).

Merges the 1st-place teammate architecture (roles, attack waves, defense ring,
supply chains) with the real Florent API and mining-race lessons from local
benches against starter / eco_rush / fortress / aggressor.

API notes (Florent fcode, NOT Cambridge cambc):
  - ct.write_store / ct.read_store  (16 u32 slots, visible next round)
  - ct.convert_ammo(amount)         (global ammo pool for turrets)
  - ct.get_global_resources() -> int
  - costs are ints; builders walk empty tiles freely
  - entities: builder, core, gunner, sentinel, launcher, conveyor, splitter,
    harvester, barrier — titanium ore only
"""

from __future__ import annotations

import random

from fcode import Controller, Direction, EntityType, Environment, GameConstants, Position, Team

DIRECTIONS = [d for d in Direction if d != Direction.CENTRE]
CARDINALS = [Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST]

# --- Store slots (writes visible next round) ---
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
SLOT_BUILDER_COUNT = 10
SLOT_ORE_B = 11  # secondary shared ore

ROLE_ECO = 0
ROLE_DEF = 1
ROLE_ATK = 2

MAX_BUILDERS = 5
TARGET_HARVESTERS = 8
DEFENSE_HARVESTERS = 3
ATTACK_HARVESTERS = 5
ATTACK_GUNNERS = 2
MAX_GUNNERS = 6
MAX_SENTINELS = 2
MAX_CONVEYORS = 90
AMMO_PEACE = 12
AMMO_THREAT = 40
STUCK_LIMIT = 3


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
        self.role: int | None = None
        self.explore_i = 0
        self.local_stage = 0
        self.is_second_side = False
        self.pave_budget = 0  # local conveyors this bot has laid

    def run(self, ct: Controller) -> None:
        et = ct.get_entity_type()
        if et == EntityType.CORE:
            self._run_core(ct)
        elif et == EntityType.BUILDER_BOT:
            self._run_builder(ct)
        elif et == EntityType.GUNNER:
            self._run_gunner(ct)
        elif et == EntityType.SENTINEL:
            self._run_sentinel(ct)
        elif et == EntityType.LAUNCHER:
            self._run_launcher(ct)

    # ==================================================================
    # Core
    # ==================================================================

    def _run_core(self, ct: Controller) -> None:
        pos = ct.get_position()
        ct.write_store(SLOT_CORE_X, pos.x)
        ct.write_store(SLOT_CORE_Y, pos.y)

        is_second = ct.get_team() == Team.B
        threat = self._sense_threat(ct, pos)
        ct.write_store(SLOT_THREAT, 1 if threat else 0)

        harv = ct.read_store(SLOT_HARVESTER_COUNT)
        guns = ct.read_store(SLOT_GUNNER_COUNT)
        stage = ct.read_store(SLOT_ATTACK_STAGE)

        # Attack wave cadence (teammate idea, fcode store).
        if harv >= ATTACK_HARVESTERS and guns >= ATTACK_GUNNERS and stage < 1:
            ct.write_store(SLOT_ATTACK_STAGE, 1)
        elif stage >= 1 and ct.get_current_round() % 40 == 0 and stage < 4:
            ct.write_store(SLOT_ATTACK_STAGE, min(4, stage + 1))

        # Dynamic ammo buffer.
        target_ammo = AMMO_THREAT if threat else AMMO_PEACE
        if is_second and not threat:
            target_ammo = min(target_ammo, 10)
        ammo = ct.get_global_ammo()
        if ammo < target_ammo:
            reserve = ct.get_harvester_cost() if self.num_spawned >= 3 else ct.get_builder_bot_cost()
            spare = ct.get_global_resources() - reserve
            amount = min(target_ammo - ammo, max(0, spare))
            if amount > 0 and ct.can_convert_ammo(amount):
                ct.convert_ammo(amount)

        if self.num_spawned >= MAX_BUILDERS or not ct.can_act():
            return

        # Controlled spawn: 3 ASAP, then scale with economy / threat / B-side.
        want = 3
        if harv >= (1 if is_second else 2):
            want = 4
        if harv >= DEFENSE_HARVESTERS or threat or (is_second and harv >= 2):
            want = MAX_BUILDERS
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
                ct.write_store(SLOT_BUILDER_COUNT, self.num_spawned)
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
                    EntityType.LAUNCHER,
                    EntityType.CORE,
                ):
                    if core.distance_squared(ct.get_position(eid)) <= 40:
                        return True
            except Exception:
                continue
        return False

    # ==================================================================
    # Builder — roles
    # ==================================================================

    def _run_builder(self, ct: Controller) -> None:
        pos = ct.get_position()
        self.is_second_side = ct.get_team() == Team.B
        if self.core_pos is None:
            self._cache_core(ct)
        if self.role_id is None:
            rid = ct.read_store(SLOT_ROLE_CLAIM)
            ct.write_store(SLOT_ROLE_CLAIM, rid + 1)
            self.role_id = rid
            self.role = self._assign_role(rid)

        if self.last_pos == pos:
            self.stuck += 1
        else:
            self.stuck = 0
        self.last_pos = pos

        harv = ct.read_store(SLOT_HARVESTER_COUNT)
        force_eco = harv < TARGET_HARVESTERS + (1 if self.is_second_side else 0)
        role = ROLE_ECO if force_eco else (self.role or ROLE_ECO)

        if ct.can_act():
            self._try_sabotage(ct)

        if ct.can_act():
            # Always opportunistically claim adjacent ore first.
            if self._try_build_harvester(ct):
                self.target = None
            elif role == ROLE_ECO:
                self._try_extend_chain(ct)
            elif role == ROLE_DEF:
                if not self._try_build_gunner(ct):
                    if not self._try_build_sentinel(ct):
                        if not self._try_build_launcher(ct):
                            self._try_build_barrier(ct)
            else:  # ROLE_ATK
                stage = max(ct.read_store(SLOT_ATTACK_STAGE), self.local_stage)
                early = self.is_second_side and harv >= 3
                if stage >= 1 or early:
                    self._try_attack_build(ct)
                else:
                    self._try_build_gunner(ct)

        if ct.can_act():
            self._try_heal(ct)

        self._move(ct, ROLE_ECO if force_eco else role)
        self._share_ore(ct)

    def _assign_role(self, rid: int) -> int:
        if rid <= 2:
            return ROLE_ECO
        if rid == 3:
            return ROLE_DEF
        return ROLE_ATK

    def _cache_core(self, ct: Controller) -> None:
        x, y = ct.read_store(SLOT_CORE_X), ct.read_store(SLOT_CORE_Y)
        if x or y:
            self.core_pos = Position(x, y)

    # --- builds ---

    def _try_build_harvester(self, ct: Controller) -> bool:
        if ct.get_global_resources() < ct.get_harvester_cost():
            return False
        pos = ct.get_position()
        for d in DIRECTIONS:
            bp = pos.add(d)
            if ct.can_build_harvester(bp):
                ct.build_harvester(bp)
                ct.write_store(SLOT_HARVESTER_COUNT, ct.read_store(SLOT_HARVESTER_COUNT) + 1)
                if ct.can_act():
                    self._output_conveyor(ct, bp)
                # Cheap splitter near core once for dual routes (teammate idea).
                if ct.can_act() and ct.read_store(SLOT_HARVESTER_COUNT) == 2:
                    self._try_core_splitter(ct)
                return True
        return False

    def _output_conveyor(self, ct: Controller, harvester_pos: Position) -> None:
        if self.core_pos is None:
            return
        if ct.read_store(SLOT_CONVEYOR_COUNT) >= MAX_CONVEYORS:
            return
        if ct.get_global_resources() < ct.get_conveyor_cost():
            return
        face = nearest_cardinal(harvester_pos.direction_to(self.core_pos))
        cp = harvester_pos.add(face)
        if ct.can_build_conveyor(cp, face):
            ct.build_conveyor(cp, face)
            ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)
            self.pave_budget += 1

    def _try_core_splitter(self, ct: Controller) -> bool:
        if self.core_pos is None:
            return False
        if ct.get_global_resources() < ct.get_splitter_cost() + 25:
            return False
        pos = ct.get_position()
        if pos.distance_squared(self.core_pos) > 18:
            return False
        for d in CARDINALS:
            p = pos.add(d)
            face = nearest_cardinal(p.direction_to(self.core_pos))
            if ct.can_build_splitter(p, face):
                ct.build_splitter(p, face)
                return True
        return False

    def _try_extend_chain(self, ct: Controller) -> bool:
        """If standing in a gap toward core with a nearby harvester, fill one link."""
        if self.core_pos is None:
            return False
        if ct.read_store(SLOT_CONVEYOR_COUNT) >= MAX_CONVEYORS:
            return False
        if ct.get_global_resources() < ct.get_conveyor_cost() + ct.get_harvester_cost():
            return False
        pos = ct.get_position()
        face = nearest_cardinal(pos.direction_to(self.core_pos))
        step = pos.add(face)
        if ct.is_tile_empty(step) and ct.can_build_conveyor(step, face):
            ct.build_conveyor(step, face)
            ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)
            return True
        return False

    def _try_build_gunner(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_HARVESTER_COUNT) < DEFENSE_HARVESTERS:
            return False
        if ct.read_store(SLOT_GUNNER_COUNT) >= MAX_GUNNERS:
            return False
        if self.core_pos is None or ct.get_position().distance_squared(self.core_pos) > 22:
            return False
        if ct.get_global_resources() < ct.get_gunner_cost() + 15:
            return False
        pos = ct.get_position()
        face = pos.direction_to(self.core_pos).opposite()
        if face == Direction.CENTRE:
            face = random.choice(DIRECTIONS)
        for bp in sorted((pos.add(d) for d in DIRECTIONS), key=lambda p: -p.distance_squared(self.core_pos)):
            if ct.can_build_gunner(bp, face):
                ct.build_gunner(bp, face)
                ct.write_store(SLOT_GUNNER_COUNT, ct.read_store(SLOT_GUNNER_COUNT) + 1)
                return True
        return False

    def _try_build_sentinel(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_GUNNER_COUNT) < 2:
            return False
        if ct.read_store(SLOT_SENTINEL_COUNT) >= MAX_SENTINELS:
            return False
        if self.core_pos is None or ct.get_position().distance_squared(self.core_pos) > 20:
            return False
        if ct.get_global_resources() < ct.get_sentinel_cost() + 25:
            return False
        pos = ct.get_position()
        face = pos.direction_to(self.core_pos).opposite()
        if face == Direction.CENTRE:
            face = random.choice(DIRECTIONS)
        for d in DIRECTIONS:
            bp = pos.add(d)
            if ct.can_build_sentinel(bp, face):
                ct.build_sentinel(bp, face)
                ct.write_store(SLOT_SENTINEL_COUNT, ct.read_store(SLOT_SENTINEL_COUNT) + 1)
                return True
        return False

    def _try_build_launcher(self, ct: Controller) -> bool:
        """One launcher near core to yeet the striker forward."""
        if ct.read_store(SLOT_GUNNER_COUNT) < 3:
            return False
        if self.core_pos is None or ct.get_position().distance_squared(self.core_pos) > 12:
            return False
        if ct.get_global_resources() < ct.get_launcher_cost() + 40:
            return False
        # Only try once — scan if one already exists nearby.
        my = ct.get_team()
        for eid in ct.get_nearby_buildings():
            try:
                if ct.get_entity_type(eid) == EntityType.LAUNCHER and ct.get_team(eid) == my:
                    return False
            except Exception:
                continue
        pos = ct.get_position()
        for d in DIRECTIONS:
            bp = pos.add(d)
            if ct.can_build_launcher(bp):
                ct.build_launcher(bp)
                return True
        return False

    def _try_build_barrier(self, ct: Controller) -> bool:
        if ct.read_store(SLOT_GUNNER_COUNT) < 3:
            return False
        if ct.get_global_resources() < ct.get_barrier_cost() + 50:
            return False
        pos = ct.get_position()
        for d in CARDINALS:
            bp = pos.add(d)
            if ct.can_build_barrier(bp):
                ct.build_barrier(bp)
                return True
        return False

    def _try_attack_build(self, ct: Controller) -> bool:
        enemy = self._enemy_core(ct)
        if enemy is None:
            return False
        pos = ct.get_position()
        face = pos.direction_to(enemy)
        if face == Direction.CENTRE:
            return False
        stage = max(ct.read_store(SLOT_ATTACK_STAGE), self.local_stage)

        # Stage-aware: gunner first, then sentinel, then keep pushing turrets.
        want_sentinel = stage >= 2 or self.local_stage >= 2
        if not want_sentinel and ct.get_global_resources() >= ct.get_gunner_cost() + 20:
            for d in DIRECTIONS:
                p = pos.add(d)
                if p.distance_squared(enemy) <= pos.distance_squared(enemy) and ct.can_build_gunner(p, face):
                    ct.build_gunner(p, face)
                    ct.write_store(SLOT_GUNNER_COUNT, ct.read_store(SLOT_GUNNER_COUNT) + 1)
                    self.local_stage = max(self.local_stage, 2)
                    return True
        if ct.get_global_resources() >= ct.get_sentinel_cost() + 25:
            for d in DIRECTIONS:
                p = pos.add(d)
                if ct.can_build_sentinel(p, face):
                    ct.build_sentinel(p, face)
                    ct.write_store(SLOT_SENTINEL_COUNT, ct.read_store(SLOT_SENTINEL_COUNT) + 1)
                    self.local_stage = max(self.local_stage, 3)
                    return True
        if ct.get_global_resources() >= ct.get_gunner_cost() + 20:
            for d in DIRECTIONS:
                p = pos.add(d)
                if ct.can_build_gunner(p, face):
                    ct.build_gunner(p, face)
                    ct.write_store(SLOT_GUNNER_COUNT, ct.read_store(SLOT_GUNNER_COUNT) + 1)
                    return True
        return False

    def _try_heal(self, ct: Controller) -> None:
        if ct.get_global_resources() < 1:
            return
        pos = ct.get_position()
        # Prefer most damaged adjacent ally.
        best = None
        best_missing = 0
        my = ct.get_team()
        for d in list(DIRECTIONS) + [Direction.CENTRE]:
            check = pos if d == Direction.CENTRE else pos.add(d)
            if not ct.can_heal(check):
                continue
            missing = 0
            bid = ct.get_tile_building_id(check)
            bot = ct.get_tile_builder_bot_id(check)
            try:
                if bid is not None and ct.get_team(bid) == my:
                    missing += max(0, ct.get_max_hp(bid) - ct.get_hp(bid))
                if bot is not None and ct.get_team(bot) == my:
                    missing += max(0, ct.get_max_hp(bot) - ct.get_hp(bot))
            except Exception:
                missing = 1
            if missing > best_missing:
                best_missing = missing
                best = check
        if best is not None:
            ct.heal(best)

    def _try_sabotage(self, ct: Controller) -> bool:
        if ct.get_global_resources() < GameConstants.BUILDER_BOT_ATTACK_COST:
            return False
        pos = ct.get_position()
        my = ct.get_team()
        # Florent: builder fire hits orthogonally adjacent enemy buildings.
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

    def _move(self, ct: Controller, role: int) -> None:
        if ct.get_move_cooldown() != 0:
            return
        pos = ct.get_position()
        if self.target is None or pos == self.target or self.stuck >= STUCK_LIMIT:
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
            if self._try_step(ct, d):
                return

    def _try_step(self, ct: Controller, d: Direction) -> bool:
        if d == Direction.CENTRE:
            return False
        pos = ct.get_position()
        nxt = pos.add(d)

        # Delivery network: pave empty steps facing the core (capped).
        if (
            self.core_pos is not None
            and ct.can_act()
            and ct.is_tile_empty(nxt)
            and ct.read_store(SLOT_CONVEYOR_COUNT) < MAX_CONVEYORS
            and ct.get_global_resources() >= ct.get_conveyor_cost() + ct.get_harvester_cost()
        ):
            face = nearest_cardinal(nxt.direction_to(self.core_pos))
            if ct.can_build_conveyor(nxt, face):
                ct.build_conveyor(nxt, face)
                ct.write_store(SLOT_CONVEYOR_COUNT, ct.read_store(SLOT_CONVEYOR_COUNT) + 1)
                self.pave_budget += 1

        if ct.can_move(d):
            ct.move(d)
            return True
        return False

    def _pick_target(self, ct: Controller, role: int) -> Position:
        pos = ct.get_position()
        ore = self._nearest_ore(ct)
        harv = ct.read_store(SLOT_HARVESTER_COUNT)
        force_eco = harv < TARGET_HARVESTERS + (1 if self.is_second_side else 0)

        if ore is not None and (role == ROLE_ECO or force_eco):
            return ore

        # Second side: if no ore in vision, contest mid immediately.
        if (role == ROLE_ECO or force_eco) and self.is_second_side:
            mid = Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            if pos.distance_squared(mid) > 8:
                return mid

        if role == ROLE_DEF and self.core_pos is not None:
            if pos.distance_squared(self.core_pos) > 8:
                return self.core_pos
            enemy = self._enemy_core(ct) or Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            dx = max(-3, min(3, enemy.x - self.core_pos.x))
            dy = max(-3, min(3, enemy.y - self.core_pos.y))
            if dx == 0 and dy == 0:
                dx = 3
            return Position(self.core_pos.x + dx, self.core_pos.y + dy)

        if role == ROLE_ATK:
            mid = Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
            enemy = self._enemy_core(ct) or mid
            open_at = 4 if self.is_second_side else ATTACK_HARVESTERS
            if harv < open_at:
                return ore if ore is not None else self._explore(ct)
            stage = max(ct.read_store(SLOT_ATTACK_STAGE), self.local_stage)
            if stage <= 1 and pos.distance_squared(mid) > 8:
                self.local_stage = max(self.local_stage, 1)
                return mid
            # Stage 3+: pressure enemy core; stage 4 keep pushing.
            self.local_stage = max(self.local_stage, 2)
            return enemy

        shared = unpack_pos(ct.read_store(SLOT_ORE_LOCATION))
        if shared is not None and pos.distance_squared(shared) > 4:
            if (not ct.is_in_vision(shared)) or (
                ct.get_tile_env(shared) == Environment.ORE_TITANIUM
                and ct.get_tile_building_id(shared) is None
            ):
                return shared
        shared_b = unpack_pos(ct.read_store(SLOT_ORE_B))
        if shared_b is not None and pos.distance_squared(shared_b) > 4:
            if (not ct.is_in_vision(shared_b)) or (
                ct.get_tile_env(shared_b) == Environment.ORE_TITANIUM
                and ct.get_tile_building_id(shared_b) is None
            ):
                return shared_b

        if ore is not None:
            return ore
        return self._explore(ct)

    def _nearest_ore(self, ct: Controller) -> Position | None:
        pos = ct.get_position()
        enemy = self._enemy_core(ct)
        best = None
        best_score = 10**9
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) != Environment.ORE_TITANIUM:
                continue
            if ct.get_tile_building_id(tile) is not None:
                continue
            d = pos.distance_squared(tile)
            bias = -tile.distance_squared(enemy) // 8 if enemy is not None else 0
            score = d + bias
            if score < best_score:
                best, best_score = tile, score
        return best

    def _explore(self, ct: Controller) -> Position:
        w, h = ct.get_map_width(), ct.get_map_height()
        mid = Position(w // 2, h // 2)
        enemy = self._enemy_core(ct) or mid
        pts = [
            mid,
            Position((mid.x + enemy.x) // 2, (mid.y + enemy.y) // 2),
            Position(enemy.x, mid.y),
            Position(mid.x, enemy.y),
            Position(3 * w // 4, h // 4),
            Position(w // 4, 3 * h // 4),
            Position(3 * w // 4, 3 * h // 4),
            Position(w // 4, h // 4),
            Position(w // 2, 3 * h // 4),
            Position(3 * w // 4, h // 2),
        ]
        if self.core_pos is not None:
            pts.sort(key=lambda p: -p.distance_squared(self.core_pos))
        idx = (self.explore_i + (self.role_id or 0)) % len(pts)
        self.explore_i = (self.explore_i + 1) % len(pts)
        base = pts[idx]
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
        found = []
        for tile in ct.get_nearby_tiles():
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None:
                found.append(tile)
                if len(found) >= 2:
                    break
        if found:
            ct.write_store(SLOT_ORE_LOCATION, pack_pos(found[0]))
            if len(found) > 1:
                ct.write_store(SLOT_ORE_B, pack_pos(found[1]))

    # ==================================================================
    # Turrets
    # ==================================================================

    def _run_gunner(self, ct: Controller) -> None:
        target = ct.get_gunner_target()
        if target is not None and ct.can_fire(target):
            ct.fire(target)
            return
        if not ct.can_act() or ct.get_global_resources() < GameConstants.GUNNER_ROTATE_COST + 30:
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
                    EntityType.LAUNCHER,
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

    def _run_launcher(self, ct: Controller) -> None:
        if not ct.can_act():
            return
        if ct.read_store(SLOT_ATTACK_STAGE) < 1 and ct.read_store(SLOT_HARVESTER_COUNT) < ATTACK_HARVESTERS:
            return
        me = ct.get_position()
        my = ct.get_team()
        mid = Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
        # Prefer throwing toward enemy half.
        cx = ct.read_store(SLOT_CORE_X)
        cy = ct.read_store(SLOT_CORE_Y)
        if cx or cy:
            enemy = Position(ct.get_map_width() - 1 - cx, ct.get_map_height() - 1 - cy)
            dest = Position((mid.x + enemy.x) // 2, (mid.y + enemy.y) // 2)
        else:
            dest = mid

        for d in DIRECTIONS:
            bpos = me.add(d)
            bot = ct.get_tile_builder_bot_id(bpos)
            if bot is None:
                continue
            try:
                if ct.get_team(bot) != my or ct.get_entity_type(bot) != EntityType.BUILDER_BOT:
                    continue
            except Exception:
                continue
            if ct.can_launch(bpos, dest):
                ct.launch(bpos, dest)
                return
            for dd in CARDINALS:
                land = dest.add(dd)
                if ct.can_launch(bpos, land):
                    ct.launch(bpos, land)
                    return
