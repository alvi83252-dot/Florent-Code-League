"""Local-vision Relay Siege bot with lane-diverse supply lines.

Every decision uses the public controller state visible to the acting entity.
Builders retain the exact route they walked to an ore tile, then build that
route backwards into a conveyor line.  This avoids assumptions about map size,
global terrain access, or a fixed core orientation.
"""

from __future__ import annotations

from collections import deque

from fcode import Controller, Direction, EntityType, Environment, Position


CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)
FACING_DIRECTIONS = tuple(direction for direction in Direction if direction != Direction.CENTRE)

# Delayed team-store slots.  Coordinates are offset, so zero remains "unset".
CORE_X, CORE_Y = 0, 1
HARVESTER_HINT, COMBAT_HINT = 2, 3
ORE_X, ORE_Y = 4, 5
ALARM_UNTIL = 6
ENEMY_X, ENEMY_Y = 7, 8
BASE_GUNS, BARRIERS = 9, 10


def taxicab(left: Position, right: Position) -> int:
    return abs(left.x - right.x) + abs(left.y - right.y)


def cardinal_step(left: Position, right: Position) -> Direction | None:
    dx, dy = right.x - left.x, right.y - left.y
    if dx == 1 and dy == 0:
        return Direction.EAST
    if dx == -1 and dy == 0:
        return Direction.WEST
    if dx == 0 and dy == 1:
        return Direction.SOUTH
    if dx == 0 and dy == -1:
        return Direction.NORTH
    return None


def in_bounds(ct: Controller, pos: Position) -> bool:
    return 0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()


def write_position(ct: Controller, x_slot: int, y_slot: int, pos: Position) -> None:
    ct.write_store(x_slot, pos.x + 1)
    ct.write_store(y_slot, pos.y + 1)


def read_position(ct: Controller, x_slot: int, y_slot: int) -> Position | None:
    x, y = ct.read_store(x_slot), ct.read_store(y_slot)
    return Position(x - 1, y - 1) if x and y else None


def mirrored_core(ct: Controller, own_core: Position) -> Position:
    """Safe search waypoint for standard rotational arenas.

    It is never treated as a confirmed enemy Core.  Direct observation always
    replaces it through ``ENEMY_X``/``ENEMY_Y``.
    """

    return Position(ct.get_map_width() - 2 - own_core.x, ct.get_map_height() - 2 - own_core.y)


class Player:
    """Persistent per-entity controller state."""

    def __init__(self) -> None:
        self.core: Position | None = None
        self.launch: Position | None = None
        self.target_ore: Position | None = None
        self.route: list[Position] = []
        self.route_index: int | None = None
        self.mode = "seek"
        self.spawned = 0
        self.last_position: Position | None = None
        self.still_turns = 0

    def run(self, ct: Controller) -> None:
        entity = ct.get_entity_type()
        if entity == EntityType.CORE:
            self._run_core(ct)
        elif entity == EntityType.BUILDER_BOT:
            self._run_builder(ct)
        elif entity == EntityType.GUNNER:
            self._run_gunner(ct)
        elif entity == EntityType.SENTINEL:
            self._run_sentinel(ct)

    # ------------------------------------------------------------------
    # Core
    # ------------------------------------------------------------------

    def _run_core(self, ct: Controller) -> None:
        core = ct.get_position()
        write_position(ct, CORE_X, CORE_Y, core)
        area = ct.get_map_width() * ct.get_map_height()
        cap = 10 if area <= 300 else 12 if area <= 600 else 14

        if self.spawned < cap and ct.get_unit_count() < 46 and ct.get_global_resources() >= ct.get_builder_bot_cost():
            self._spawn_diverse_builder(ct, core)

        # Do not turn titanium into idle ammunition.  Once real combat is
        # observed or a combat builder reports a gun, keep enough shared ammo
        # for a compact battery while preserving the next economic action.
        round_number = ct.get_current_round()
        alarm = ct.read_store(ALARM_UNTIL) > round_number
        combat = ct.read_store(COMBAT_HINT) + ct.read_store(BASE_GUNS)
        desired = 0
        if combat or alarm:
            desired = min(56, 16 + 8 * min(combat, 5))
        if alarm:
            desired = max(desired, 32)
        reserve = max(ct.get_builder_bot_cost(), ct.get_harvester_cost()) + 20
        amount = min(desired - ct.get_global_ammo(), max(0, ct.get_global_resources() - reserve))
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    def _spawn_diverse_builder(self, ct: Controller, core: Position) -> None:
        """Probe all legal perimeter tiles, including footprint diagonals."""

        candidates = [tile for tile in ct.get_nearby_tiles(8) if tile != core]
        # Rotate the preferred compass sector each spawn, but let can_spawn
        # define the actual core footprint for this engine/map.
        preferred = FACING_DIRECTIONS[self.spawned % len(FACING_DIRECTIONS)]
        order = {direction: index for index, direction in enumerate(FACING_DIRECTIONS)}
        preferred_index = order[preferred]

        def score(tile: Position) -> tuple[int, int, int, int]:
            direction = core.direction_to(tile)
            direction_index = order.get(direction, 0)
            arc = min((direction_index - preferred_index) % 8, (preferred_index - direction_index) % 8)
            return arc, taxicab(core, tile), tile.y, tile.x

        for tile in sorted(candidates, key=score):
            if ct.can_spawn(tile):
                ct.spawn_builder(tile)
                self.spawned += 1
                return

    # ------------------------------------------------------------------
    # Builders
    # ------------------------------------------------------------------

    def _run_builder(self, ct: Controller) -> None:
        position = ct.get_position()
        self._learn_core(ct, position)
        self._track_position(position)
        if self.mode == "route":
            self._return_and_build(ct)
            return

        visible = ct.get_nearby_tiles()
        enemies = self._enemy_positions(ct)
        observed_core = self._observe_enemy_core(ct)
        if self.core is not None and any(taxicab(position, enemy) <= 7 for enemy in enemies):
            ct.write_store(ALARM_UNTIL, ct.get_current_round() + 12)

        if self._try_adjacent_shot(ct, enemies):
            return
        # A legal line against a visible combat target is more valuable than
        # another speculative structure or an incidental ore target.
        if self._try_exact_gunner(ct):
            return
        if self._try_harvester(ct, visible):
            return
        if self._try_heal(ct):
            return
        if self._try_base_gun(ct, observed_core):
            return
        if self._try_barrier(ct, observed_core):
            return

        ore = self._choose_ore(ct, visible)
        if ore is not None:
            self.target_ore = ore
            self._move_to_ore(ct, ore, visible)
            return

        destination = read_position(ct, ENEMY_X, ENEMY_Y)
        if destination is None:
            destination = self._exploration_target(ct)
        self._move_toward(ct, destination, visible)

    def _learn_core(self, ct: Controller, position: Position) -> None:
        if self.core is None:
            self.core = read_position(ct, CORE_X, CORE_Y)
        if self.core is None:
            return
        if self.launch is None:
            self.launch = position
        if self.route:
            return
        if position == self.core:
            self.route = [self.core]
            return
        if cardinal_step(self.core, position) is not None:
            self.route = [self.core, position]
            return
        # Diagonal legal spawn positions need one passable elbow.  The exact
        # walked route replaces this prefix as soon as the worker departs.
        elbows = (Position(self.core.x, position.y), Position(position.x, self.core.y))
        elbow = next((tile for tile in elbows if in_bounds(ct, tile) and ct.is_tile_passable(tile)), None)
        self.route = [self.core, elbow, position] if elbow is not None else [position]

    def _track_position(self, position: Position) -> None:
        self.still_turns = self.still_turns + 1 if position == self.last_position else 0
        self.last_position = position

    def _enemy_positions(self, ct: Controller) -> list[Position]:
        own = ct.get_team()
        return [ct.get_position(entity) for entity in ct.get_nearby_entities() if ct.get_team(entity) != own]

    def _observe_enemy_core(self, ct: Controller) -> Position | None:
        own = ct.get_team()
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) != own and ct.get_entity_type(entity) == EntityType.CORE:
                target = ct.get_position(entity)
                write_position(ct, ENEMY_X, ENEMY_Y, target)
                return target
        return None

    def _choose_ore(self, ct: Controller, visible: list[Position]) -> Position | None:
        if self.target_ore is not None:
            if self.target_ore not in visible or ct.get_tile_building_id(self.target_ore) is None:
                return self.target_ore
            self.target_ore = None

        candidates = [
            tile
            for tile in visible
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None
        ]
        if not candidates:
            advertised = read_position(ct, ORE_X, ORE_Y)
            return advertised if advertised != ct.get_position() else None

        position = ct.get_position()
        if self.core is None or self.launch is None:
            return min(candidates, key=lambda tile: (taxicab(position, tile), tile.y, tile.x))
        # Each worker's spawn side is a deterministic lane key.  The alignment
        # term spreads the opening across ore fields rather than funneling all
        # builders through the nearest corridor.
        lane_x = (self.launch.x > self.core.x) - (self.launch.x < self.core.x)
        lane_y = (self.launch.y > self.core.y) - (self.launch.y < self.core.y)

        def score(tile: Position) -> tuple[int, int, int]:
            outward = lane_x * (tile.x - self.core.x) + lane_y * (tile.y - self.core.y)
            return 4 * taxicab(position, tile) - 2 * outward, tile.y, tile.x

        return min(candidates, key=score)

    def _broadcast_ore(self, ct: Controller, visible: list[Position]) -> None:
        ores = [
            tile
            for tile in visible
            if ct.get_tile_env(tile) == Environment.ORE_TITANIUM and ct.get_tile_building_id(tile) is None
        ]
        if ores:
            write_position(ct, ORE_X, ORE_Y, min(ores, key=lambda tile: (tile.y, tile.x)))

    def _try_harvester(self, ct: Controller, visible: list[Position]) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        position = ct.get_position()
        candidates = [
            tile
            for tile in visible
            if taxicab(position, tile) == 1
            and ct.get_tile_env(tile) == Environment.ORE_TITANIUM
            and ct.get_tile_building_id(tile) is None
        ]
        if not candidates:
            return False
        target = self.target_ore if self.target_ore in candidates else min(
            candidates,
            key=lambda tile: (taxicab(self.core, tile) if self.core else 0, tile.y, tile.x),
        )
        if not ct.can_build_harvester(target):
            return False
        ct.build_harvester(target)
        ct.write_store(HARVESTER_HINT, min(0xFFFFFFFF, ct.read_store(HARVESTER_HINT) + 1))
        self.target_ore = target
        self.mode = "route"
        self.route_index = None
        return True

    def _return_and_build(self, ct: Controller) -> None:
        """Install one conveyor per action while walking the actual route home."""

        if self.core is None or not self.route:
            self.mode = "seek"
            return
        position = ct.get_position()
        if self.route_index is None:
            try:
                self.route_index = self.route.index(position)
            except ValueError:
                self.route.append(position)
                self.route_index = len(self.route) - 1
        index = self.route_index
        if index <= 0:
            self.mode = "seek"
            self.target_ore = None
            self.route = [self.core]
            self.route_index = None
            return

        # The core cannot be entered.  Build the first core-facing conveyor
        # from node 2, then finish standing at node 1.
        if index == 1:
            if len(self.route) == 2:
                for direction in CARDINALS:
                    outward = position.add(direction)
                    if outward != self.core and outward != self.target_ore and ct.can_move(direction):
                        self.route.append(outward)
                        ct.move(direction)
                        self.route_index = 2
                        return
                return
            outward = self.route[2]
            facing = cardinal_step(outward, position)
            if facing is not None and ct.get_tile_building_id(outward) is None:
                if ct.can_build_conveyor(outward, facing):
                    ct.build_conveyor(outward, facing)
                return
            self.mode = "seek"
            self.target_ore = None
            self.route = [self.core, position]
            self.route_index = None
            return

        if index + 1 < len(self.route):
            outward, inward = self.route[index + 1], self.route[index]
            facing = cardinal_step(outward, inward)
            if facing is not None and ct.get_tile_building_id(outward) is None:
                if ct.can_build_conveyor(outward, facing):
                    ct.build_conveyor(outward, facing)
                return
        if index == 2:
            first = self.route[1]
            facing = cardinal_step(first, self.core)
            if facing is not None and ct.get_tile_building_id(first) is None:
                if ct.can_build_conveyor(first, facing):
                    ct.build_conveyor(first, facing)
                return

        inward = self.route[index - 1]
        direction = cardinal_step(position, inward)
        if direction is not None and ct.can_move(direction):
            ct.move(direction)
            self.route_index -= 1
            return
        if self.still_turns >= 20:
            self.mode = "seek"
            self.target_ore = None
            self.route = [self.core]
            self.route_index = None

    # ------------------------------------------------------------------
    # Combat and repair
    # ------------------------------------------------------------------

    def _try_adjacent_shot(self, ct: Controller, enemies: list[Position]) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        for target in enemies:
            if taxicab(ct.get_position(), target) == 1 and ct.can_fire(target):
                ct.fire(target)
                return True
        return False

    def _try_exact_gunner(self, ct: Controller) -> bool:
        if ct.get_action_cooldown() != 0 or ct.read_store(COMBAT_HINT) >= 7:
            return False
        own = ct.get_team()
        targets: list[tuple[int, Position]] = []
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) == own:
                continue
            entity_type = ct.get_entity_type(entity)
            if entity_type not in (EntityType.CORE, EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER):
                continue
            priority = 0 if entity_type == EntityType.CORE else 1
            targets.append((priority, ct.get_position(entity)))
        if not targets:
            return False
        targets.sort(key=lambda item: (item[0], taxicab(ct.get_position(), item[1]), item[1].y, item[1].x))
        position = ct.get_position()
        for _, target in targets:
            for direction in CARDINALS:
                site = position.add(direction)
                if not in_bounds(ct, site):
                    continue
                for facing in FACING_DIRECTIONS:
                    if ct.can_fire_from(site, facing, EntityType.GUNNER, target) and ct.can_build_gunner(site, facing):
                        ct.build_gunner(site, facing)
                        ct.write_store(COMBAT_HINT, min(0xFFFFFFFF, ct.read_store(COMBAT_HINT) + 1))
                        return True
        return False

    def _try_heal(self, ct: Controller) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        for direction in CARDINALS:
            site = ct.get_position().add(direction)
            if in_bounds(ct, site) and ct.can_heal(site):
                ct.heal(site)
                return True
        return False

    def _try_base_gun(self, ct: Controller, observed_core: Position | None) -> bool:
        if self.core is None or ct.get_action_cooldown() != 0 or ct.get_current_round() < 36:
            return False
        if ct.read_store(BASE_GUNS) >= 3 or taxicab(ct.get_position(), self.core) > 4:
            return False
        target = observed_core or read_position(ct, ENEMY_X, ENEMY_Y) or mirrored_core(ct, self.core)
        sites = [ct.get_position().add(direction) for direction in CARDINALS]
        sites.sort(key=lambda site: (taxicab(site, target), site.y, site.x))
        for site in sites:
            if not in_bounds(ct, site) or taxicab(site, self.core) > 4:
                continue
            facing = site.direction_to(target)
            if facing != Direction.CENTRE and ct.can_build_gunner(site, facing):
                ct.build_gunner(site, facing)
                ct.write_store(BASE_GUNS, min(0xFFFFFFFF, ct.read_store(BASE_GUNS) + 1))
                return True
        return False

    def _try_barrier(self, ct: Controller, observed_core: Position | None) -> bool:
        if self.core is None or ct.get_action_cooldown() != 0 or ct.read_store(BARRIERS) >= 1:
            return False
        if ct.read_store(ALARM_UNTIL) <= ct.get_current_round():
            return False
        target = observed_core or read_position(ct, ENEMY_X, ENEMY_Y) or mirrored_core(ct, self.core)
        dx, dy = target.x - self.core.x, target.y - self.core.y
        direction = Direction.EAST if abs(dx) >= abs(dy) and dx >= 0 else Direction.WEST if abs(dx) >= abs(dy) else Direction.SOUTH if dy >= 0 else Direction.NORTH
        site = self.core.add(direction)
        if taxicab(ct.get_position(), site) == 1 and ct.can_build_barrier(site):
            ct.build_barrier(site)
            ct.write_store(BARRIERS, 1)
            return True
        return False

    # ------------------------------------------------------------------
    # Local navigation
    # ------------------------------------------------------------------

    def _move_to_ore(self, ct: Controller, ore: Position, visible: list[Position]) -> None:
        destinations = {ore.add(direction) for direction in CARDINALS}
        step = self._local_first_step(ct, ct.get_position(), destinations, visible)
        if step is not None:
            self._move_and_record(ct, step)
        else:
            self._move_toward(ct, ore, visible)

    def _move_toward(self, ct: Controller, target: Position, visible: list[Position]) -> None:
        position = ct.get_position()
        step = self._local_first_step(ct, position, {target}, visible)
        if step is not None:
            self._move_and_record(ct, step)
            return
        previous = self.route[-2] if len(self.route) > 1 else None
        choices = sorted(
            CARDINALS,
            key=lambda direction: (
                taxicab(position.add(direction), target),
                position.add(direction) == previous,
                direction.value,
            ),
        )
        for direction in choices:
            if ct.can_move(direction):
                self._move_and_record(ct, direction)
                return

    def _local_first_step(
        self, ct: Controller, start: Position, targets: set[Position], visible: list[Position]
    ) -> Direction | None:
        visible_tiles = set(visible)
        if not targets.intersection(visible_tiles):
            return None
        queue: deque[Position] = deque([start])
        first: dict[Position, Direction | None] = {start: None}
        while queue:
            current = queue.popleft()
            if current in targets:
                return first[current]
            for direction in CARDINALS:
                following = current.add(direction)
                if following in first or following not in visible_tiles:
                    continue
                # The core may appear passable in the tile query but cannot
                # be entered by a builder in the engine.
                if self.core is not None and following == self.core and start != self.core:
                    continue
                if following != start and not ct.is_tile_passable(following):
                    continue
                first[following] = direction if current == start else first[current]
                queue.append(following)
        return None

    def _move_and_record(self, ct: Controller, direction: Direction) -> None:
        if not ct.can_move(direction):
            return
        current = ct.get_position()
        destination = current.add(direction)
        ct.move(direction)
        if self.mode != "route":
            if not self.route:
                self.route = [current]
            if destination in self.route:
                self.route = self.route[: self.route.index(destination) + 1]
            else:
                self.route.append(destination)

    def _exploration_target(self, ct: Controller) -> Position:
        if self.core is None:
            return Position(ct.get_map_width() // 2, ct.get_map_height() // 2)
        if self.launch is None:
            return mirrored_core(ct, self.core)
        dx = (self.launch.x > self.core.x) - (self.launch.x < self.core.x)
        dy = (self.launch.y > self.core.y) - (self.launch.y < self.core.y)
        x = ct.get_map_width() - 2 if dx > 0 else 1 if dx < 0 else self.core.x
        y = ct.get_map_height() - 2 if dy > 0 else 1 if dy < 0 else self.core.y
        return Position(x, y)

    # ------------------------------------------------------------------
    # Turret behaviour
    # ------------------------------------------------------------------

    def _run_gunner(self, ct: Controller) -> None:
        target = ct.get_gunner_target()
        if target is not None and ct.can_fire(target):
            ct.fire(target)
            return
        known = read_position(ct, ENEMY_X, ENEMY_Y)
        if known is None:
            return
        facing = ct.get_position().direction_to(known)
        if facing != Direction.CENTRE and ct.can_rotate(facing):
            ct.rotate(facing)

    def _run_sentinel(self, ct: Controller) -> None:
        own = ct.get_team()
        targets = [ct.get_position(entity) for entity in ct.get_nearby_entities() if ct.get_team(entity) != own]
        for target in sorted(targets, key=lambda tile: (taxicab(ct.get_position(), tile), tile.y, tile.x)):
            if ct.can_fire(target):
                ct.fire(target)
                return
