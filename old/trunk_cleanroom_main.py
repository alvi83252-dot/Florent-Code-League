"""Relay Siege bot built on short, merged supply trunks.

Three measured engine facts drive every decision here.

1. A unit may move *or* act in a round, never both, so every step a builder
   walks is a build it did not make.  Travel is the dominant cost.
2. A harvester earns nothing until a complete conveyor path links it to the
   core, and a connected one is worth exactly +2.5 titanium per round -- as
   much as the entire passive income.  Conveyors accept input from any side,
   so several harvesters merge onto one trunk at no loss.
3. Every *living unit* raises the price of everything the team builds by 20%
   of base (``scale = 100 + 20 * (units - 1)``); buildings escape that
   pressure entirely.  A spare builder taxes every future conveyor.

So the bot keeps a small builder crew, always harvests the ore that needs the
least new belt, and reuses trunks instead of laying a private line per
harvester.  Each builder plans only over tiles it has actually seen.
"""

from __future__ import annotations

from collections import deque

from fcode import Controller, Direction, EntityType, Environment, Position

CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)

# Team store.  Slot 2 hands each new builder a stable index; slots 6.. are
# per-builder ore claims, so two builders never contend for one slot.
CORE_X, CORE_Y = 0, 1
NEXT_INDEX = 2
GUARDS = 3
ALARM_UNTIL = 4
ENEMY_CORE = 5
THREAT = 6
CLAIM_BASE, CLAIM_SLOTS = 7, 9

# Remembered tile classes.
FREE, WALL, ORE, BUSY, BELT = 0, 1, 2, 3, 4
WALKABLE = (FREE, ORE, BELT)

BLOCKING = (
    EntityType.HARVESTER,
    EntityType.BARRIER,
    EntityType.GUNNER,
    EntityType.SENTINEL,
    EntityType.LAUNCHER,
)
FLOW = (EntityType.CONVEYOR, EntityType.SPLITTER)
THREATS = (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER, EntityType.CORE)

SEARCH_LIMIT = 1200
CPU_BUDGET = 5000


def pack(pos: Position) -> int:
    return ((pos.x + 1) << 16) | (pos.y + 1)


def unpack(value: int) -> Position | None:
    if not value:
        return None
    return Position((value >> 16) - 1, (value & 0xFFFF) - 1)


def step_between(source: Position, target: Position) -> Direction | None:
    dx, dy = target.x - source.x, target.y - source.y
    if dx == 1 and dy == 0:
        return Direction.EAST
    if dx == -1 and dy == 0:
        return Direction.WEST
    if dx == 0 and dy == 1:
        return Direction.SOUTH
    if dx == 0 and dy == -1:
        return Direction.NORTH
    return None


def taxicab(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


def footprint(core: Position) -> tuple[Position, ...]:
    """The core is a 2x2 block whose north-west corner it reports."""

    return (
        core,
        Position(core.x + 1, core.y),
        Position(core.x, core.y + 1),
        Position(core.x + 1, core.y + 1),
    )


class Player:
    def __init__(self) -> None:
        # Core-only state.
        self.spawned = 0

        # Builder-only state.
        self.index: int | None = None
        self.core: Position | None = None
        self.core_tiles: tuple[Position, ...] = ()
        self.known: dict[Position, int] = {}
        self.network: set[Position] = set()
        self.ore: Position | None = None
        self.belt: list[Position] = []
        self.anchor: Position | None = None
        self.phase = "seek"
        self.leg = 0
        self.idle = 0
        self.retry_after = 0

    def run(self, ct: Controller) -> None:
        kind = ct.get_entity_type()
        if kind == EntityType.CORE:
            self._core(ct)
        elif kind == EntityType.BUILDER_BOT:
            self._builder(ct)
        elif kind == EntityType.GUNNER:
            self._gunner(ct)
        elif kind == EntityType.SENTINEL:
            self._sentinel(ct)

    # ------------------------------------------------------------------
    # Core
    # ------------------------------------------------------------------

    def _core(self, ct: Controller) -> None:
        core = ct.get_position()
        ct.write_store(CORE_X, core.x + 1)
        ct.write_store(CORE_Y, core.y + 1)

        round_number = ct.get_current_round()
        units = ct.get_unit_count()
        resources = ct.get_global_resources()
        siege = self._watch(ct, core, round_number)

        # A builder only earns back its permanent 20% tax on every future
        # structure once there is titanium spare to keep it building.
        target = 4
        if round_number > 40 and resources > 260:
            target = 5
        if round_number > 90 and resources > 420:
            target = 6
        if resources > 900:
            target = 7
        if resources > 1600:
            target = 8

        if (
            units - 1 < target
            and units < 44
            and resources >= ct.get_builder_bot_cost() + 40
            and ct.get_action_cooldown() == 0
            and self._spawn(ct, core)
        ):
            return
        self._manage_ammo(ct, round_number, resources, siege)

    def _watch(self, ct: Controller, core: Position, round_number: int) -> int:
        """Publish the closest threat to the core and return the siege size."""

        own = ct.get_team()
        tiles = footprint(core)
        threats = []
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) == own:
                continue
            spot = ct.get_position(entity)
            reach = min(taxicab(spot, tile) for tile in tiles)
            kind = ct.get_entity_type(entity)
            if kind in (EntityType.SENTINEL, EntityType.GUNNER, EntityType.LAUNCHER):
                if reach <= 8:
                    threats.append((0, reach, spot))
            elif reach <= 3:
                threats.append((1, reach, spot))
        # A scout wandering past is not a siege; only a real attack is worth
        # pulling builders off the economy for.
        wounded = ct.get_hp() < ct.get_max_hp()
        if not threats or not (wounded or any(rank == 0 for rank, _, _ in threats)):
            ct.write_store(THREAT, 0)
            if threats:
                ct.write_store(ALARM_UNTIL, round_number + 8)
            return 0
        threats.sort()
        ct.write_store(THREAT, pack(threats[0][2]))
        ct.write_store(ALARM_UNTIL, round_number + 16)
        return len(threats)

    def _spawn(self, ct: Controller, core: Position) -> bool:
        """Fan spawns around the 2x2 footprint so lanes do not overlap."""

        ring = [
            Position(core.x + dx, core.y + dy)
            for dx, dy in (
                (-1, -1), (0, -1), (1, -1), (2, -1),
                (2, 0), (2, 1), (2, 2), (1, 2),
                (0, 2), (-1, 2), (-1, 1), (-1, 0),
            )
        ]
        start = (self.spawned * 5) % len(ring)
        for offset in range(len(ring)):
            site = ring[(start + offset) % len(ring)]
            if ct.can_spawn(site):
                ct.spawn_builder(site)
                ct.write_store(NEXT_INDEX, self.spawned)
                self.spawned += 1
                return True
        return False

    def _manage_ammo(self, ct: Controller, round_number: int, resources: int, siege: int) -> None:
        alarm = ct.read_store(ALARM_UNTIL) > round_number
        own = ct.get_team()
        turrets = sum(
            1
            for entity in ct.get_nearby_entities()
            if ct.get_team(entity) == own
            and ct.get_entity_type(entity) in (EntityType.GUNNER, EntityType.SENTINEL)
        )
        if not turrets:
            # Ammunition with no turret to fire it is titanium set on fire.
            return
        want = 20 + 28 * turrets
        if siege:
            # Titanium hoarded through a siege is titanium buried with the core.
            want = max(want, 40 + 40 * turrets)
        elif alarm:
            want = max(want, 40)
        reserve = 0 if siege else ct.get_harvester_cost() + 4 * ct.get_conveyor_cost()
        amount = min(want - ct.get_global_ammo(), max(0, resources - reserve))
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    # ------------------------------------------------------------------
    # Builder
    # ------------------------------------------------------------------

    def _builder(self, ct: Controller) -> None:
        if self.core is None:
            x, y = ct.read_store(CORE_X), ct.read_store(CORE_Y)
            if not x or not y:
                return
            self.core = Position(x - 1, y - 1)
            self.core_tiles = footprint(self.core)
            self.network.update(self.core_tiles)
            self.index = ct.read_store(NEXT_INDEX)

        position = ct.get_position()
        self._observe(ct, position)
        threat = unpack(ct.read_store(THREAT))

        if self._fight(ct, position, threat):
            return
        if self.phase == "seek":
            self._seek(ct, position)
        else:
            self._lay(ct, position)
        self._publish_claim(ct)

    def _observe(self, ct: Controller, position: Position) -> None:
        known = self.known
        for tile in ct.get_nearby_tiles():
            env = ct.get_tile_env(tile)
            known[tile] = (
                WALL if env == Environment.WALL else ORE if env == Environment.ORE_TITANIUM else FREE
            )
        # Anything we can see has just been reset to bare terrain above, so
        # forget belt that is no longer there.  Anchoring a new spur onto a
        # conveyor the enemy already destroyed earns nothing at all.
        for tile in ct.get_nearby_tiles():
            self.network.discard(tile)
        own = ct.get_team()
        for entity in ct.get_nearby_buildings():
            spot = ct.get_position(entity)
            kind = ct.get_entity_type(entity)
            if kind in FLOW:
                if ct.get_team(entity) == own:
                    known[spot] = BELT
                    self.network.add(spot)
                else:
                    known[spot] = BUSY
            elif kind == EntityType.CORE:
                for tile in footprint(spot):
                    known[tile] = BUSY
                if ct.get_team(entity) != own:
                    ct.write_store(ENEMY_CORE, pack(spot))
            elif kind in BLOCKING:
                known[spot] = BUSY
        for tile in self.core_tiles:
            known[tile] = BELT
        self.network.update(self.core_tiles)

    def _claimed(self, ct: Controller) -> set[Position]:
        mine = CLAIM_BASE + (self.index % CLAIM_SLOTS) if self.index is not None else -1
        taken = set()
        for slot in range(CLAIM_BASE, CLAIM_BASE + CLAIM_SLOTS):
            if slot == mine:
                continue
            spot = unpack(ct.read_store(slot))
            if spot is not None:
                taken.add(spot)
        return taken

    def _publish_claim(self, ct: Controller) -> None:
        if self.index is not None:
            slot = CLAIM_BASE + (self.index % CLAIM_SLOTS)
            ct.write_store(slot, pack(self.ore) if self.ore is not None else 0)

    # ------------------------------------------------------------------
    # Choosing and reaching the next harvester site
    # ------------------------------------------------------------------

    def _seek(self, ct: Controller, position: Position) -> None:
        if self.ore is None and ct.get_current_round() >= self.retry_after:
            self._choose(ct, position)
            if self.ore is None:
                self.retry_after = ct.get_current_round() + 3
        if self.ore is None:
            self._explore(ct, position)
            return
        stand = self.belt[0] if self.belt else self.anchor
        if position == stand:
            self.phase = "harvest"
            self.idle = 0
            self._lay(ct, position)
            return
        if self._walk(ct, position, {stand}):
            self.idle = 0
        else:
            self.idle += 1
            if self.idle > 12:
                self._reset()

    def _choose(self, ct: Controller, position: Position) -> None:
        if ct.get_cpu_time_elapsed() > CPU_BUDGET:
            return
        depths = self._network_depths()
        if not depths:
            return
        taken = self._claimed(ct)
        budget = ct.get_global_resources()
        harvester_cost = ct.get_harvester_cost()
        conveyor_cost = ct.get_conveyor_cost()

        best = None
        best_score = None
        for tile, depth in depths.items():
            if self.known.get(tile) != ORE or tile in taken or depth < 1:
                continue
            wire = depth - 1
            if harvester_cost + wire * conveyor_cost > budget:
                continue
            # Trunk reuse is the whole point: buy as little new belt as
            # possible, and only then prefer a short walk.
            score = 3 * wire + taxicab(position, tile)
            if best_score is None or score < best_score:
                best, best_score = tile, score
        if best is None:
            return
        route = self._route(best)
        if route is None:
            return
        belt, anchor = route
        # A harvester touching the core with no belt between them has nowhere
        # to put its output, so that ore is left for a longer route later.
        if not belt and anchor in self.core_tiles:
            return
        self.ore, self.belt, self.anchor = best, belt, anchor

    def _network_depths(self) -> dict[Position, int]:
        """Steps from the live network to each reachable tile.

        Ore tiles are terminal: a belt may end beside one, never run through
        it, because the tile is about to carry a harvester.
        """

        known = self.known
        depth: dict[Position, int] = {}
        queue: deque[Position] = deque()
        for tile in self.network:
            depth[tile] = 0
            queue.append(tile)
        seen = 0
        while queue and seen < SEARCH_LIMIT:
            current = queue.popleft()
            seen += 1
            step = depth[current] + 1
            for direction in CARDINALS:
                nxt = current.add(direction)
                if nxt in depth:
                    continue
                code = known.get(nxt)
                if code is None or code in (WALL, BUSY):
                    continue
                depth[nxt] = step
                if code != ORE:
                    queue.append(nxt)
        return depth

    def _route(self, ore: Position) -> tuple[list[Position], Position] | None:
        """Shortest belt run from an ore tile back to the live network.

        Returns the belt tiles ordered outward-to-inward plus the network
        tile they feed.  Only empty tiles may carry belt.
        """

        known = self.known
        parent: dict[Position, Position | None] = {ore: None}
        queue: deque[Position] = deque([ore])
        seen = 0
        while queue and seen < SEARCH_LIMIT:
            current = queue.popleft()
            seen += 1
            if current != ore and current in self.network:
                chain = []
                node = current
                while node is not None:
                    chain.append(node)
                    node = parent[node]
                chain.reverse()  # ore, belt..., anchor
                return chain[1:-1], chain[-1]
            for direction in CARDINALS:
                nxt = current.add(direction)
                if nxt in parent:
                    continue
                if nxt in self.network:
                    parent[nxt] = current
                    queue.append(nxt)
                    continue
                if known.get(nxt) != FREE:
                    continue
                parent[nxt] = current
                queue.append(nxt)
        return None

    # ------------------------------------------------------------------
    # Laying the trunk
    # ------------------------------------------------------------------

    def _lay(self, ct: Controller, position: Position) -> None:
        """Harvester first, then walk inward turning the route into belt.

        A builder cannot build under itself, so each belt tile is placed from
        the next tile inward, and the last one from beside the anchor.
        """

        if self.ore is None or self.anchor is None:
            self._reset()
            return

        if self.phase == "harvest":
            if ct.get_action_cooldown() != 0:
                return
            if self.known.get(self.ore) != ORE:
                self._reset()
                return
            if ct.can_build_harvester(self.ore):
                ct.build_harvester(self.ore)
                self.known[self.ore] = BUSY
                if not self.belt:
                    self._reset()
                    return
                self.phase = "belt"
                self.leg = 0
                self.idle = 0
                return
            self.idle += 1
            if self.idle > 10:
                self._reset()
            return

        # phase == "belt": a builder cannot build under itself, so each belt
        # tile is placed from a neighbour -- normally the next tile inward.
        if self.leg >= len(self.belt):
            self._reset()
            return
        tile = self.belt[self.leg]
        ahead = self.belt[self.leg + 1] if self.leg + 1 < len(self.belt) else self.anchor
        facing = step_between(tile, ahead)
        if facing is None:
            self._reset()
            return

        # The core is solid, so the tile feeding it must be built from the side.
        stand = ahead if self._standable(ahead) else self._beside(tile)
        if stand is None:
            self._reset()
            return
        if position != stand:
            if self._walk(ct, position, {stand}):
                self.idle = 0
            else:
                self.idle += 1
                if self.idle > 14:
                    self._reset()
            return

        if ct.get_action_cooldown() != 0:
            return
        if ct.can_build_conveyor(tile, facing):
            ct.build_conveyor(tile, facing)
            self.known[tile] = BELT
            self.network.add(tile)
            self.leg += 1
            self.idle = 0
            if self.leg >= len(self.belt):
                self._reset()
            return
        if self.known.get(tile) == BELT:
            self.leg += 1
            return
        self.idle += 1
        if self.idle > 14:
            self._reset()

    def _standable(self, tile: Position) -> bool:
        return tile not in self.core_tiles and self.known.get(tile) in WALKABLE

    def _beside(self, tile: Position) -> Position | None:
        """A tile a builder can occupy while building on ``tile``."""

        spots = [
            tile.add(direction)
            for direction in CARDINALS
            if self._standable(tile.add(direction)) and tile.add(direction) != self.ore
        ]
        if not spots:
            return None
        return min(spots, key=lambda spot: (taxicab(spot, self.anchor), spot.y, spot.x))

    def _reset(self) -> None:
        self.ore = None
        self.belt = []
        self.anchor = None
        self.phase = "seek"
        self.leg = 0
        self.idle = 0

    # ------------------------------------------------------------------
    # Navigation over remembered tiles
    # ------------------------------------------------------------------

    def _walk(self, ct: Controller, position: Position, goals: set[Position]) -> bool:
        direction = self._first_step(position, goals)
        if direction is not None and ct.can_move(direction):
            ct.move(direction)
            return True
        target = min(goals, key=lambda spot: taxicab(position, spot))
        for fallback in sorted(CARDINALS, key=lambda d: taxicab(position.add(d), target)):
            if ct.can_move(fallback):
                ct.move(fallback)
                return True
        return False

    def _first_step(self, start: Position, goals: set[Position]) -> Direction | None:
        known = self.known
        first: dict[Position, Direction | None] = {start: None}
        queue: deque[Position] = deque([start])
        seen = 0
        while queue and seen < SEARCH_LIMIT:
            current = queue.popleft()
            seen += 1
            if current in goals:
                return first[current]
            for direction in CARDINALS:
                nxt = current.add(direction)
                if nxt in first:
                    continue
                if nxt not in goals:
                    code = known.get(nxt)
                    # The core is solid: a builder may never step onto it.
                    if code is None or code not in WALKABLE or nxt in self.core_tiles:
                        continue
                first[nxt] = direction if current == start else first[current]
                queue.append(nxt)
        return None

    def _explore(self, ct: Controller, position: Position) -> None:
        frontier = self._frontier(position)
        if frontier is not None and frontier != position and self._walk(ct, position, {frontier}):
            return
        far = Position(
            ct.get_map_width() - 2 - self.core.x, ct.get_map_height() - 2 - self.core.y
        )
        if far != position:
            self._walk(ct, position, {far})

    def _frontier(self, position: Position) -> Position | None:
        """Nearest seen tile that still borders something unseen."""

        known = self.known
        visited = {position}
        queue: deque[Position] = deque([position])
        seen = 0
        while queue and seen < SEARCH_LIMIT:
            current = queue.popleft()
            seen += 1
            for direction in CARDINALS:
                nxt = current.add(direction)
                if nxt in visited:
                    continue
                code = known.get(nxt)
                if code is None:
                    return current
                visited.add(nxt)
                if code in WALKABLE and nxt not in self.core_tiles:
                    queue.append(nxt)
        return None

    # ------------------------------------------------------------------
    # Defence
    # ------------------------------------------------------------------

    def _fight(self, ct: Controller, position: Position, threat: Position | None) -> bool:
        """Guns first, then chip enemy structures, then patch the core."""

        if ct.get_action_cooldown() != 0:
            return False
        own = ct.get_team()
        hostile_units: list[tuple[int, int, Position]] = []
        hostile_builds: list[Position] = []
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) == own:
                continue
            spot = ct.get_position(entity)
            kind = ct.get_entity_type(entity)
            if kind in THREATS or kind == EntityType.BUILDER_BOT:
                rank = 0 if kind in THREATS else 1
                home = taxicab(spot, self.core)
                hostile_units.append((rank, home, spot))
            else:
                hostile_builds.append(spot)

        for spot in hostile_builds:
            if taxicab(position, spot) == 1 and ct.can_fire(spot):
                ct.fire(spot)
                return True

        if threat is not None:
            for tile in self.core_tiles:
                if taxicab(position, tile) == 1 and ct.can_heal(tile):
                    ct.heal(tile)
                    return True
        return False

    # ------------------------------------------------------------------
    # Turrets
    # ------------------------------------------------------------------

    def _gunner(self, ct: Controller) -> None:
        target = ct.get_gunner_target()
        if target is not None and ct.can_fire(target):
            ct.fire(target)
            return
        position = ct.get_position()
        own = ct.get_team()
        seen = [
            ct.get_position(entity)
            for entity in ct.get_nearby_entities()
            if ct.get_team(entity) != own
        ]
        aim = min(seen, key=lambda spot: taxicab(position, spot)) if seen else unpack(
            ct.read_store(THREAT)
        ) or unpack(ct.read_store(ENEMY_CORE))
        if aim is None:
            return
        facing = position.direction_to(aim)
        if facing != Direction.CENTRE and ct.can_rotate(facing):
            ct.rotate(facing)

    def _sentinel(self, ct: Controller) -> None:
        own = ct.get_team()
        position = ct.get_position()
        spots = [
            ct.get_position(entity)
            for entity in ct.get_nearby_entities()
            if ct.get_team(entity) != own
        ]
        for spot in sorted(spots, key=lambda s: taxicab(position, s)):
            if ct.can_fire(spot):
                ct.fire(spot)
                return
