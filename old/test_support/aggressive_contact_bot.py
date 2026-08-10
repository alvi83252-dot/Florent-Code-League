"""A map-agnostic economy/contact benchmark opponent for local Fcode tests.

This bot is deliberately more forceful than the submission's normal opening,
but it is not a scripted map rush.  It uses rotational symmetry only as a
scouting prior, proves ordinary firing lanes with the controller, keeps enough
titanium for a first Harvester route, and lays each conveyor path back along
the Builder's actual outbound trail.  It is useful as a stable sparring
partner when checking whether a candidate bot survives early Gunner pressure
without sacrificing the income race.

It belongs in ``test_support`` only.  It is never packaged as a submission.
"""

from __future__ import annotations

import heapq

from fcode import Controller, Direction, EntityType, Environment, Position


CARDINALS = (
    Direction.NORTH,
    Direction.EAST,
    Direction.SOUTH,
    Direction.WEST,
)

DELTA_TO_DIRECTION = {
    (0, -1): Direction.NORTH,
    (1, 0): Direction.EAST,
    (0, 1): Direction.SOUTH,
    (-1, 0): Direction.WEST,
}

# The Store is intentionally tiny.  Position data is one-based row-major so
# it remains valid on rectangular maps; combat lock writes coordinate only
# the one early contact platform, not the entire team strategy.
SLOT_CORE = 0
SLOT_ENEMY_CORE = 1
SLOT_CONTACT_LOCK = 2
SLOT_AMMO_UNTIL = 3
SLOT_ROUTE_LOCK = 4


def _pack(pos: Position, width: int, height: int) -> int:
    if 0 <= pos.x < width and 0 <= pos.y < height:
        return pos.x + pos.y * width + 1
    return 0


def _unpack(value: int, width: int, height: int) -> Position | None:
    if value <= 0 or width <= 0 or height <= 0:
        return None
    tile = value - 1
    x = tile % width
    y = tile // width
    if 0 <= x < width and 0 <= y < height:
        return Position(x, y)
    return None


def _manhattan(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


def _core_tiles(core: Position) -> tuple[Position, Position, Position, Position]:
    return (
        core,
        Position(core.x + 1, core.y),
        Position(core.x, core.y + 1),
        Position(core.x + 1, core.y + 1),
    )


class Player:
    """Per-unit state for the local aggressive/economic benchmark."""

    def __init__(self) -> None:
        self.width = 0
        self.height = 0
        self.core: Position | None = None
        self.enemy_core: Position | None = None
        self.walls: set[int] = set()
        self.blocks: set[int] = set()
        self.visible_ores: list[int] = []
        self.visible_tiles: set[int] = set()
        self.enemies: list[tuple[Position, EntityType]] = []
        self.birth: Position | None = None
        self.ingress: Position | None = None
        self.miner_index = 0
        self.opening_owner = False
        self.opening_done = False
        self.trail: list[int] = []
        self.route: list[int] | None = None
        self.route_index = 0
        self.ore_target = -1
        self.explore_stage = 0
        self.spawned = 0

    def run(self, ct: Controller) -> None:
        """Keep a non-critical benchmark error from forfeiting a test game."""

        try:
            kind = ct.get_entity_type()
            if kind == EntityType.CORE:
                self._run_core(ct)
            elif kind == EntityType.BUILDER_BOT:
                self._run_builder(ct)
            elif kind == EntityType.GUNNER:
                self._run_gunner(ct)
        except Exception:
            return

    # ------------------------------------------------------------------
    # Shared coordinate and sensing helpers
    # ------------------------------------------------------------------

    def _ensure_world(self, ct: Controller) -> None:
        if self.width:
            return
        self.width = ct.get_map_width()
        self.height = ct.get_map_height()

    def _in_bounds(self, pos: Position) -> bool:
        return 0 <= pos.x < self.width and 0 <= pos.y < self.height

    def _tile(self, pos: Position) -> int:
        return pos.x + pos.y * self.width

    def _position(self, tile: int) -> Position:
        return Position(tile % self.width, tile // self.width)

    def _orientation_key(self, pos: Position) -> int:
        """Core-relative tie break, so equivalent mirrored games stay fair."""

        x, y = pos.x, pos.y
        width, height = self.width, self.height
        if height > width:
            x, y = y, x
            width, height = height, width
            core_x = self.core.y if self.core is not None else -1
            core_y = self.core.x if self.core is not None else -1
        else:
            core_x = self.core.x if self.core is not None else -1
            core_y = self.core.y if self.core is not None else -1
        if self.core is not None:
            if 2 * core_x + 1 > width:
                x = width - 1 - x
            if 2 * core_y + 1 > height:
                y = height - 1 - y
        return x + y * width

    def _set_core(self, core: Position | None) -> None:
        if core is None:
            return
        self.core = core

    def _set_enemy_core(self, core: Position | None) -> None:
        if core is not None:
            self.enemy_core = core

    def _find_own_core(self, ct: Controller) -> Position | None:
        team = ct.get_team()
        for entity_id in ct.get_nearby_entities():
            if (
                ct.get_team(entity_id) == team
                and ct.get_entity_type(entity_id) == EntityType.CORE
            ):
                return ct.get_position(entity_id)
        return None

    def _spawn_ring(self, core: Position) -> list[Position]:
        positions: list[Position] = []
        for dy in range(-1, 3):
            for dx in range(-1, 3):
                if 0 <= dx <= 1 and 0 <= dy <= 1:
                    continue
                pos = Position(core.x + dx, core.y + dy)
                if self._in_bounds(pos):
                    positions.append(pos)
        centre = Position(self.width // 2, self.height // 2)
        positions.sort(
            key=lambda pos: (
                _manhattan(pos, centre),
                self._orientation_key(pos),
            )
        )
        return positions

    def _ingress_tiles(self, core: Position) -> list[Position]:
        candidates = (
            Position(core.x - 1, core.y),
            Position(core.x - 1, core.y + 1),
            Position(core.x + 2, core.y),
            Position(core.x + 2, core.y + 1),
            Position(core.x, core.y - 1),
            Position(core.x + 1, core.y - 1),
            Position(core.x, core.y + 2),
            Position(core.x + 1, core.y + 2),
        )
        return [pos for pos in candidates if self._in_bounds(pos)]

    def _core_facing(self, pos: Position) -> Direction | None:
        if self.core is None:
            return None
        tiles = _core_tiles(self.core)
        for direction in CARDINALS:
            if pos.add(direction) in tiles:
                return direction
        return None

    def _rotational_candidate(self) -> Position | None:
        if self.core is None:
            return None
        # The Core is 2x2: rotating its top-left anchor needs the ``-2``
        # adjustment, rather than mirroring one footprint tile.
        candidate = Position(
            self.width - 2 - self.core.x,
            self.height - 2 - self.core.y,
        )
        return candidate if self._in_bounds(candidate) else None

    def _scan(self, ct: Controller) -> None:
        """Refresh local terrain/targets without ever probing unseen tiles."""

        team = ct.get_team()
        ore: list[int] = []
        visible: set[int] = set()
        dynamic_blocks: set[int] = set()
        for tile in ct.get_nearby_tiles():
            tile_id = self._tile(tile)
            visible.add(tile_id)
            environment = ct.get_tile_env(tile)
            if environment == Environment.WALL:
                self.walls.add(tile_id)
                continue
            self.walls.discard(tile_id)
            building_id = ct.get_tile_building_id(tile)
            if building_id is None:
                if environment == Environment.ORE_TITANIUM:
                    ore.append(tile_id)
                continue
            building_type = ct.get_entity_type(building_id)
            owner = ct.get_team(building_id)
            if building_type == EntityType.CORE:
                if owner == team:
                    self._set_core(ct.get_position(building_id))
                else:
                    self._set_enemy_core(ct.get_position(building_id))
            if building_type not in (EntityType.CONVEYOR, EntityType.SPLITTER):
                dynamic_blocks.add(tile_id)

        if self.core is not None:
            dynamic_blocks.update(self._tile(tile) for tile in _core_tiles(self.core))
        if self.enemy_core is not None:
            dynamic_blocks.update(self._tile(tile) for tile in _core_tiles(self.enemy_core))
        self.blocks = dynamic_blocks
        self.visible_ores = ore
        self.visible_tiles = visible

        enemies: list[tuple[Position, EntityType]] = []
        for entity_id in ct.get_nearby_entities():
            if ct.get_team(entity_id) == team:
                continue
            kind = ct.get_entity_type(entity_id)
            pos = ct.get_position(entity_id)
            if kind == EntityType.CORE:
                self._set_enemy_core(pos)
            else:
                enemies.append((pos, kind))
        self.enemies = enemies

    # ------------------------------------------------------------------
    # Core: a small opening roster and just-enough shared ammunition
    # ------------------------------------------------------------------

    def _run_core(self, ct: Controller) -> None:
        self._ensure_world(ct)
        core = ct.get_position()
        self._set_core(core)
        round_number = ct.get_current_round()
        ct.write_store(SLOT_CORE, _pack(core, self.width, self.height))

        enemy = _unpack(ct.read_store(SLOT_ENEMY_CORE), self.width, self.height)
        self._set_enemy_core(enemy)

        # Five opening builders give one contact/scout owner and four route
        # workers.  Later additions stay modest so the sparring bot measures
        # combat timing rather than a deliberately inflated worker flood.
        desired = 5
        if round_number >= 36:
            desired = 6
        if round_number >= 110:
            desired = 8
        if round_number >= 260:
            desired = 10
        route_reserve = ct.get_harvester_cost() + 4 * ct.get_conveyor_cost()
        if (
            self.spawned < desired
            and ct.get_action_cooldown() == 0
            and ct.get_unit_count() < 46
            and ct.get_global_resources()
            >= ct.get_builder_bot_cost() + (0 if self.spawned < 4 else route_reserve)
        ):
            ring = self._spawn_ring(core)
            if ring:
                shift = self.spawned % len(ring)
                for spawn in ring[shift:] + ring[:shift]:
                    if ct.can_spawn(spawn):
                        ct.spawn_builder(spawn)
                        self.spawned += 1
                        break

        # Ten initial rounds of ammunition let a first Gunner fire twice, but
        # never drain the titanium needed for a Harvester plus a real route.
        # A live target renews the short request and raises the buffer only a
        # little, rather than turning every observed contact into stockpiling.
        resources = ct.get_global_resources()
        ammo = ct.get_global_ammo()
        contact = ct.read_store(SLOT_AMMO_UNTIL) >= round_number
        target_ammo = 18 if contact else (10 if round_number < 14 else 0)
        reserve = route_reserve
        if self.spawned < desired:
            reserve += ct.get_builder_bot_cost()
        amount = min(12, target_ammo - ammo, resources - reserve)
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    # ------------------------------------------------------------------
    # Builder opening, local contact, and economy routing
    # ------------------------------------------------------------------

    def _initialise_builder(self, ct: Controller, pos: Position) -> bool:
        if self.core is None:
            self._set_core(self._find_own_core(ct))
        if self.core is None:
            self._set_core(_unpack(ct.read_store(SLOT_CORE), self.width, self.height))
        if self.core is None:
            return False
        if self.birth is not None:
            return True

        self.birth = pos
        ring = self._spawn_ring(self.core)
        try:
            self.miner_index = ring.index(pos)
        except ValueError:
            self.miner_index = self._orientation_key(pos) % 5
        candidate = self._rotational_candidate()
        if candidate is not None and ring:
            owner = min(
                ring,
                key=lambda tile: (
                    _manhattan(tile, candidate),
                    self._orientation_key(tile),
                ),
            )
            self.opening_owner = pos == owner
        ingress = self._ingress_tiles(self.core)
        if ingress:
            self.ingress = min(
                ingress,
                key=lambda tile: (
                    _manhattan(pos, tile),
                    self._orientation_key(tile),
                ),
            )
            if pos == self.ingress:
                self.trail = [self._tile(pos)]
        return True

    def _owns_contact(self, target: Position) -> bool:
        if self.core is None or self.birth is None:
            return False
        ring = self._spawn_ring(self.core)
        if not ring:
            return self.opening_owner
        owner = min(
            ring,
            key=lambda tile: (
                _manhattan(tile, target),
                self._orientation_key(tile),
            ),
        )
        return self.birth == owner

    def _economy_reserve(self, ct: Controller) -> int:
        return ct.get_harvester_cost() + 2 * ct.get_conveyor_cost()

    def _actual_contact(self) -> tuple[Position, EntityType] | None:
        if not self.enemies:
            return None
        priority = {
            EntityType.SENTINEL: 520,
            EntityType.GUNNER: 480,
            EntityType.LAUNCHER: 420,
            EntityType.CORE: 390,
            EntityType.HARVESTER: 240,
            EntityType.CONVEYOR: 190,
            EntityType.BUILDER_BOT: 180,
            EntityType.BARRIER: 80,
        }
        return max(
            self.enemies,
            key=lambda item: (priority.get(item[1], 1), -self._orientation_key(item[0])),
        )

    def _build_gunner_at_target(
        self, ct: Controller, pos: Position, target: Position, proven: bool
    ) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        for direction in CARDINALS:
            site = pos.add(direction)
            if not self._in_bounds(site):
                continue
            facing = site.direction_to(target)
            if facing == Direction.CENTRE:
                continue
            # ``can_fire_from`` is exact for visible targets.  For a purely
            # rotational prior use only the raw public attack geometry; the
            # bot is intentionally allowed to be wrong on asymmetric maps.
            if proven:
                has_lane = ct.can_fire_from(
                    site, facing, EntityType.GUNNER, target
                )
            else:
                has_lane = target in ct.get_attackable_tiles_from(
                    site, facing, EntityType.GUNNER
                )
            if has_lane and ct.can_build_gunner(site, facing):
                ct.build_gunner(site, facing)
                round_number = ct.get_current_round()
                ct.write_store(SLOT_CONTACT_LOCK, round_number + 10)
                ct.write_store(SLOT_AMMO_UNTIL, round_number + 12)
                return True
        return False

    def _try_opening_gunner(self, ct: Controller, pos: Position) -> bool:
        """One short, reserve-protected Gunner from a symmetry/contact owner."""

        round_number = ct.get_current_round()
        if (
            self.opening_done
            or not self.opening_owner
            or round_number >= 30
            or ct.read_store(SLOT_CONTACT_LOCK) >= round_number
            or ct.get_global_resources() < ct.get_gunner_cost() + self._economy_reserve(ct)
        ):
            return False

        contact = self._actual_contact()
        if contact is not None:
            target, _ = contact
            if self._build_gunner_at_target(ct, pos, target, proven=True):
                self.opening_done = True
                return True

        candidate = self._rotational_candidate()
        if candidate is None:
            return False
        for target in _core_tiles(candidate):
            if self._build_gunner_at_target(ct, pos, target, proven=False):
                self.opening_done = True
                return True
        return False

    def _try_contact_gunner(self, ct: Controller, pos: Position) -> bool:
        contact = self._actual_contact()
        if contact is None:
            return False
        target, kind = contact
        round_number = ct.get_current_round()
        if round_number < 38 and not self._owns_contact(target):
            return False
        if ct.read_store(SLOT_CONTACT_LOCK) >= round_number:
            return False
        if ct.get_global_resources() < ct.get_gunner_cost() + self._economy_reserve(ct):
            return False
        # An ordinary visible Builder far from either side is not a reason to
        # pay combat capital.  Enemy artillery/economy/Core remains valid.
        if kind == EntityType.BUILDER_BOT and self.core is not None:
            if min(_manhattan(target, tile) for tile in _core_tiles(self.core)) > 6:
                return False
        return self._build_gunner_at_target(ct, pos, target, proven=True)

    def _try_adjacent_attack(self, ct: Controller, pos: Position) -> bool:
        """A builder clears a directly adjacent turret or live economy asset."""

        team = ct.get_team()
        best: tuple[int, Position] | None = None
        value = {
            EntityType.SENTINEL: 100,
            EntityType.GUNNER: 90,
            EntityType.LAUNCHER: 80,
            EntityType.HARVESTER: 72,
            EntityType.CONVEYOR: 58,
            EntityType.SPLITTER: 58,
            EntityType.CORE: 8,
        }
        for direction in CARDINALS:
            target = pos.add(direction)
            if not self._in_bounds(target):
                continue
            building_id = ct.get_tile_building_id(target)
            if building_id is None or ct.get_team(building_id) == team:
                continue
            score = value.get(ct.get_entity_type(building_id), 1)
            candidate = (score, target)
            if best is None or candidate[0] > best[0]:
                best = candidate
        if best is not None and ct.get_global_resources() >= 2 and ct.can_fire(best[1]):
            ct.fire(best[1])
            return True
        return False

    def _try_start_harvester(self, ct: Controller, pos: Position) -> bool:
        if not self.trail or self.route is not None or ct.get_action_cooldown() != 0:
            return False
        round_number = ct.get_current_round()
        # Conveyor construction temporarily occupies a narrow corridor near
        # the Core.  Serialising first-lane commitments avoids the common
        # local-test deadlock where five newborn Builders all try to stand on
        # the same ingress tile.  The Store delay can still admit one paired
        # attempt, which is useful on broad maps without turning this into a
        # single-worker economy.
        if ct.read_store(SLOT_ROUTE_LOCK) >= round_number:
            return False
        for direction in CARDINALS:
            ore = pos.add(direction)
            if (
                self._in_bounds(ore)
                and ct.get_tile_env(ore) == Environment.ORE_TITANIUM
                and ct.get_tile_building_id(ore) is None
                and ct.can_build_harvester(ore)
            ):
                # Outbound trail always begins at a cardinal core ingress and
                # ends at this Builder's tile, so reversing it creates an
                # actual Harvester-to-Core conveyor plan on any map shape.
                route = [self._tile(ore)] + list(reversed(self.trail))
                if len(route) < 2:
                    continue
                ct.build_harvester(ore)
                self.route = route
                self.route_index = 1
                self.ore_target = -1
                ct.write_store(SLOT_ROUTE_LOCK, round_number + 24)
                return True
        return False

    def _final_route_stand(self, source: Position) -> Position | None:
        """Find a legal adjacent stand to place the last ingress conveyor."""

        if self.core is None or self.route is None:
            return None
        source_id = self.route[0]
        candidates: list[Position] = []
        for direction in CARDINALS:
            stand = source.add(direction)
            if not self._in_bounds(stand) or self._tile(stand) == source_id:
                continue
            if stand in _core_tiles(self.core) or self._tile(stand) in self.walls:
                continue
            candidates.append(stand)
        if not candidates:
            return None
        return min(candidates, key=self._orientation_key)

    def _run_route(self, ct: Controller, pos: Position) -> None:
        if self.route is None or self.core is None:
            self.route = None
            return
        if self.route_index >= len(self.route):
            self.route = None
            self.route_index = 0
            self.trail = [self._tile(self.ingress)] if self.ingress is not None else []
            return

        build_pos = self._position(self.route[self.route_index])
        if self.route_index + 1 < len(self.route):
            stand = self._position(self.route[self.route_index + 1])
            facing = build_pos.cardinal_direction_to(stand)
        else:
            stand = self._final_route_stand(build_pos)
            facing = self._core_facing(build_pos)
        if stand is None or facing is None or facing == Direction.CENTRE:
            self.route = None
            return
        if pos != stand:
            self._move_to(ct, pos, stand, record_trail=False)
            return

        existing = ct.get_tile_building_id(build_pos)
        if existing is not None:
            if (
                ct.get_team(existing) == ct.get_team()
                and ct.get_entity_type(existing) == EntityType.CONVEYOR
            ):
                self.route_index += 1
            else:
                self.route = None
            return
        if ct.can_build_conveyor(build_pos, facing):
            ct.build_conveyor(build_pos, facing)
            self.route_index += 1

    def _select_ore_target(self, pos: Position) -> Position | None:
        def stand_for(ore: Position) -> Position | None:
            stands: list[Position] = []
            for direction in CARDINALS:
                stand = ore.add(direction)
                if not self._in_bounds(stand):
                    continue
                stand_id = self._tile(stand)
                if stand_id in self.walls or stand_id in self.blocks:
                    continue
                stands.append(stand)
            if not stands:
                return None
            return min(
                stands,
                key=lambda stand: (
                    _manhattan(pos, stand),
                    self._orientation_key(stand),
                ),
            )

        if self.ore_target >= 0:
            target = self._position(self.ore_target)
            # A local re-observation conclusively invalidates an old target.
            if self.ore_target in self.visible_ores:
                return stand_for(target)
            if self.ore_target in self.visible_tiles:
                self.ore_target = -1
            else:
                return stand_for(target)
        if not self.visible_ores:
            return None
        choices = sorted(
            self.visible_ores,
            key=lambda tile: (
                _manhattan(pos, self._position(tile)),
                _manhattan(self._position(tile), self.ingress or pos),
                self._orientation_key(self._position(tile)),
            ),
        )
        for ore_id in choices:
            stand = stand_for(self._position(ore_id))
            if stand is not None:
                self.ore_target = ore_id
                return stand
        return None

    def _explore_goal(self, pos: Position) -> Position | None:
        if self.core is None:
            return None
        candidate = self._rotational_candidate()
        centre = Position(self.width // 2, self.height // 2)
        dx = 1 if centre.x >= self.core.x else -1
        dy = 1 if centre.y >= self.core.y else -1
        reach = max(3, min(9, (self.width + self.height) // 7))
        waypoints = [
            Position(self.core.x + dx * reach, self.core.y),
            Position(self.core.x, self.core.y + dy * reach),
            Position(self.core.x + dx * reach, self.core.y + dy * reach),
            centre,
        ]
        if candidate is not None:
            waypoints.append(candidate)
        choices = [point for point in waypoints if self._in_bounds(point)]
        if not choices:
            return None
        goal = choices[(self.miner_index + self.explore_stage) % len(choices)]
        if pos == goal:
            self.explore_stage += 1
            goal = choices[(self.miner_index + self.explore_stage) % len(choices)]
        return goal

    def _run_builder(self, ct: Controller) -> None:
        self._ensure_world(ct)
        pos = ct.get_position()
        if not self._initialise_builder(ct, pos):
            return
        stored_enemy = _unpack(ct.read_store(SLOT_ENEMY_CORE), self.width, self.height)
        self._set_enemy_core(stored_enemy)
        self._scan(ct)
        if self.enemy_core is not None:
            ct.write_store(SLOT_ENEMY_CORE, _pack(self.enemy_core, self.width, self.height))

        if self.route is not None:
            self._run_route(ct, pos)
            return
        if self._try_adjacent_attack(ct, pos):
            return
        if self._try_opening_gunner(ct, pos):
            return
        if self._try_contact_gunner(ct, pos):
            return

        # Establish the return endpoint before walking outward.  This avoids
        # creating a diagonal-spawn route which cannot legally feed a Core.
        if not self.trail:
            if self.ingress is not None:
                self._move_to(ct, pos, self.ingress, record_trail=True)
            return
        if self._try_start_harvester(ct, pos):
            return

        # Do not let several miners camp on the same first ore while one
        # Builder is returning its connector through the narrow Core ring.
        # They scout different waypoints during that short lease instead.
        if ct.read_store(SLOT_ROUTE_LOCK) >= ct.get_current_round():
            target = self._explore_goal(pos)
        else:
            target = self._select_ore_target(pos)
            if target is None:
                target = self._explore_goal(pos)
        if target is not None:
            self._move_to(ct, pos, target, record_trail=True)

    # ------------------------------------------------------------------
    # Optimistic cardinal routing over seen walls, with compact recovery
    # ------------------------------------------------------------------

    def _route_key(self, tile: int) -> int:
        return self._orientation_key(self._position(tile))

    def _path_to(self, start: Position, goal: Position) -> list[int]:
        if start == goal:
            return []
        count = self.width * self.height
        start_id = self._tile(start)
        goal_id = self._tile(goal)
        costs = [-1] * count
        parent = [-1] * count
        costs[start_id] = 0
        heap: list[tuple[int, int, int, int]] = [
            (_manhattan(start, goal), 0, self._route_key(start_id), start_id)
        ]
        while heap:
            _, distance, _, tile = heapq.heappop(heap)
            if costs[tile] != distance:
                continue
            if tile == goal_id:
                path: list[int] = []
                cursor = tile
                while cursor != start_id:
                    path.append(cursor)
                    cursor = parent[cursor]
                path.reverse()
                return path
            x = tile % self.width
            y = tile // self.width
            for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < self.width and 0 <= ny < self.height):
                    continue
                next_tile = nx + ny * self.width
                if (
                    next_tile != goal_id
                    and (next_tile in self.walls or next_tile in self.blocks)
                ):
                    continue
                next_cost = distance + 1
                if costs[next_tile] >= 0 and costs[next_tile] <= next_cost:
                    continue
                costs[next_tile] = next_cost
                parent[next_tile] = tile
                score = next_cost + abs(nx - goal.x) + abs(ny - goal.y)
                heapq.heappush(
                    heap,
                    (score, next_cost, self._route_key(next_tile), next_tile),
                )
        return []

    def _record_outbound_step(self, pos: Position) -> None:
        if self.route is not None or self.ingress is None:
            return
        tile = self._tile(pos)
        if not self.trail:
            if pos == self.ingress:
                self.trail = [tile]
            return
        try:
            index = self.trail.index(tile)
        except ValueError:
            self.trail.append(tile)
        else:
            del self.trail[index + 1 :]

    def _move_to(
        self, ct: Controller, pos: Position, goal: Position, record_trail: bool
    ) -> bool:
        if pos == goal or ct.get_move_cooldown() != 0:
            return False
        path = self._path_to(pos, goal)
        candidates: list[tuple[int, int, Direction, Position]] = []
        if path:
            next_pos = self._position(path[0])
            direction = DELTA_TO_DIRECTION.get(
                (next_pos.x - pos.x, next_pos.y - pos.y)
            )
            if direction is not None:
                candidates.append((0, self._orientation_key(next_pos), direction, next_pos))
        for direction in CARDINALS:
            next_pos = pos.add(direction)
            if not self._in_bounds(next_pos):
                continue
            tile = self._tile(next_pos)
            if tile in self.walls or tile in self.blocks:
                continue
            candidates.append(
                (
                    _manhattan(next_pos, goal) + 2,
                    self._orientation_key(next_pos),
                    direction,
                    next_pos,
                )
            )
        seen: set[Direction] = set()
        for _, _, direction, next_pos in sorted(
            candidates, key=lambda item: (item[0], item[1])
        ):
            if direction in seen:
                continue
            seen.add(direction)
            if not ct.can_move(direction):
                # An adjacent failed step is in vision; retain a newly found
                # wall before the next optimistic A* attempt.
                if ct.get_tile_env(next_pos) == Environment.WALL:
                    self.walls.add(self._tile(next_pos))
                continue
            ct.move(direction)
            if record_trail:
                self._record_outbound_step(next_pos)
            return True
        return False

    # ------------------------------------------------------------------
    # Gunner: take real shots first, rotate only for a visible real target
    # ------------------------------------------------------------------

    def _turret_score(self, ct: Controller, pos: Position, team) -> int:
        building_id = ct.get_tile_building_id(pos)
        if building_id is not None:
            if ct.get_team(building_id) == team:
                return -1
            return {
                EntityType.CORE: 1000,
                EntityType.SENTINEL: 310,
                EntityType.GUNNER: 280,
                EntityType.LAUNCHER: 250,
                EntityType.HARVESTER: 210,
                EntityType.CONVEYOR: 150,
                EntityType.SPLITTER: 150,
                EntityType.BARRIER: 55,
            }.get(ct.get_entity_type(building_id), 1)
        bot_id = ct.get_tile_builder_bot_id(pos)
        if bot_id is not None and ct.get_team(bot_id) != team:
            return 220
        return -1

    def _run_gunner(self, ct: Controller) -> None:
        self._ensure_world(ct)
        team = ct.get_team()
        round_number = ct.get_current_round()
        target = ct.get_gunner_target()
        if target is not None and self._turret_score(ct, target, team) >= 0:
            ct.write_store(SLOT_AMMO_UNTIL, round_number + 10)
            if ct.can_fire(target):
                ct.fire(target)
            return

        gun_pos = ct.get_position()
        best: tuple[int, int, Direction] | None = None
        for entity_id in ct.get_nearby_entities():
            if ct.get_team(entity_id) == team:
                continue
            target_pos = ct.get_position(entity_id)
            direction = gun_pos.direction_to(target_pos)
            if not ct.can_fire_from(
                gun_pos, direction, EntityType.GUNNER, target_pos
            ):
                continue
            score = self._turret_score(ct, target_pos, team)
            if score < 0:
                continue
            candidate = (score, -self._orientation_key(target_pos), direction)
            if best is None or candidate[:2] > best[:2]:
                best = candidate
        if best is not None:
            ct.write_store(SLOT_AMMO_UNTIL, round_number + 10)
            if ct.can_rotate(best[2]):
                ct.rotate(best[2])
