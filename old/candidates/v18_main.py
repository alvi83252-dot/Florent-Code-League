"""Florent Code League bot: Relay Siege adaptive economy and artillery.

Design highlights
-----------------
* Phase-driven jobs prevent a one-dimensional rush or overbuilt economy.
* Each harvester is connected by the worker's recorded return path, so routes
  stay valid under fog of war and terminate at an actual Core footprint tile.
* Claim leases, route watches, and a defensive screen make the economy
  recoverable rather than merely fast on a clean map.
* Cached optimistic A* uses only known walls; unseen terrain is optimistically
  traversable and a short local fallback handles newly revealed obstacles.
* Confirmed enemy Cores are monotonic Store facts.  Builders construct
  Sentinel platforms only when can_fire_from proves the exact firing lane.

The file intentionally has no third-party dependencies.  It is designed for
the fcode 2.3.6 Python 3.12/3.13 runtime.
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

ALL_DIRECTIONS = (
    Direction.NORTH,
    Direction.NORTHEAST,
    Direction.EAST,
    Direction.SOUTHEAST,
    Direction.SOUTH,
    Direction.SOUTHWEST,
    Direction.WEST,
    Direction.NORTHWEST,
)

DIR_FROM_DELTA = {
    (0, -1): Direction.NORTH,
    (1, 0): Direction.EAST,
    (0, 1): Direction.SOUTH,
    (-1, 0): Direction.WEST,
}

# The Store is deliberately a small phase bus, not a distributed database.
# Writes are delayed by one turn, so slots with multiple writers carry
# monotonic facts (a confirmed Core / candidate refutation) or short leases.
SLOT_CORE = 0
SLOT_ENEMY_CORE = 1
SLOT_PHASE = 3
SLOT_THREAT = 4
SLOT_SIEGE_LOCK = 5
SLOT_AMMO_REQUEST = 6
SLOT_DEFENCE_LOCK = 7
SLOT_CLAIM_BASE = 8
CLAIM_SLOTS = 5
SLOT_REFUTE_BASE = 13

PHASE_DISCOVER = 1
PHASE_ECON = 2
PHASE_PRESSURE = 3
PHASE_HOLD = 4
PHASE_ENDGAME = 5

# Personas are biases, not permanent jobs.  The hard priority in the Builder
# loop always lets a miner repair a threatened Core or finish a live lane.
PERSONA_CARTOGRAPHER = 0
PERSONA_COURIER = 1
PERSONA_MINER = 2
PERSONA_WARDEN = 3
PERSONA_VANGUARD = 4


CLAIM_LEASE_ROUNDS = 28
CLAIM_STALE_WINDOW = 64


def pack_position(pos: Position, width: int, height: int) -> int:
    """Store a row-major map position as a non-zero u32.

    The old five-bit x encoding only worked on 30x30 boards.  A row-major
    encoding is independent of aspect ratio: the reader already knows the
    current map width.  A Florent Store value is an unsigned 32-bit integer;
    impossible-to-materialise boards beyond that range fail closed as
    ``unknown`` instead of aliasing a coordinate.
    """

    if (
        width <= 0
        or height <= 0
        or not (0 <= pos.x < width and 0 <= pos.y < height)
    ):
        return 0
    tile_id = pos.x + pos.y * width
    return tile_id + 1 if 0 <= tile_id < 0xFFFFFFFF else 0


def unpack_position(value: int, width: int, height: int) -> Position | None:
    if value <= 0 or width <= 0 or height <= 0:
        return None
    tile_id = value - 1
    x = tile_id % width
    y = tile_id // width
    if 0 <= x < width and 0 <= y < height:
        return Position(x, y)
    return None


def _claim_layout(width: int, height: int) -> tuple[int, int]:
    """Return dynamic tile-bit width and expiry mask for a u32 claim lease.

    The tile payload is one-based, reserving zero as the Store sentinel.  A
    practical game board leaves at least seven bits for the lease clock;
    beyond that physically unreasonable size, claims are disabled rather
    than decoded to a different coordinate.
    """

    if width <= 0 or height <= 0:
        return 0, 0
    cells = width * height
    # ``tile + 1`` must fit entirely below the expiry field.  In particular,
    # a 16x16 board has 256 cells: ceil(log2(cells)) alone would make its
    # final tile carry into the clock field.
    tile_bits = max(1, cells.bit_length())
    expiry_bits = min(10, 32 - tile_bits)
    if expiry_bits < 7:
        return tile_bits, 0
    return tile_bits, (1 << expiry_bits) - 1


def pack_claim(pos: Position, expiry_round: int, width: int, height: int) -> int:
    """Pack a dimension-aware tile id and short lease into a non-zero u32."""

    tile_bits, expiry_mask = _claim_layout(width, height)
    if not (0 <= pos.x < width and 0 <= pos.y < height):
        return 0
    tile_id = pos.x + pos.y * width
    if (
        expiry_mask == 0
        or tile_id < 0
        or tile_id >= width * height
    ):
        return 0
    return (tile_id + 1) | ((expiry_round & expiry_mask) << tile_bits)


def unpack_live_claim(
    value: int, width: int, height: int, round_number: int
) -> Position | None:
    """Return a live short lease, otherwise None.

    A short time-to-live releases a claim if its Builder is killed or shoved
    away.  The clock width adapts to the number of tiles, while preserving a
    safe half-modulus expiry test.
    """

    tile_bits, expiry_mask = _claim_layout(width, height)
    if value <= 0 or expiry_mask == 0:
        return None
    tile = (value & ((1 << tile_bits) - 1)) - 1
    expires = (value >> tile_bits) & expiry_mask
    remaining = (expires - (round_number & expiry_mask)) & expiry_mask
    max_live = min(CLAIM_STALE_WINDOW, ((expiry_mask + 1) // 2) - 1)
    if remaining == 0 or remaining > max_live:
        return None
    if tile < 0 or tile >= width * height:
        return None
    x = tile % width
    y = tile // width
    if 0 <= x < width and 0 <= y < height:
        return Position(x, y)
    return None


def manhattan(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


def core_tiles(core: Position) -> tuple[Position, Position, Position, Position]:
    """Return the four tiles in a Core's documented 2x2 footprint."""

    return (
        core,
        Position(core.x + 1, core.y),
        Position(core.x, core.y + 1),
        Position(core.x + 1, core.y + 1),
    )


class Player:
    """One instance exists per unit, so all non-Store state is unit-local."""

    def __init__(self) -> None:
        # Generic map and identity state.
        self.width = 0
        self.height = 0
        self.terrain: bytearray | None = None  # 0 unseen, 1 traversable, 2 wall
        self.neighbors: list[tuple[int, ...]] | None = None
        self.positions: list[Position] | None = None
        self.hard_blocks: set[int] = set()  # known Core footprints
        self.enemy_core_blocks: set[int] = set()
        self.known_blocked: set[int] = set()  # seen non-passable buildings
        # Buildings are dynamic.  Unlike terrain and Core footprints, a
        # remembered turret/conveyor must expire when its owner destroys it
        # outside this Builder's vision, otherwise old observations turn into
        # imaginary walls and artillery targets.
        self.building_seen: dict[int, int] = {}
        self.core_pos: Position | None = None
        self.enemy_core: Position | None = None
        self.unit_id = -1
        self.role = PERSONA_MINER
        self.claim_slot = -1
        self.claimed_ore = -1
        self.claim_round = -1000
        self.claim_best_distance = 10**9
        self.claim_progress_round = -1000
        self.completed_routes: list[list[int]] = []
        self.patrol_route = 0
        self.patrol_cursor = 0
        self.last_patrol_round = -1000
        self.enemy_buildings: dict[int, EntityType] = {}
        self.friendly_conveyors: dict[int, Direction] = {}
        self.local_enemies: list[tuple[Position, int, EntityType]] = []
        self.siege_site = -1

        # Navigation state.  The path contains flattened tile ids, starting
        # with the next tile to walk to.  It is rebuilt only when necessary.
        self.path: list[int] = []
        self.path_index = 0
        self.path_goal = -1
        self.blocked_steps = 0
        self.recent: list[int] = []
        self.history: list[int] = []
        self.last_scan_round = -1000
        self.visible_round = -1000
        self.visible_ids: set[int] = set()
        self.visible_ores: list[int] = []

        # Harvester-to-Core construction state.  route[0] is the Harvester
        # tile; route[1:] are conveyor tiles, ordered from source to Core.
        self.route: list[int] | None = None
        self.route_index = 0
        self.final_stand = -1
        self.scout_target: Position | None = None
        self.scout_stage = 0
        self.fallback_stage = 0

        # Core-local state.
        self.spawned = 0
        self.last_core_hp = -1

    # ------------------------------------------------------------------
    # Entry point / unit dispatch
    # ------------------------------------------------------------------

    def run(self, ct: Controller) -> None:
        """Never let an incidental API edge case permanently kill this unit."""

        try:
            kind = ct.get_entity_type()
            if kind == EntityType.CORE:
                self._run_core(ct)
            elif kind == EntityType.BUILDER_BOT:
                self._run_builder(ct)
            elif kind == EntityType.GUNNER:
                self._run_gunner(ct)
            elif kind == EntityType.SENTINEL:
                self._run_sentinel(ct)
        except Exception:
            # The engine permanently destroys a unit after an uncaught
            # exception.  All mutations are still guarded with can_* checks;
            # this is only a final safety net for visibility/version edges.
            return

    # ------------------------------------------------------------------
    # Lightweight coordinate and map helpers
    # ------------------------------------------------------------------

    def _ensure_world(self, ct: Controller) -> None:
        if self.width:
            return
        self.width = ct.get_map_width()
        self.height = ct.get_map_height()
        self.terrain = bytearray(self.width * self.height)
        neighbors: list[tuple[int, ...]] = []
        positions: list[Position] = []
        for y in range(self.height):
            for x in range(self.width):
                positions.append(Position(x, y))
                adjacent: list[int] = []
                if y:
                    adjacent.append(x + (y - 1) * self.width)
                if x + 1 < self.width:
                    adjacent.append(x + 1 + y * self.width)
                if y + 1 < self.height:
                    adjacent.append(x + (y + 1) * self.width)
                if x:
                    adjacent.append(x - 1 + y * self.width)
                neighbors.append(tuple(adjacent))
        self.neighbors = neighbors
        self.positions = positions

    def _tile_id(self, pos: Position) -> int:
        return pos.x + pos.y * self.width

    def _position(self, tile_id: int) -> Position:
        if self.positions is not None:
            return self.positions[tile_id]
        return Position(tile_id % self.width, tile_id // self.width)

    def _in_bounds(self, pos: Position) -> bool:
        return 0 <= pos.x < self.width and 0 <= pos.y < self.height

    def _oriented_tile_key(self, tile_id: int) -> int:
        """A Core-relative, transpose-canonical coordinate tie-breaker.

        Absolute north-west ordering makes a rotationally symmetric strategy
        behave differently when it is assigned the south-east Core.  Mirror
        each axis on which our Core starts beyond the map midpoint so equal
        A* and target choices remain rotationally fair.  Canonicalising the
        long axis first also aligns wide boards with their tall transposes for
        otherwise equal decisions.
        """

        x = tile_id % self.width
        y = tile_id // self.width
        width = self.width
        height = self.height
        core_x = self.core_pos.x if self.core_pos is not None else -1
        core_y = self.core_pos.y if self.core_pos is not None else -1
        if height > width:
            x, y = y, x
            core_x, core_y = core_y, core_x
            width, height = height, width
        if self.core_pos is not None:
            if 2 * core_x + 1 > width:
                x = width - 1 - x
            if 2 * core_y + 1 > height:
                y = height - 1 - y
        return x + y * width

    def _oriented_position_key(self, pos: Position) -> int:
        return self._oriented_tile_key(self._tile_id(pos))

    def _direction_between(self, source_id: int, target_id: int) -> Direction | None:
        source = self._position(source_id)
        target = self._position(target_id)
        return DIR_FROM_DELTA.get((target.x - source.x, target.y - source.y))

    def _ordered_neighbors(self, tile_id: int) -> tuple[int, ...]:
        """Return cardinal neighbours in the Core-normalized tie order.

        FIFO searches otherwise inherit the raw N/E/S/W insertion order from
        map construction.  Their parent choice is part of a future logistics
        route, so normalize that order just as cached A* normalizes its heap
        ties.  There are at most four neighbours and this is used only in
        bounded/local searches or at a Harvester commitment.
        """

        if self.neighbors is None:
            return ()
        return tuple(sorted(self.neighbors[tile_id], key=self._oriented_tile_key))

    def _set_core(self, core: Position | None) -> None:
        if core is None:
            return
        self.core_pos = core
        for tile in core_tiles(core):
            if self._in_bounds(tile):
                self.hard_blocks.add(self._tile_id(tile))

    def _set_enemy_core(self, core: Position | None) -> None:
        if core is None:
            return
        if self.enemy_core == core:
            return
        # A Core can first be observed through any tile in its 2x2
        # footprint.  If a stale Store value or an old scan supplied a
        # shifted anchor, replace that footprint instead of leaving phantom
        # blockers in the navigation graph.
        for tile_id in self.enemy_core_blocks:
            self.hard_blocks.discard(tile_id)
        self.enemy_core_blocks.clear()
        self.enemy_core = core
        for tile in core_tiles(core):
            if self._in_bounds(tile):
                tile_id = self._tile_id(tile)
                self.hard_blocks.add(tile_id)
                self.enemy_core_blocks.add(tile_id)

    def _ingress_direction(self, pos: Position) -> Direction | None:
        """Direction from a passable tile into any tile of our 2x2 Core."""

        if self.core_pos is None:
            return None
        for direction in CARDINALS:
            neighbor = pos.add(direction)
            if (
                self.core_pos.x <= neighbor.x <= self.core_pos.x + 1
                and self.core_pos.y <= neighbor.y <= self.core_pos.y + 1
            ):
                return direction
        return None

    def _read_store_position(self, ct: Controller, slot: int) -> Position | None:
        return unpack_position(ct.read_store(slot), self.width, self.height)

    def _find_own_core(self, ct: Controller) -> Position | None:
        own_team = ct.get_team()
        for entity_id in ct.get_nearby_entities():
            if (
                ct.get_entity_type(entity_id) == EntityType.CORE
                and ct.get_team(entity_id) == own_team
            ):
                return ct.get_position(entity_id)
        return None

    # ------------------------------------------------------------------
    # Core: phase bus, bounded roster, ammunition reserve
    # ------------------------------------------------------------------

    def _run_core(self, ct: Controller) -> None:
        self._ensure_world(ct)
        core = ct.get_position()
        self._set_core(core)

        # Enemy-Core publication remains scout-owned.  A Core can sometimes
        # see the opponent before the opening roster is in place; publishing
        # that fact immediately turns a short-axis economy into a premature
        # pressure phase, so retain the confirmed team observation instead.
        enemy = self._read_store_position(ct, SLOT_ENEMY_CORE)
        if enemy is not None:
            self._set_enemy_core(enemy)

        ct.write_store(SLOT_CORE, pack_position(core, self.width, self.height))
        round_number = ct.get_current_round()
        own_team = ct.get_team()
        nearby_entities = ct.get_nearby_entities()

        # Threat is an expiry, rather than a single round's boolean.  It lets
        # a warden react after a hostile leaves Core vision without locking the
        # entire team into defence for the rest of the match.
        threat_until = ct.read_store(SLOT_THREAT)
        enemy_near_core = False
        for entity_id in nearby_entities:
            if ct.get_team(entity_id) == own_team:
                continue
            entity_type = ct.get_entity_type(entity_id)
            if entity_type not in (
                EntityType.BUILDER_BOT,
                EntityType.GUNNER,
                EntityType.SENTINEL,
                EntityType.LAUNCHER,
            ):
                continue
            enemy_pos = ct.get_position(entity_id)
            # Core vision reaches six tiles, but a visible Builder at that
            # distance is not an active core attack.  Use a deliberately
            # type-aware danger envelope and let actual HP loss extend the
            # alarm immediately.  This prevents compact maps from entering
            # permanent HOLD just because opening scouts can see each other.
            threat_radius_sq = {
                EntityType.BUILDER_BOT: 4,
                # A short-range Gunner can still dismantle the ingress,
                # defenders, or first route before its ray reaches the Core.
                # Treat that tactical five-tile envelope conservatively;
                # actual firing geometry remains enforced for construction.
                EntityType.GUNNER: 25,
                EntityType.SENTINEL: 36,
                EntityType.LAUNCHER: 25,
            }[entity_type]
            if min(
                enemy_pos.distance_squared(tile) for tile in core_tiles(core)
            ) <= threat_radius_sq:
                enemy_near_core = True
                break
        # Damage is direct evidence of an active lane even when the attacking
        # turret sits just outside Core vision.  Refresh the lease only on a
        # *new* HP drop: treating any unrepaired chip as new damage kept the
        # whole team permanently in HOLD after one harmless Builder hit.
        core_hp = ct.get_hp()
        core_took_damage = self.last_core_hp >= 0 and core_hp < self.last_core_hp
        self.last_core_hp = core_hp
        if enemy_near_core or core_took_damage:
            threat_until = round_number + 24
        elif threat_until < round_number:
            threat_until = 0
        ct.write_store(SLOT_THREAT, threat_until)

        # A confirmed Core is not by itself a signal to sacrifice the income
        # race.  On a short board a Sentinel can pay for itself before a new
        # Harvester; on a long board it cannot.  Keep the teams in an economy
        # posture until the walking separation makes a real siege timely.
        enemy_distance = (
            manhattan(core, enemy) if enemy is not None else self.width + self.height
        )
        # A confirmed nearby Core justifies one early contact platform, but
        # not an all-builder rush before the first harvesters exist.  Strong
        # close-map play opens a Gunner quickly *and* establishes income; the
        # short warm-up below gives the complementary opening roster room to
        # do both.  Longer separations retain the economy-first schedule.
        pressure_round = 12
        if enemy_distance > 12:
            pressure_round = 24
        if enemy_distance > 16:
            pressure_round = 72
        if enemy_distance > 24:
            pressure_round = 132

        if round_number >= 880:
            phase = PHASE_ENDGAME
        # Store zero means "no threat".  At round zero it would otherwise
        # compare equal and falsely spend the opening bank on ammunition.
        elif threat_until >= round_number and round_number > 0:
            phase = PHASE_HOLD
        elif enemy is not None and round_number >= pressure_round:
            phase = PHASE_PRESSURE
        elif round_number < 44:
            phase = PHASE_DISCOVER
        else:
            phase = PHASE_ECON

        ct.write_store(SLOT_PHASE, phase)

        # The opening needs enough bodies to mine, scout, screen, and repair
        # concurrently.  Real competitive games establish five complementary
        # Builders immediately; later growth is staged and the total placement
        # budget leaves headroom to replace frontline casualties.
        resources = ct.get_global_resources()
        worker_cost = ct.get_builder_bot_cost()
        area = self.width * self.height
        # ``spawned`` is a placement counter, not a live-worker census.  It
        # must therefore leave deliberate replacement headroom: frontline
        # Builders, scouts, and miners do die in real games.  The cadence
        # below follows the observed strong-game shape (five immediately,
        # then gradual growth), while the total budget stays below the team
        # unit cap even on a large board.
        worker_cap = max(12, min(18, 10 + area // 140))
        desired_workers = 5
        if round_number >= 30:
            desired_workers = min(worker_cap, 6)
        if round_number >= 100:
            desired_workers = min(worker_cap, 8)
        if round_number >= 220:
            desired_workers = min(worker_cap, 10)
        if round_number >= 480:
            desired_workers = worker_cap

        route_reserve = ct.get_harvester_cost() + 3 * ct.get_conveyor_cost()
        can_expand = resources >= worker_cost + (
            0 if self.spawned < 5 else route_reserve
        )

        if (
            self.spawned < desired_workers
            and ct.get_action_cooldown() == 0
            and can_expand
        ):
            for spawn_pos in self._spawn_positions(core):
                if ct.can_spawn(spawn_pos):
                    ct.spawn_builder(spawn_pos)
                    self.spawned += 1
                    break

        # Combat requests are published only by a turret with a real target or
        # a Builder that has just proven a firing lane.  A small just-in-time
        # stock lets a new Gunner fire next turn without stranding a Harvester
        # worth of titanium in unused ammunition.
        resources = ct.get_global_resources()
        ammo = ct.get_global_ammo()
        requested_until = ct.read_store(SLOT_AMMO_REQUEST)
        requested = requested_until > 0 and requested_until >= round_number
        if requested:
            ammo_target = 32
        elif phase == PHASE_HOLD and enemy_near_core:
            ammo_target = 12
        else:
            ammo_target = 0
        reserve = max(
            route_reserve,
            self._opening_route_reserve(ct) if round_number < 84 else 0,
            worker_cost if self.spawned < desired_workers else 0,
        )
        spare = resources - reserve
        amount = min(32, ammo_target - ammo, spare)
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    def _opening_route_reserve(self, ct: Controller) -> int:
        """Keep enough titanium for one complete first income lane.

        An early verified Gunner is useful, but ammunition must not consume
        the capital needed to turn a nearby ore tile into a Harvester plus a
        safe return route.  The estimate scales with board perimeter and is
        capped so long boards still transition to pressure promptly.
        """

        conveyors = min(12, max(4, (self.width + self.height) // 4))
        return (
            ct.get_harvester_cost()
            + conveyors * ct.get_conveyor_cost()
            + max(8, 3 * ct.get_conveyor_cost())
        )

    def _spawn_ring(self, core: Position) -> list[Position]:
        """Return the Core ring in the stable order used for personas.

        Using the full 2x2 ring fixes the common starter-bot bug that checks
        only positions surrounding the Core's top-left tile.  New Builders
        derive their opening persona from this immutable starting tile rather
        than a delayed global role stamp, which could be read by two newborns
        on consecutive spawn turns.
        """

        candidates: list[Position] = []
        for dy in range(-1, 3):
            for dx in range(-1, 3):
                if 0 <= dx <= 1 and 0 <= dy <= 1:
                    continue
                pos = Position(core.x + dx, core.y + dy)
                if self._in_bounds(pos):
                    candidates.append(pos)
        centre = Position(self.width // 2, self.height // 2)

        # Prefer cardinally Core-adjacent spawn tiles.  They let a worker's
        # recorded trail end at a valid conveyor ingress immediately.
        candidates.sort(
            key=lambda pos: (
                0 if self._ingress_direction(pos) is not None else 1,
                manhattan(pos, centre),
                self._oriented_position_key(pos),
            )
        )
        return candidates

    def _spawn_positions(self, core: Position) -> list[Position]:
        """Rotate the stable ring so each consecutive spawn gets a new tile."""

        candidates = self._spawn_ring(core)
        if candidates:
            shift = self.spawned % len(candidates)
            return candidates[shift:] + candidates[:shift]
        return candidates

    def _spawn_position_role(self, pos: Position) -> int:
        """Return a deterministic persona from a Builder's birth tile."""

        if self.core_pos is None:
            return PERSONA_COURIER
        ring = self._spawn_ring(self.core_pos)
        try:
            rank = ring.index(pos)
        except ValueError:
            return PERSONA_COURIER
        roster = (
            PERSONA_CARTOGRAPHER,
            PERSONA_MINER,
            PERSONA_VANGUARD,
            PERSONA_WARDEN,
            PERSONA_COURIER,
            PERSONA_VANGUARD,
            PERSONA_MINER,
            PERSONA_CARTOGRAPHER,
        )
        return roster[rank % len(roster)]

    def _has_close_confirmed_enemy_core(self) -> bool:
        return (
            self.core_pos is not None
            and self.enemy_core is not None
            and manhattan(self.core_pos, self.enemy_core) <= 12
        )

    def _is_primary_vanguard(self) -> bool:
        """Whether this Builder owns the first Vanguard ring position."""

        if self.core_pos is None or not self.history:
            return False
        ring = self._spawn_ring(self.core_pos)
        return (
            len(ring) > 2
            and self.history[0] == self._tile_id(ring[2])
        )

    # ------------------------------------------------------------------
    # Builder: sensing, tactical action selection, logistics and movement
    # ------------------------------------------------------------------

    def _run_builder(self, ct: Controller) -> None:
        self._ensure_world(ct)
        pos = ct.get_position()
        if self.unit_id < 0:
            self.unit_id = ct.get_id()
            self._record_history(pos)

        if self.core_pos is None:
            self._set_core(self._find_own_core(ct))
        if self.core_pos is None:
            self._set_core(self._read_store_position(ct, SLOT_CORE))
        if self.core_pos is None:
            return
        if self.claim_slot < 0:
            self.role = self._spawn_position_role(pos)
            self.claim_slot = SLOT_CLAIM_BASE + self.role
        stored_enemy = self._read_store_position(ct, SLOT_ENEMY_CORE)
        if stored_enemy is not None:
            self._set_enemy_core(stored_enemy)

        # Observe only when useful.  All map access is restricted to tiles the
        # Controller reports in vision; unseen cells remain optimistic in A*.
        self._observe(ct, pos)
        self._update_scout_evidence(ct)

        # A confirmed coordinate is monotonic: concurrent scouts can only
        # publish the same 2x2 Core anchor, while the Core never overwrites it.
        if self.enemy_core is not None:
            ct.write_store(
                SLOT_ENEMY_CORE,
                pack_position(self.enemy_core, self.width, self.height),
            )

        round_number = ct.get_current_round()
        phase = ct.read_store(SLOT_PHASE)
        if phase not in (
            PHASE_DISCOVER,
            PHASE_ECON,
            PHASE_PRESSURE,
            PHASE_HOLD,
            PHASE_ENDGAME,
        ):
            phase = PHASE_DISCOVER
        threatened = ct.read_store(SLOT_THREAT) >= round_number and round_number > 0

        # A nearly exhausted unit should not start a scan or path replan.  It
        # can still make a constant-size tactical or movement decision.
        if ct.get_cpu_time_elapsed() > 7600:
            goal = self._fallback_goal(pos)
            if goal is not None:
                self._try_alternate_move(ct, pos, goal)
            return

        # A damaged Core or its immediate screen takes priority over a remote
        # connector.  Otherwise, finishing an already paid-for lane is more
        # valuable than a speculative build.
        if threatened and self._try_emergency_defence(ct, pos):
            return
        if self._try_adjacent_raid(ct, pos):
            return
        if self._try_heal_priority(ct, pos, urgent=threatened):
            return
        if self._try_raid_screen(ct, pos, threatened):
            return

        # A currently visible enemy structure is enough evidence for one
        # early Vanguard contact Gunner; it must not wait for a symmetry
        # guess or a global pressure phase.  Restricting this first probe to
        # the dedicated Vanguard avoids the compact-map failure where every
        # new Builder saw the opposing Core and spent the opening bank on
        # duplicate guns instead of harvesters.  A Core-confirmed close
        # opening can spawn a second Vanguard before the delayed siege lease
        # becomes visible; let only the primary ring Vanguard take that first
        # probe, then retain normal multi-Vanguard pressure elsewhere.
        if (
            self.role == PERSONA_VANGUARD
            and self.siege_site < 0
            and self.visible_round == round_number
            and (
                not self._has_close_confirmed_enemy_core()
                or self._is_primary_vanguard()
            )
            and self._try_offensive_platform(ct, pos, direct_only=True)
        ):
            return

        # Couriers naturally revisit the Core ingress and completed lanes.
        # During a real home alarm they become the mobile reserve, rather
        # than allowing an unlucky entity-id opening to leave the dedicated
        # Warden role unspawned until after a raider has established a gun.
        if (
            threatened
            and self.role == PERSONA_COURIER
            and self._near_our_core(pos, 8)
            and self._try_local_defense(ct, pos, threatened)
        ):
            return

        if self.route is not None:
            self._run_connector(ct, pos)
            return

        # Each Builder retains ownership of its own completed routes.  The
        # inspection cadence is low, but makes a severed Harvester recoverable
        # even if the Courier is elsewhere or dead.
        if self.completed_routes and self._try_watch_route(ct, pos):
            return

        # The Warden owns the first home screen, but is not a permanently
        # idle sentry.  Once the opening is quiet it mines, then can join a
        # confirmed pressure lane; every Builder still has the emergency-
        # defence priority above.
        if self.role == PERSONA_WARDEN and (
            threatened
            or (
                round_number < self._home_watch_until()
                and self._near_our_core(pos, 8)
            )
        ):
            if self._try_defensive_screen(ct, pos) or self._try_local_defense(
                ct, pos, threatened
            ):
                return

        # Vanguards and the released Warden pressure only after a Core is
        # confirmed.  Directly observed contact is handled earlier by the
        # reactive screen, so no turret is bought from a blind symmetry guess.
        attack_phase = phase in (PHASE_PRESSURE, PHASE_ENDGAME)
        warden_can_press = (
            self.role == PERSONA_WARDEN
            and not threatened
            and self.enemy_core is not None
            and attack_phase
            and round_number >= self._home_watch_until()
        )
        if self.role == PERSONA_VANGUARD or warden_can_press:
            if (
                attack_phase
                and self.enemy_core is not None
                and self._try_offensive_platform(ct, pos)
            ):
                return

        if self.enemy_core is not None and phase == PHASE_PRESSURE and (
            self.role == PERSONA_CARTOGRAPHER and round_number >= 90
        ) and self._try_offensive_platform(ct, pos):
            return

        # Cartographers may take a free nearby ore on their route.  The Warden
        # joins the economy once its short opening watch has elapsed; the
        # Vanguard stays available for pressure but still pays its way while
        # the team is deliberately in an economy phase.
        if self.role in (
            PERSONA_CARTOGRAPHER,
            PERSONA_COURIER,
            PERSONA_MINER,
        ) or (
            self.role == PERSONA_WARDEN
            and not threatened
            and round_number >= 20
        ) or (
            self.role == PERSONA_VANGUARD
            and not attack_phase
        ):
            if self._try_build_adjacent_harvester(ct, pos):
                return

        goal = self._choose_builder_goal(ct, pos, phase, threatened)
        if goal is not None:
            self._move_toward(ct, pos, goal)

    def _near_our_core(self, pos: Position, radius: int) -> bool:
        if self.core_pos is None:
            return False
        return min(manhattan(pos, tile) for tile in core_tiles(self.core_pos)) <= radius

    def _home_watch_until(self) -> int:
        """Short opening screen; live contact and damage extend it separately.

        An unconfirmed horizontal/vertical reflection is often a short false
        candidate on a diagonal map.  Letting it freeze the Warden for 58--82
        turns repeatedly sacrificed the real economy.  The threat lease still
        diverts responders instantly once an opponent is actually observed.
        """

        return 24

    def _update_scout_evidence(self, ct: Controller) -> None:
        """Publish one-way symmetry refutations from directly seen evidence."""

        if self.enemy_core is not None:
            return
        # Tile access is legal only for the controller's *current* vision.
        # A cached set is useful for navigation, but must not authorize a
        # sensing query after this Builder has moved on.
        if self.visible_round != ct.get_current_round():
            return
        candidates = self._scout_candidates()
        if candidates is None:
            return
        own_team = ct.get_team()
        for index, candidate in enumerate(candidates):
            tile_id = self._tile_id(candidate)
            if tile_id not in self.visible_ids:
                continue
            building_id = ct.get_tile_building_id(candidate)
            if (
                building_id is not None
                and ct.get_entity_type(building_id) == EntityType.CORE
                and ct.get_team(building_id) != own_team
            ):
                # get_position normalises the top-left anchor even when this
                # visible candidate happens to be another footprint tile.
                self._set_enemy_core(ct.get_position(building_id))
                return
            # A true symmetric Core always occupies its top-left candidate;
            # seeing any other state here disproves only this candidate.
            ct.write_store(SLOT_REFUTE_BASE + index, 1)

    def _candidate_refuted(self, ct: Controller, index: int) -> bool:
        return ct.read_store(SLOT_REFUTE_BASE + index) != 0

    def _observe(
        self, ct: Controller, pos: Position, force: bool = False
    ) -> None:
        round_number = ct.get_current_round()
        close_to_core = self.core_pos is not None and manhattan(pos, self.core_pos) <= 8
        short_interval = self.role in (PERSONA_WARDEN, PERSONA_VANGUARD) or close_to_core
        needs_scan = (
            force
            or
            round_number - self.last_scan_round >= (3 if short_interval else 5)
            or not self.visible_ids
            or self.route is not None
        )
        if not needs_scan:
            return

        terrain = self.terrain
        if terrain is None:
            return

        tiles = ct.get_nearby_tiles()
        visible_ids: set[int] = set()
        ores: list[int] = []
        known_blocked = self.known_blocked
        own_team = ct.get_team()
        enemy_core: Position | None = None
        # A Builder re-learns a forgotten structure the first time it tries
        # to cross that tile.  Forgetting dynamic observations after a short
        # horizon is safer than permanently routing around a destroyed one.
        stale_before = round_number - 64
        for tile_id, seen_round in tuple(self.building_seen.items()):
            if seen_round >= stale_before:
                continue
            del self.building_seen[tile_id]
            known_blocked.discard(tile_id)
            self.enemy_buildings.pop(tile_id, None)
            self.friendly_conveyors.pop(tile_id, None)
        for tile in tiles:
            tile_id = self._tile_id(tile)
            visible_ids.add(tile_id)
            environment = ct.get_tile_env(tile)
            if environment == Environment.WALL:
                terrain[tile_id] = 2
                known_blocked.discard(tile_id)
                self.building_seen.pop(tile_id, None)
                self.enemy_buildings.pop(tile_id, None)
                self.friendly_conveyors.pop(tile_id, None)
            else:
                terrain[tile_id] = 1
                building_id = ct.get_tile_building_id(tile)
                if building_id is None:
                    known_blocked.discard(tile_id)
                    self.building_seen.pop(tile_id, None)
                    self.enemy_buildings.pop(tile_id, None)
                    self.friendly_conveyors.pop(tile_id, None)
                else:
                    self.building_seen[tile_id] = round_number
                    building_type = ct.get_entity_type(building_id)
                    friendly = ct.get_team(building_id) == own_team
                    # Conveyors and splitters are intended logistics roads.
                    # Everything else is a stationary obstacle for a Builder.
                    if friendly and building_type in (
                        EntityType.CONVEYOR,
                        EntityType.SPLITTER,
                    ):
                        known_blocked.discard(tile_id)
                        self.enemy_buildings.pop(tile_id, None)
                        if building_type == EntityType.CONVEYOR:
                            self.friendly_conveyors[tile_id] = ct.get_direction(
                                building_id
                            )
                        else:
                            self.friendly_conveyors.pop(tile_id, None)
                    else:
                        known_blocked.add(tile_id)
                        self.friendly_conveyors.pop(tile_id, None)
                        if not friendly:
                            self.enemy_buildings[tile_id] = building_type
                            if building_type == EntityType.CORE:
                                # Tile iteration visits all four Core tiles;
                                # entity position is the authoritative
                                # top-left anchor used by Store and geometry.
                                enemy_core = ct.get_position(building_id)
                        else:
                            self.enemy_buildings.pop(tile_id, None)
                if (
                    environment == Environment.ORE_TITANIUM
                    and building_id is None
                ):
                    ores.append(tile_id)
        self.visible_ids = visible_ids
        self.visible_ores = ores
        self.last_scan_round = round_number
        self.visible_round = round_number

        local_enemies: list[tuple[Position, int, EntityType]] = []
        for entity_id in ct.get_nearby_entities():
            if ct.get_team(entity_id) == own_team:
                continue
            entity_type = ct.get_entity_type(entity_id)
            entity_pos = ct.get_position(entity_id)
            if entity_type == EntityType.CORE:
                enemy_core = entity_pos
            else:
                local_enemies.append((entity_pos, entity_id, entity_type))
        self.local_enemies = local_enemies
        if enemy_core is not None:
            self._set_enemy_core(enemy_core)

        # In the unusual case a worker began beyond Store visibility, use its
        # direct observation to recover the Core coordinate.
        if self.core_pos is None:
            self._set_core(self._find_own_core(ct))

    def _try_adjacent_raid(self, ct: Controller, pos: Position) -> bool:
        """Attack the highest-value adjacent enemy building when affordable.

        A Builder's damage is inefficient against a Core, but severing a
        terminal conveyor / splitter can idle an entire four-harvester trunk.
        """

        own_team = ct.get_team()
        best_pos: Position | None = None
        best_score = -1
        value = {
            # A healthy 500-HP Core is an exceptionally bad Builder target.
            # A loaded conveyor or a Harvester can instead halt an entire lane
            # for roughly ten shots, so it outranks Core chip damage.
            EntityType.CORE: 15,
            EntityType.SENTINEL: 95,
            EntityType.GUNNER: 85,
            EntityType.LAUNCHER: 75,
            EntityType.CONVEYOR: 72,
            EntityType.SPLITTER: 70,
            EntityType.HARVESTER: 78,
            EntityType.BARRIER: 20,
        }
        for direction in CARDINALS:
            target = pos.add(direction)
            if not self._in_bounds(target):
                continue
            building_id = ct.get_tile_building_id(target)
            if building_id is None or ct.get_team(building_id) == own_team:
                continue
            building_type = ct.get_entity_type(building_id)
            score = value.get(building_type, 10)
            if building_type == EntityType.CORE:
                if ct.get_hp(building_id) <= 28:
                    score = 160
            elif building_type in (EntityType.CONVEYOR, EntityType.SPLITTER):
                # A physical stack on a transport is immediate, observable
                # evidence that this is a live delivery chokepoint.
                try:
                    if ct.get_stored_resource(building_id) is not None:
                        score += 42
                except Exception:
                    pass
            if score > best_score:
                best_score = score
                best_pos = target
        # A Builder attack costs only two titanium.  Do not surrender a
        # decisive adjacent artillery/logistics trade merely because the
        # economy cannot currently afford a new structure.  Keep a modest
        # threshold for low-value Core/barrier chip damage, where saving for
        # a Gunner is normally better.
        if (
            best_pos is not None
            and ct.get_global_resources() >= 2
            and (ct.get_global_resources() >= 24 or best_score >= 70)
            and ct.can_fire(best_pos)
        ):
            ct.fire(best_pos)
            return True
        return False

    def _try_heal_priority(
        self, ct: Controller, pos: Position, urgent: bool = False
    ) -> bool:
        """Repair high-value assets without turning every worker into a medic."""

        own_team = ct.get_team()
        best_pos: Position | None = None
        best_score = 0
        priority = {
            EntityType.CORE: 120,
            EntityType.SENTINEL: 80,
            EntityType.GUNNER: 65,
            EntityType.HARVESTER: 45,
            EntityType.CONVEYOR: 25,
            EntityType.SPLITTER: 25,
            EntityType.BARRIER: 10,
        }
        for direction in CARDINALS:
            target = pos.add(direction)
            if not self._in_bounds(target) or not ct.can_heal(target):
                continue
            building_id = ct.get_tile_building_id(target)
            if building_id is None or ct.get_team(building_id) != own_team:
                continue
            entity_type = ct.get_entity_type(building_id)
            missing_hp = ct.get_max_hp(building_id) - ct.get_hp(building_id)
            score = priority.get(entity_type, 0) + missing_hp
            if not urgent and self.role != PERSONA_WARDEN and entity_type in (
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.BARRIER,
            ):
                continue
            threshold = 1 if urgent and entity_type == EntityType.CORE else 4
            if missing_hp >= threshold and score > best_score:
                best_score = score
                best_pos = target
        if best_pos is not None:
            ct.heal(best_pos)
            return True
        return False

    def _try_sentinel_platform(
        self,
        ct: Controller,
        pos: Position,
        targets: tuple[Position, ...],
        reserve: int = 12,
    ) -> bool:
        """Build a Sentinel only if its actual ray can hit a target tile."""

        cost = ct.get_sentinel_cost()
        if ct.get_global_resources() < cost + reserve:
            return False

        for move_direction in CARDINALS:
            site = pos.add(move_direction)
            if not self._in_bounds(site):
                continue
            if self._near_our_core(site, 3) and self._would_choke_core(site):
                continue
            for target in targets:
                dx = target.x - site.x
                dy = target.y - site.y
                if not (dx == 0 or dy == 0 or abs(dx) == abs(dy)):
                    continue
                facing = site.direction_to(target)
                if (
                    ct.can_build_sentinel(site, facing)
                    and ct.can_fire_from(
                        site, facing, EntityType.SENTINEL, target
                    )
                ):
                    ct.build_sentinel(site, facing)
                    # The Core sees this buffered request next turn and buys
                    # enough ammunition for the platform to fire immediately.
                    ct.write_store(SLOT_AMMO_REQUEST, ct.get_current_round() + 12)
                    return True
        return False

    def _try_emergency_defence(self, ct: Controller, pos: Position) -> bool:
        """Any nearby Builder can screen or heal a currently threatened Core."""

        if not self._near_our_core(pos, 5):
            return False
        if self._try_defensive_screen(ct, pos):
            return True
        return self._try_heal_priority(ct, pos, urgent=True)

    def _would_choke_core(self, candidate: Position) -> bool:
        """Reject a solid screen that would consume the last obvious exit."""

        if self.core_pos is None:
            return True
        open_exits = 0
        for dy in range(-1, 3):
            for dx in range(-1, 3):
                if 0 <= dx <= 1 and 0 <= dy <= 1:
                    continue
                tile = Position(self.core_pos.x + dx, self.core_pos.y + dy)
                if not self._in_bounds(tile) or tile == candidate:
                    continue
                tile_id = self._tile_id(tile)
                if (
                    self.terrain is not None
                    and self.terrain[tile_id] != 2
                    and tile_id not in self.known_blocked
                ):
                    open_exits += 1
        return open_exits < 2

    def _gunner_has_core_lane(self, ct: Controller, source: Position) -> bool:
        """Whether a hypothetical Gunner ray from ``source`` reaches our Core."""

        if self.core_pos is None:
            return False
        for core_tile in core_tiles(self.core_pos):
            facing = source.direction_to(core_tile)
            if facing != Direction.CENTRE and ct.can_fire_from(
                source, facing, EntityType.GUNNER, core_tile
            ):
                return True
        return False

    def _try_defensive_screen(self, ct: Controller, pos: Position) -> bool:
        """Place one barrier only when it intercepts a visible artillery lane."""

        if self.core_pos is None or ct.get_action_cooldown() != 0:
            return False
        round_number = ct.get_current_round()
        if ct.read_store(SLOT_DEFENCE_LOCK) >= round_number:
            return False
        if ct.get_global_resources() < ct.get_barrier_cost() + 18:
            return False
        for enemy_pos, _, enemy_type in self.local_enemies:
            # Sentinel rays explicitly pierce walls and units, so a Barrier
            # cannot screen one.  For a Gunner, ask the exact engine ray
            # predicate instead of assuming cardinal lanes: Gunners can face
            # diagonal compass directions too.
            if enemy_type != EntityType.GUNNER:
                continue
            for core_tile in core_tiles(self.core_pos):
                facing = enemy_pos.direction_to(core_tile)
                if facing == Direction.CENTRE or not ct.can_fire_from(
                    enemy_pos, facing, EntityType.GUNNER, core_tile
                ):
                    continue
                dx, dy = facing.delta()
                # Place immediately outside the hit Core tile, toward the
                # attacker.  It is the shortest possible occupied blocker;
                # skip interior footprint tiles and preserve conveyor exits.
                candidate = Position(
                    core_tile.x - dx, core_tile.y - dy
                )
                if (
                    not self._in_bounds(candidate)
                    or candidate in core_tiles(self.core_pos)
                    or self._tile_id(candidate) in self.friendly_conveyors
                    or self._would_choke_core(candidate)
                ):
                    continue
                if ct.can_build_barrier(candidate):
                    ct.build_barrier(candidate)
                    ct.write_store(SLOT_DEFENCE_LOCK, round_number + 12)
                    return True
        return False

    def _try_local_defense(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> bool:
        if self.core_pos is None:
            return False
        enemies = self.local_enemies
        if not enemies:
            return False
        nearest_pos, _, nearest_type = min(
            enemies,
            key=lambda item: (
                manhattan(pos, item[0]), self._oriented_position_key(item[0])
            ),
        )
        if manhattan(nearest_pos, self.core_pos) > 7:
            return False

        round_number = ct.get_current_round()
        if ct.read_store(SLOT_DEFENCE_LOCK) >= round_number:
            return False
        # A nearby opening Builder is ordinary scouting, not a reason to
        # spend Sentinel-scale capital.  Once it actually damages the Core,
        # the threat lease above makes the defensive response immediate.
        if nearest_type == EntityType.BUILDER_BOT and not threatened:
            return False

        # A hostile Sentinel is the exception to the normal cheap-Gunner
        # rule: its long piercing ray is best answered by one validated
        # counter-Sentinel rather than several short-lane Gunners.  Against
        # all other contacts, preserve the faster rotating Gunner default.
        if (
            nearest_type == EntityType.SENTINEL
            or (
                nearest_type == EntityType.GUNNER
                and self._gunner_has_core_lane(ct, nearest_pos)
            )
        ) and self._try_sentinel_platform(ct, pos, (nearest_pos,), reserve=12):
            ct.write_store(SLOT_DEFENCE_LOCK, round_number + 7)
            return True

        # A cheap rotatable Gunner is the first answer to a nearby contact.
        # It can fire next turn from a just-in-time ammo request and keeps
        # working if a raider changes lane.  A Sentinel is retained only as
        # the wall-piercing/range fallback when this exact Gunner lane is
        # impossible.
        if threatened and ct.get_global_resources() >= ct.get_gunner_cost() + 12:
            for move_direction in CARDINALS:
                site = pos.add(move_direction)
                if not self._in_bounds(site):
                    continue
                facing = site.direction_to(nearest_pos)
                if (
                    ct.can_build_gunner(site, facing)
                    and ct.can_fire_from(
                        site, facing, EntityType.GUNNER, nearest_pos
                    )
                ):
                    ct.build_gunner(site, facing)
                    # A live contact may need a second Gunner next round;
                    # do not use the old multi-turn defensive freeze.
                    ct.write_store(SLOT_DEFENCE_LOCK, round_number)
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True

        if self._try_sentinel_platform(ct, pos, (nearest_pos,), reserve=12):
            ct.write_store(SLOT_DEFENCE_LOCK, round_number + 7)
            return True
        return False

    def _try_raid_screen(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> bool:
        """Answer an observed logistics raid before it dismantles a lane.

        A raid is usually won by the first durable firing lane, not by
        builders trying to out-repair repeated two-damage attacks.  This is
        intentionally reactive: it does not pay a standing-turret tax on a
        peaceful board, but any miner that actually sees a hostile close to a
        source can establish a single shared screen.
        """

        if ct.get_action_cooldown() != 0 or not self.local_enemies:
            return False
        round_number = ct.get_current_round()
        if ct.read_store(SLOT_DEFENCE_LOCK) >= round_number:
            return False

        # The final boolean records a passable local path from this Builder to
        # the hostile.  Vision sees through walls; a Gunner must not respond
        # to a raider on the other side of a sealed divider.
        targets: list[tuple[int, Position, EntityType, bool]] = []
        for enemy_pos, _, enemy_type in self.local_enemies:
            if enemy_type not in (
                EntityType.BUILDER_BOT,
                EntityType.GUNNER,
                EntityType.SENTINEL,
                EntityType.LAUNCHER,
            ):
                continue
            # A Builder in open ground is normal scouting, not a raid.  Only
            # artillery gets the generic local-contact response; an enemy
            # Builder is handled when it reaches the Core/route or begins
            # dealing real damage.  This avoids compact layouts buying five
            # defensive Gunners against harmless starting scouts.
            reachable_from_builder = (
                enemy_type != EntityType.BUILDER_BOT
                and manhattan(pos, enemy_pos) <= 6
                and self._visible_connected(pos, enemy_pos)
            )
            core_danger_radius_sq = {
                EntityType.BUILDER_BOT: 1,
                EntityType.GUNNER: 25,
                EntityType.SENTINEL: 36,
                EntityType.LAUNCHER: 25,
            }[enemy_type]
            near_core = (
                self.core_pos is not None
                and min(
                    enemy_pos.distance_squared(tile) for tile in core_tiles(self.core_pos)
                ) <= core_danger_radius_sq
            )
            if not (reachable_from_builder or near_core):
                continue
            danger = {
                EntityType.SENTINEL: 300,
                EntityType.GUNNER: 260,
                EntityType.LAUNCHER: 150,
                EntityType.BUILDER_BOT: 210,
            }[enemy_type]
            if near_core:
                danger += 80
            targets.append((danger, enemy_pos, enemy_type, reachable_from_builder))
        if not targets:
            return False
        targets.sort(
            key=lambda item: (-item[0], self._oriented_position_key(item[1]))
        )

        route_reserve = max(
            ct.get_harvester_cost() + 2 * ct.get_conveyor_cost(),
            self._opening_route_reserve(ct) if round_number < 84 else 0,
        )
        resources = ct.get_global_resources()

        # Counter a piercing Sentinel with one equally piercing, verified
        # platform.  A short confirmed *diagonal* Core matchup is the one
        # opening exception: opposing Gunners cannot contest a shared axis,
        # so a durable Sentinel prevents the usual double-Gunner rush from
        # repeatedly trading away the first income lane.  Axis-aligned and
        # unconfirmed contacts retain the cheaper Gunner response.
        sentinel_targets = tuple(
            target
            for _, target, enemy_type, _ in targets
            if (
                enemy_type == EntityType.SENTINEL
                or (
                    enemy_type == EntityType.GUNNER
                    and (
                        self._gunner_has_core_lane(ct, target)
                        or (
                            round_number < 32
                            and self.enemy_core is not None
                            and not self._cores_share_lane()
                        )
                    )
                )
            )
        )
        if (
            sentinel_targets
            and resources >= ct.get_sentinel_cost() + route_reserve
            and self._try_sentinel_platform(
                ct, pos, sentinel_targets, reserve=route_reserve
            )
        ):
            ct.write_store(SLOT_DEFENCE_LOCK, round_number + 7)
            return True

        # A cheap, rotatable Gunner is the normal first contact response,
        # including against hostile artillery.  It comes online much sooner
        # than a Sentinel and can keep tracking a moving Builder.
        if resources < ct.get_gunner_cost() + route_reserve:
            gun_targets: list[Position] = []
        else:
            gun_targets = [
                target
                for _, target, _, reachable in targets
                if reachable or threatened
            ]
        for target in gun_targets:
            for move_direction in CARDINALS:
                site = pos.add(move_direction)
                if not self._in_bounds(site):
                    continue
                if self._near_our_core(site, 3) and self._would_choke_core(site):
                    continue
                facing = site.direction_to(target)
                if (
                    ct.can_build_gunner(site, facing)
                    and ct.can_fire_from(site, facing, EntityType.GUNNER, target)
                ):
                    ct.build_gunner(site, facing)
                    ct.write_store(SLOT_DEFENCE_LOCK, round_number)
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True

        # A Sentinel is the deliberate fallback for a visible artillery unit
        # outside a usable Gunner lane.  The shorter lock prevents a failed
        # long shot from suppressing a real close-range response.
        artillery = tuple(
            target
            for _, target, enemy_type, _ in targets
            if enemy_type in (EntityType.GUNNER, EntityType.SENTINEL)
        )
        if (
            artillery
            and resources >= ct.get_sentinel_cost() + route_reserve
            and self._try_sentinel_platform(ct, pos, artillery, reserve=route_reserve)
        ):
            ct.write_store(SLOT_DEFENCE_LOCK, round_number + 7)
            return True
        return False

    def _visible_connected(self, start: Position, goal: Position) -> bool:
        """Whether a nearby raider is on this side of a revealed wall.

        Vision is not occluded by walls, so Manhattan distance alone can make
        two Builders on opposite sides of a sealed divider look like a raid.
        A tiny current-vision flood fill rejects that false positive while
        retaining a proactive rotating Gunner for a genuinely nearby raider.
        """

        if self.terrain is None or self.neighbors is None:
            return False
        start_id = self._tile_id(start)
        goal_id = self._tile_id(goal)
        if start_id not in self.visible_ids or goal_id not in self.visible_ids:
            return False
        queue = [start_id]
        seen = {start_id}
        head = 0
        while head < len(queue) and len(queue) <= 64:
            node = queue[head]
            head += 1
            if node == goal_id:
                return True
            for neighbor in self._ordered_neighbors(node):
                if (
                    neighbor in seen
                    or neighbor not in self.visible_ids
                    or self.terrain[neighbor] == 2
                ):
                    continue
                if len(queue) >= 64:
                    break
                seen.add(neighbor)
                queue.append(neighbor)
        return False

    def _offensive_targets(
        self, direct_only: bool = False
    ) -> list[tuple[int, Position, EntityType]]:
        """Return verified points of interest, with Core and threats first.

        ``direct_only`` is used for an early contact response.  It prevents a
        scout's old observation from being converted into a blind structure
        after that building has been destroyed or moved out of relevance.
        """

        targets: list[tuple[int, Position, EntityType]] = []
        if self.enemy_core is not None and (
            not direct_only
            or any(self._tile_id(tile) in self.visible_ids for tile in core_tiles(self.enemy_core))
        ):
            for tile in core_tiles(self.enemy_core):
                targets.append((1000, tile, EntityType.CORE))
        priority = {
            EntityType.SENTINEL: 260,
            EntityType.GUNNER: 230,
            EntityType.LAUNCHER: 210,
            EntityType.HARVESTER: 180,
            EntityType.CONVEYOR: 145,
            EntityType.SPLITTER: 140,
            EntityType.BARRIER: 90,
        }
        for tile_id, entity_type in self.enemy_buildings.items():
            if entity_type == EntityType.CORE:
                continue
            if self.last_scan_round - self.building_seen.get(tile_id, -10**9) > 64:
                continue
            if direct_only and tile_id not in self.visible_ids:
                continue
            targets.append((priority.get(entity_type, 1), self._position(tile_id), entity_type))
        targets.sort(
            key=lambda item: (-item[0], self._oriented_position_key(item[1]))
        )
        return targets[:12]

    def _try_offensive_platform(
        self, ct: Controller, pos: Position, direct_only: bool = False
    ) -> bool:
        """Build a validated contact Gunner or a range-only Sentinel fallback."""

        if ct.get_action_cooldown() != 0:
            return False
        round_number = ct.get_current_round()
        if ct.read_store(SLOT_SIEGE_LOCK) >= round_number:
            return False
        # One early platform is a useful probe.  Let its owner mine/scout for
        # the opening instead of turning each short map into a solo turret
        # factory before the income lanes are established.
        if not direct_only and self.siege_site >= 0 and round_number < 44:
            return False
        targets = self._offensive_targets(direct_only)
        if not targets:
            return False
        resources = ct.get_global_resources()
        combat_reserve = (
            self._opening_route_reserve(ct) if round_number < 84 else 12
        )
        for _, target, entity_type in targets:
            # A single early Gunner on a proven row/column Core corridor can
            # immediately contest a short lane.  It is an exception to the
            # opening income reserve, not permission for a generic rush: the
            # Builder records its site and all later platforms retain the
            # normal reserve.
            gunner_reserve = combat_reserve
            if (
                round_number < 84
                and entity_type == EntityType.CORE
                and self.siege_site < 0
                and self._cores_share_lane()
            ):
                gunner_reserve = 12
            for move_direction in CARDINALS:
                site = pos.add(move_direction)
                if not self._in_bounds(site):
                    continue
                # A target occupies one compass direction from a different
                # site.  Ask the exact ray predicate about that direction
                # directly instead of letting ALL_DIRECTIONS' enumeration
                # choose an otherwise equivalent construction.
                facing = site.direction_to(target)
                # Gunners are the default offensive weapon: fast, cheap, and
                # able to rotate from the first target to an exposed route.
                # The exact engine ray check makes this independent of map
                # dimensions, walls, and Core orientation.
                if (
                    resources >= ct.get_gunner_cost() + gunner_reserve
                    and ct.can_build_gunner(site, facing)
                    and ct.can_fire_from(site, facing, EntityType.GUNNER, target)
                ):
                    ct.build_gunner(site, facing)
                    self.siege_site = self._tile_id(site)
                    ct.write_store(
                        SLOT_SIEGE_LOCK,
                        round_number + (6 if direct_only else 4),
                    )
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True

                # Sentinels are worth their higher cost only where the
                # cheaper exact Gunner lane is unavailable and the target is
                # combat-critical.  They keep the intended wall-piercing
                # / long-lane role without replacing the normal pressure.
                if entity_type not in (
                    EntityType.CORE,
                    EntityType.SENTINEL,
                    EntityType.GUNNER,
                    EntityType.LAUNCHER,
                ):
                    continue
                if (
                    resources >= ct.get_sentinel_cost() + max(16, combat_reserve)
                    and ct.can_build_sentinel(site, facing)
                    and ct.can_fire_from(
                        site, facing, EntityType.SENTINEL, target
                    )
                ):
                    ct.build_sentinel(site, facing)
                    self.siege_site = self._tile_id(site)
                    ct.write_store(SLOT_SIEGE_LOCK, round_number + 7)
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True
        return False

    # ------------------------------------------------------------------
    # Harvesting and conveyor construction
    # ------------------------------------------------------------------

    def _claimed_by_other(self, ct: Controller, ore: Position) -> bool:
        """Check the small lease table; collisions merely reduce coverage."""

        round_number = ct.get_current_round()
        own_tile = self.claimed_ore
        if own_tile >= 0 and round_number - self.claim_round > 32:
            own_tile = -1
            self.claimed_ore = -1
        ore_id = self._tile_id(ore)
        for slot in range(SLOT_CLAIM_BASE, SLOT_CLAIM_BASE + CLAIM_SLOTS):
            claimed = unpack_live_claim(
                ct.read_store(slot), self.width, self.height, round_number
            )
            if claimed is None or self._tile_id(claimed) != ore_id:
                continue
            # Later Builders intentionally reuse the five compact claim
            # channels.  A channel is ours only if it still names this
            # Builder's own local lease; otherwise a same-persona teammate's
            # recent write must be respected just like any other claim.
            if slot == self.claim_slot and own_tile == ore_id:
                continue
            return True
        return own_tile >= 0 and own_tile != ore_id

    def _publish_claim(self, ct: Controller, ore: Position) -> None:
        if self.claim_slot < 0:
            return
        ore_id = self._tile_id(ore)
        round_number = ct.get_current_round()
        if ore_id != self.claimed_ore:
            self.claim_best_distance = 10**9
            self.claim_progress_round = round_number
        self.claimed_ore = ore_id
        self.claim_round = round_number
        ct.write_store(
            self.claim_slot,
            pack_claim(
                ore, round_number + CLAIM_LEASE_ROUNDS, self.width, self.height
            ),
        )

    def _clear_claim(self, ct: Controller) -> None:
        self.claimed_ore = -1
        self.claim_round = -1000
        self.claim_best_distance = 10**9
        self.claim_progress_round = -1000
        if self.claim_slot >= 0:
            ct.write_store(self.claim_slot, 0)

    def _try_build_adjacent_harvester(self, ct: Controller, pos: Position) -> bool:
        if self.core_pos is None:
            return False
        # Do not place an expensive source on credit.  The route is planned
        # before the Harvester is built and the team must be able to fund its
        # complete first leg; otherwise a distant ore becomes a stranded
        # building and consumes the worker that was meant to grow income.
        if ct.get_global_resources() < ct.get_harvester_cost() + ct.get_conveyor_cost():
            return False

        candidates: list[tuple[int, Position]] = []
        for direction in CARDINALS:
            ore = pos.add(direction)
            if not self._in_bounds(ore):
                continue
            if ct.get_tile_env(ore) != Environment.ORE_TITANIUM:
                continue
            if not self._ore_is_safe(ore):
                continue
            if self._claimed_by_other(ct, ore):
                continue
            candidates.append((manhattan(ore, self.core_pos), ore))
        candidates.sort(key=lambda item: (item[0], self._oriented_position_key(item[1])))

        for _, ore in candidates:
            if not ct.can_build_harvester(ore):
                continue
            route = self._make_return_route(ore, pos)
            if route is None:
                continue
            conveyor_count = len(route) - 1
            full_cost = (
                ct.get_harvester_cost()
                + conveyor_count * ct.get_conveyor_cost()
                # Costs scale as we construct; this small margin also leaves
                # one repair action available if a fresh tile is blocked.
                + max(8, 3 * ct.get_conveyor_cost())
            )
            if ct.get_global_resources() < full_cost:
                continue
            ct.build_harvester(ore)
            self._clear_claim(ct)
            self.route = route
            self.route_index = 1
            self.final_stand = -1
            self.path = []
            self.path_index = 0
            return True
        return False

    def _make_return_route(self, ore: Position, current: Position) -> list[int] | None:
        """Plan a source-to-Core lane, with the walked trail as safe fallback."""

        if self.core_pos is None:
            return None
        current_id = self._tile_id(current)
        planned = self._plan_route_to_core_ingress(self._tile_id(ore), current_id)
        if planned is not None:
            return planned

        # The known trail is a robust fallback if optimistic planning has no
        # path through a pocket that is currently hidden by dynamic traffic.
        if not self.history or self.history[-1] != current_id:
            self._record_history(current)

        ingress_index = -1
        for index, tile_id in enumerate(self.history):
            if self._ingress_direction(self._position(tile_id)) is not None:
                ingress_index = index
                break
        if ingress_index < 0:
            return None

        # history is Core -> current; a resource must move current -> Core.
        reverse_trail = list(reversed(self.history[ingress_index:]))
        route = [self._tile_id(ore), *reverse_trail]
        if len(route) < 2:
            return None
        return route

    def _plan_route_to_core_ingress(
        self, source_id: int, start_id: int
    ) -> list[int] | None:
        """Return a shortest known-safe route from an ore neighbour to Core.

        This bounded multi-goal BFS is deliberately used only at Harvester
        commitment time (never in the hot movement loop).  It can route around
        revealed walls and does not depend on a particular Builder having
        walked the exact return trail, which also makes later rescue work
        possible.  Unseen terrain remains optimistically passable, matching
        the navigation policy used by cached A*.
        """

        if self.core_pos is None or self.terrain is None or self.neighbors is None:
            return None
        goals: set[int] = set()
        for y in range(self.core_pos.y - 1, self.core_pos.y + 3):
            for x in range(self.core_pos.x - 1, self.core_pos.x + 3):
                candidate = Position(x, y)
                if not self._in_bounds(candidate):
                    continue
                candidate_id = self._tile_id(candidate)
                if (
                    self._ingress_direction(candidate) is not None
                    and candidate_id not in self.known_blocked
                ):
                    goals.add(candidate_id)
        if not goals:
            return None

        # A shortest lane is normally best, but repeatedly converging every
        # Harvester through one already-built Core ingress gives a single
        # nearby Gunner the whole economy.  The alternate pass avoids only
        # observed friendly conveyors in the final five tiles of the Core
        # approach.  It preserves shared long-haul roads and falls back to
        # the exact shortest path if a distinct entrance would be materially
        # longer or a narrow map has no second route.
        terminal_conveyors: set[int] = set()
        if self.friendly_conveyors:
            core_footprint = core_tiles(self.core_pos)
            for tile_id in self.friendly_conveyors:
                tile = self._position(tile_id)
                if min(manhattan(tile, core_tile) for core_tile in core_footprint) <= 5:
                    terminal_conveyors.add(tile_id)

        def find_route(avoid_terminal_conveyors: bool) -> list[int] | None:
            count = self.width * self.height
            parent = [-1] * count
            parent[start_id] = start_id
            queue = [start_id]
            head = 0
            found = -1
            while head < len(queue):
                node = queue[head]
                head += 1
                if node in goals:
                    found = node
                    break
                for neighbor in self._ordered_neighbors(node):
                    if (
                        parent[neighbor] >= 0
                        or neighbor == source_id
                        or self.terrain[neighbor] == 2
                        or neighbor in self.hard_blocks
                        or neighbor in self.known_blocked
                        or (
                            avoid_terminal_conveyors
                            and neighbor != start_id
                            and neighbor in terminal_conveyors
                        )
                    ):
                        continue
                    parent[neighbor] = node
                    queue.append(neighbor)
            if found < 0:
                return None

            tail: list[int] = []
            cursor = found
            while cursor != start_id:
                tail.append(cursor)
                cursor = parent[cursor]
            tail.reverse()
            return [source_id, start_id, *tail]

        standard = find_route(False)
        if standard is None or not terminal_conveyors:
            return standard
        independent = find_route(True)
        if independent is None:
            return standard
        detour_cap = max(2, min(4, (self.width + self.height) // 18))
        return independent if len(independent) <= len(standard) + detour_cap else standard

    def _run_connector(self, ct: Controller, pos: Position) -> bool:
        """Build one conveyor every second step while walking back to the Core."""

        route = self.route
        if route is None:
            return False
        last = len(route) - 1
        if last < 1:
            self.route = None
            return False

        current_id = self._tile_id(pos)

        # Build all conveyor tiles except the Core-adjacent final tile.  For
        # tile i, stand on i+1, build i facing i+1, then advance one tile.
        if self.route_index < last:
            build_id = route[self.route_index]
            stand_id = route[self.route_index + 1]
            if current_id != stand_id:
                return self._move_toward(ct, pos, self._position(stand_id))

            direction = self._direction_between(build_id, stand_id)
            if direction is None:
                self._abandon_route(pos)
                return False
            result = self._build_or_verify_conveyor(ct, build_id, direction)
            if result == 0:
                self._abandon_route(pos)
                return False
            if result == 3:
                # Resource starvation or a temporary Builder collision is not
                # a broken route.  Keep the task alive until passive income or
                # traffic clears, otherwise its Harvester would stall forever.
                return True
            self.route_index += 1
            return True

        # The final conveyor must point into a verified Core footprint tile,
        # not merely toward the Core's top-left coordinate.
        final_id = route[last]
        final_pos = self._position(final_id)
        final_direction = self._ingress_direction(final_pos)
        if final_direction is None:
            self._abandon_route(pos)
            return False

        if last > 1:
            stand_id = route[last - 1]  # already a passable conveyor
        else:
            # If ore was adjacent to a Core ingress, the source itself became
            # impassable.  Step sideways before building the sole conveyor.
            stand_id = self.final_stand
            if stand_id < 0:
                for direction in CARDINALS:
                    candidate = pos.add(direction)
                    if (
                        self._in_bounds(candidate)
                        and self._tile_id(candidate) != route[0]
                        and self._ingress_direction(candidate) is None
                        and ct.can_move(direction)
                    ):
                        ct.move(direction)
                        self._record_history(candidate)
                        self.final_stand = self._tile_id(candidate)
                        return True
                return False

        if current_id != stand_id:
            return self._move_toward(ct, pos, self._position(stand_id))

        result = self._build_or_verify_conveyor(ct, final_id, final_direction)
        if result == 0:
            self._abandon_route(pos)
            return False
        if result == 3:
            return True
        self.route = None
        self.route_index = 0
        self.final_stand = -1
        self.path = []
        self.path_index = 0
        # The Builder finishes one tile behind the final Core-adjacent
        # conveyor.  Seed its next outbound trail with that ingress tile as
        # well, otherwise its second Harvester could no longer reconstruct a
        # valid Core-return route.
        self.history = [final_id]
        if current_id != final_id:
            self.history.append(current_id)
        self.recent = list(self.history)
        # Retain the whole lane (including its Harvester source) for the
        # Courier's low-frequency integrity pass.  Independent direct lanes
        # are intentionally preferred over a fragile inferred trunk graph.
        self.completed_routes.append(list(route))
        if len(self.completed_routes) > 3:
            del self.completed_routes[0]
        return True

    def _build_or_verify_conveyor(
        self, ct: Controller, tile_id: int, direction: Direction
    ) -> int:
        target = self._position(tile_id)
        if ct.can_build_conveyor(target, direction):
            ct.build_conveyor(target, direction)
            return 1

        # Independent workers can converge on a trunk.  Reuse a compatible
        # conveyor rather than destroying working logistics.
        existing = ct.get_tile_building_id(target)
        if (
            existing is not None
            and ct.get_team(existing) == ct.get_team()
            and ct.get_entity_type(existing) == EntityType.CONVEYOR
            and ct.get_direction(existing) == direction
        ):
            return 2
        if existing is not None:
            return 0
        if (
            self.terrain is not None
            and self.terrain[tile_id] == 2
        ):
            return 0
        # The target is empty terrain.  can_build may still be false because
        # titanium is temporarily unavailable, the Builder's action is on
        # cooldown, or another Builder occupies this passable tile.
        return 3

    def _abandon_route(self, pos: Position) -> None:
        # Preserve a partial lane as a repair target.  The Harvester may have
        # emitted already; abandoning its task forever is worse than a later
        # targeted reconnect once traffic or titanium clears.
        if self.route is not None and len(self.route) >= 2:
            self.completed_routes.append(list(self.route))
            if len(self.completed_routes) > 3:
                del self.completed_routes[0]
        self.route = None
        self.route_index = 0
        self.final_stand = -1
        self.path = []
        self.path_index = 0
        # Keep an already discovered Core ingress in the historical trail.
        # Resetting blindly here turns one blocked conveyor into a permanent
        # inability to connect this worker's later harvesters.
        current_id = self._tile_id(pos)
        if not any(
            self._ingress_direction(self._position(tile_id)) is not None
            for tile_id in self.history
        ):
            self.history = [current_id]

    def _watch_stand_goal(self, tile_id: int) -> Position | None:
        """Return a passable adjacent working tile from which to repair tile."""

        target = self._position(tile_id)
        options: list[Position] = []
        for direction in CARDINALS:
            stand = target.add(direction)
            if not self._in_bounds(stand):
                continue
            stand_id = self._tile_id(stand)
            if (
                self.terrain is not None
                and self.terrain[stand_id] != 2
                and stand_id not in self.hard_blocks
                and stand_id not in self.known_blocked
            ):
                options.append(stand)
        if not options:
            return None
        return min(options, key=self._oriented_position_key)

    def _try_watch_route(self, ct: Controller, pos: Position) -> bool:
        """Repair a visible break; Couriers also make a sparse patrol pass."""

        if not self.completed_routes:
            return False
        if self.visible_round != ct.get_current_round():
            self._observe(ct, pos, force=True)
        own_team = ct.get_team()
        route_count = len(self.completed_routes)
        # Inspect all locally visible tiles first.  This is cheap (at most
        # three short routes) and reacts immediately to a freshly shot link.
        for route_offset in range(route_count):
            route = self.completed_routes[(self.patrol_route + route_offset) % route_count]
            for index, tile_id in enumerate(route):
                if tile_id not in self.visible_ids:
                    continue
                target = self._position(tile_id)
                building_id = ct.get_tile_building_id(target)
                if index == 0:
                    valid = (
                        building_id is not None
                        and ct.get_team(building_id) == own_team
                        and ct.get_entity_type(building_id) == EntityType.HARVESTER
                    )
                    expected_direction = None
                else:
                    expected_direction = (
                        self._ingress_direction(target)
                        if index == len(route) - 1
                        else self._direction_between(tile_id, route[index + 1])
                    )
                    valid = (
                        building_id is not None
                        and ct.get_team(building_id) == own_team
                        and ct.get_entity_type(building_id) == EntityType.CONVEYOR
                        and expected_direction is not None
                        and ct.get_direction(building_id) == expected_direction
                    )
                if valid:
                    continue

                # A Builder can repair only from a cardinal neighbour.  A
                # mismatching friendly conveyor may belong to a valid shared
                # lane, so only fill an empty break; route ownership is not
                # globally recorded and must not be inferred destructively.
                if manhattan(pos, target) == 1:
                    if index == 0:
                        if building_id is None and ct.can_build_harvester(target):
                            ct.build_harvester(target)
                            return True
                    else:
                        if (
                            building_id is None
                            and expected_direction is not None
                            and ct.can_build_conveyor(target, expected_direction)
                        ):
                            ct.build_conveyor(target, expected_direction)
                            return True
                    # Enemy occupation is handled by the earlier adjacent
                    # raid priority; do not erase a route record here.
                else:
                    stand = self._watch_stand_goal(tile_id)
                    if stand is not None:
                        return self._move_toward(ct, pos, stand)

        # Only the Courier walks a healthy route proactively; other personas
        # repair opportunistically and continue their economic/offensive job.
        if (
            self.role == PERSONA_COURIER
            and ct.get_current_round() - self.last_patrol_round >= 17
        ):
            route = self.completed_routes[self.patrol_route % route_count]
            self.patrol_route = (self.patrol_route + 1) % route_count
            self.patrol_cursor = (self.patrol_cursor + 3) % len(route)
            self.last_patrol_round = ct.get_current_round()
            stand = self._watch_stand_goal(route[self.patrol_cursor])
            if stand is not None:
                return self._move_toward(ct, pos, stand)
        return False

    # ------------------------------------------------------------------
    # Goal selection
    # ------------------------------------------------------------------

    def _choose_builder_goal(
        self, ct: Controller, pos: Position, phase: int, threatened: bool
    ) -> Position | None:
        # The Warden keeps a short opening watch, then joins the income race.
        # A threat preempts this immediately in the main loop, so it need not
        # be permanently tethered to a quiet Core.
        if self.role == PERSONA_WARDEN and self.core_pos is not None:
            if threatened:
                return self._warden_goal(pos)
            if (
                ct.get_current_round() < self._home_watch_until()
                and self._near_our_core(pos, 7)
            ):
                # A Warden may fund itself with a nearby, easily repaired
                # deposit while remaining in intercept range of the Core.
                local_ore = self._best_visible_ore(ct, pos, max_core_distance=6)
                if local_ore is not None:
                    return self._ore_approach_goal(pos, local_ore)
                return self._warden_goal(pos)

        # Vanguard pressure is goal-set based: every candidate is a standing
        # tile adjacent to a possible 3--5 range Sentinel site, not a single
        # fixed diagonal coordinate that fails on one wall layout.
        warden_can_press = (
            self.role == PERSONA_WARDEN
            and not threatened
            and self.enemy_core is not None
            and phase in (PHASE_PRESSURE, PHASE_ENDGAME)
            and ct.get_current_round() >= self._home_watch_until()
        )
        if (
            (self.role == PERSONA_VANGUARD or warden_can_press)
            and self.enemy_core is not None
            and phase in (PHASE_PRESSURE, PHASE_ENDGAME)
        ):
            staging = self._siege_staging_goal(pos)
            if staging is not None:
                return staging

        # Cartographers keep testing symmetry until a Core is confirmed; a
        # visible nearby ore is still worth taking on the way.
        ore = self._best_visible_ore(ct, pos)
        if ore is not None and (
            self.role != PERSONA_VANGUARD
            or self.enemy_core is None
            or phase in (PHASE_ECON, PHASE_ENDGAME)
        ):
            return self._ore_approach_goal(pos, ore)

        if self.enemy_core is not None and phase == PHASE_PRESSURE:
            staging = self._siege_staging_goal(pos)
            if staging is not None and self.role in (
                PERSONA_CARTOGRAPHER,
                PERSONA_COURIER,
            ):
                return staging

        return self._next_scout_goal(ct, pos)

    def _best_visible_ore(
        self, ct: Controller, pos: Position, max_core_distance: int | None = None
    ) -> Position | None:
        round_number = ct.get_current_round()
        if (
            self.claimed_ore >= 0
            and round_number - self.claim_round <= 30
        ):
            claimed = self._position(self.claimed_ore)
            if not self._ore_is_safe(claimed):
                self._clear_claim(ct)
            # If the tile is in fresh vision and is no longer an ore, another
            # Builder claimed/built on it or it became unsafe; release it.
            elif (
                self.visible_round == round_number
                and self.claimed_ore in self.visible_ids
                and self.claimed_ore not in self.visible_ores
            ):
                self._clear_claim(ct)
            else:
                distance = manhattan(pos, claimed)
                if distance < self.claim_best_distance:
                    self.claim_best_distance = distance
                    self.claim_progress_round = round_number
                elif round_number - self.claim_progress_round > 24:
                    # A wall, traffic pocket, or Launcher shove should not
                    # reserve an unreachable deposit for an entire opening.
                    self._clear_claim(ct)
                else:
                    # Store leases are short because dead workers must release
                    # them.  Refresh while an alive worker is demonstrably
                    # advancing, even when the ore has left its current view.
                    if round_number - self.claim_round >= 9:
                        self._publish_claim(ct, claimed)
                    return claimed

        if not self.visible_ores:
            return None
        desired = self._preferred_scout_candidate(ct, pos)
        best_id = -1
        best_score = 10**9
        for tile_id in self.visible_ores:
            ore = self._position(tile_id)
            if (
                max_core_distance is not None
                and self.core_pos is not None
                and manhattan(ore, self.core_pos) > max_core_distance
            ):
                continue
            if not self._ore_is_safe(ore):
                continue
            if self._claimed_by_other(ct, ore):
                continue
            # Local distance dominates.  The small sector term spreads the
            # initial workers instead of sending all of them to one boundary.
            score = 10 * manhattan(pos, ore)
            if desired is not None:
                score += manhattan(ore, desired)
            if (
                score < best_score
                or (
                    score == best_score
                    and (
                        best_id < 0
                        or self._oriented_tile_key(tile_id)
                        < self._oriented_tile_key(best_id)
                    )
                )
            ):
                best_score = score
                best_id = tile_id
        if best_id < 0:
            return None
        ore = self._position(best_id)
        self._publish_claim(ct, ore)
        return ore

    def _ore_is_safe(self, ore: Position) -> bool:
        """Reject deposits decisively inside the known enemy Core zone.

        The comparison uses Core-footprint walking distance, not a fixed map
        half or coordinates, so it remains correct on rectangular and novel
        layouts.  Neutral deposits stay eligible; only ore at least four steps
        closer to the enemy Core is treated as a raid target rather than an
        income investment.
        """

        if self.core_pos is None or self.enemy_core is None:
            return True
        own_distance = min(manhattan(ore, tile) for tile in core_tiles(self.core_pos))
        enemy_distance = min(
            manhattan(ore, tile) for tile in core_tiles(self.enemy_core)
        )
        return own_distance <= enemy_distance + 4

    def _cores_share_lane(self) -> bool:
        """Whether the known Core footprints share a row or column corridor."""

        if self.core_pos is None or self.enemy_core is None:
            return False
        return (
            self.core_pos.x <= self.enemy_core.x + 1
            and self.enemy_core.x <= self.core_pos.x + 1
        ) or (
            self.core_pos.y <= self.enemy_core.y + 1
            and self.enemy_core.y <= self.core_pos.y + 1
        )

    def _ore_approach_goal(self, pos: Position, ore: Position) -> Position:
        if manhattan(pos, ore) == 1:
            return pos
        candidates: list[Position] = []
        for direction in CARDINALS:
            candidate = ore.add(direction)
            if not self._in_bounds(candidate):
                continue
            tile_id = self._tile_id(candidate)
            if self.terrain is not None and self.terrain[tile_id] == 2:
                continue
            if tile_id in self.hard_blocks or tile_id in self.known_blocked:
                continue
            candidates.append(candidate)
        if not candidates:
            return ore
        return min(
            candidates,
            key=lambda candidate: (
                manhattan(pos, candidate),
                manhattan(candidate, self.core_pos) if self.core_pos else 0,
                self._oriented_position_key(candidate),
            ),
        )

    def _scout_candidates(self) -> tuple[Position, Position, Position] | None:
        if self.core_pos is None:
            return None
        # Cores are 2x2, so their symmetric top-left anchor is w-2-x rather
        # than w-1-x.  Try all symmetry classes allowed by the map rules.
        return (
            Position(self.width - 2 - self.core_pos.x, self.height - 2 - self.core_pos.y),
            Position(self.width - 2 - self.core_pos.x, self.core_pos.y),
            Position(self.core_pos.x, self.height - 2 - self.core_pos.y),
        )

    def _preferred_scout_candidate(
        self, ct: Controller, pos: Position
    ) -> Position | None:
        candidates = self._scout_candidates()
        if candidates is None:
            return None
        live = {
            index
            for index in range(len(candidates))
            if not self._candidate_refuted(ct, index)
        }
        if not live:
            return None
        # The candidates are rotational, horizontal, then vertical.  Assign
        # those hypotheses deliberately rather than picking the nearest one:
        # a diagonal map often has a much nearer *false* axial reflection.
        # If one hypothesis has been refuted, each persona deterministically
        # falls through to another, preserving coverage on rectangles too.
        preference = {
            PERSONA_CARTOGRAPHER: (0, 1, 2),
            PERSONA_VANGUARD: (1, 0, 2),
            PERSONA_WARDEN: (2, 0, 1),
            PERSONA_COURIER: (0, 2, 1),
            PERSONA_MINER: (1, 2, 0),
        }.get(self.role, (0, 1, 2))
        for index in preference:
            if index in live:
                return candidates[index]
        return None

    def _next_scout_goal(self, ct: Controller, pos: Position) -> Position | None:
        candidate = self._preferred_scout_candidate(ct, pos)
        if candidate is None:
            # Once all hypotheses have been disproved locally, sweep staggered
            # centreline sectors rather than camping at a boundary wall.  The
            # long axis is divided into five equal sectors, so this remains a
            # real coverage pattern on both wide and tall rectangles instead
            # of relying on a fixed modulo sequence.
            centre = Position(self.width // 2, self.height // 2)
            if self.scout_target is not None:
                previous_id = self._tile_id(self.scout_target)
                previous_blocked = (
                    self.terrain is not None
                    and (
                        self.terrain[previous_id] == 2
                        or previous_id in self.known_blocked
                    )
                )
                # A fallback waypoint has no symmetry fact to refute.  Skip
                # it instead of repeatedly pathing into a newly discovered
                # wall or occupied pocket on an irregular map.
                if pos == self.scout_target or previous_blocked:
                    self.fallback_stage += 1
            role_count = 5
            sector = (self.role + self.fallback_stage) % role_count
            if self.width == self.height:
                sweep_horizontal = bool((self.role + self.fallback_stage) % 2)
            else:
                sweep_horizontal = self.width > self.height
            axis_length = self.width if sweep_horizontal else self.height
            coordinate = (2 * sector + 1) * axis_length // (2 * role_count)
            # Legal maps are at least 8x8, but retaining an interior target
            # also makes this safe for smaller local harnesses.
            coordinate = min(axis_length - 2, max(1, coordinate))
            cross_length = self.height if sweep_horizontal else self.width
            # Rotate through centre, upper/left, and lower/right bands after
            # each reached sector.  Normally a legal symmetric map reveals a
            # Core before this fallback is needed; on a novel layout it is a
            # real coverage sweep rather than an idle fixed waypoint.
            band = (self.fallback_stage // role_count) % 3
            cross_coordinate = (2 * band + 1) * cross_length // 6
            cross_coordinate = min(cross_length - 2, max(1, cross_coordinate))
            if sweep_horizontal:
                target = Position(coordinate, cross_coordinate)
            else:
                target = Position(cross_coordinate, coordinate)
            self.scout_target = target
            return target
        candidate_id = self._tile_id(candidate)
        if (
            self.terrain is not None
            and (self.terrain[candidate_id] == 2 or candidate_id in self.known_blocked)
        ):
            self.scout_stage += 1
            candidates = self._scout_candidates()
            if candidates is not None:
                # Refute the hypothesis we actually reached, not the
                # Builder's persona.  Otherwise a Cartographer finding a
                # boundary wall can erase a different live symmetry target.
                for index, possible in enumerate(candidates):
                    if possible == candidate:
                        ct.write_store(SLOT_REFUTE_BASE + index, 1)
                        break
        if self.scout_target is None or self.scout_target != candidate:
            self.scout_target = candidate
        if pos != self.scout_target:
            return self.scout_target

        # If a symmetry hypothesis was empty, sweep the other hypotheses and
        # then cross the centreline.  This prevents an idle worker from
        # camping forever on a map boundary after a failed scout.
        self.scout_stage += 1
        centre = Position(self.width // 2, self.height // 2)
        if self.scout_stage % 2:
            self.scout_target = Position(self.scout_target.x, centre.y)
        else:
            self.scout_target = Position(centre.x, self.scout_target.y)
        return self.scout_target

    def _warden_goal(self, pos: Position) -> Position | None:
        if self.core_pos is None:
            return None
        candidates: list[Position] = []
        for dy in range(-1, 3):
            for dx in range(-1, 3):
                if 0 <= dx <= 1 and 0 <= dy <= 1:
                    continue
                tile = Position(self.core_pos.x + dx, self.core_pos.y + dy)
                if not self._in_bounds(tile):
                    continue
                tile_id = self._tile_id(tile)
                if (
                    self.terrain is None
                    or (
                        self.terrain[tile_id] != 2
                        and tile_id not in self.known_blocked
                    )
                ):
                    candidates.append(tile)
        return (
            min(
                candidates,
                key=lambda tile: (
                    manhattan(pos, tile), self._oriented_position_key(tile)
                ),
            )
            if candidates
            else None
        )

    def _siege_staging_goal(self, pos: Position) -> Position | None:
        if self.enemy_core is None:
            return None
        choices: list[tuple[int, Position]] = []
        for target in core_tiles(self.enemy_core):
            for facing in ALL_DIRECTIONS:
                dx, dy = facing.delta()
                for distance in (5, 4, 3):
                    site = Position(target.x - dx * distance, target.y - dy * distance)
                    if not self._in_bounds(site):
                        continue
                    site_id = self._tile_id(site)
                    if (
                        (self.terrain is not None and self.terrain[site_id] == 2)
                        or site_id in self.hard_blocks
                        or site_id in self.known_blocked
                    ):
                        continue
                    for step in CARDINALS:
                        stand = site.add(step)
                        if not self._in_bounds(stand):
                            continue
                        stand_id = self._tile_id(stand)
                        if (
                            (self.terrain is not None and self.terrain[stand_id] == 2)
                            or stand_id in self.hard_blocks
                            or stand_id in self.known_blocked
                        ):
                            continue
                        score = 8 * manhattan(pos, stand) + abs(4 - distance)
                        if site_id not in self.visible_ids:
                            score += 5
                        if site_id == self.siege_site:
                            score += 12
                        choices.append((score, stand))
        return min(
            choices,
            default=(0, None),
            key=lambda item: (
                item[0], self._oriented_position_key(item[1]) if item[1] else -1
            ),
        )[1]

    def _fallback_goal(self, pos: Position) -> Position | None:
        if self.enemy_core is not None:
            return self._siege_staging_goal(pos)
        if self.visible_ores:
            ore_id = min(
                self.visible_ores,
                key=lambda tile_id: (
                    manhattan(pos, self._position(tile_id)),
                    self._oriented_tile_key(tile_id),
                ),
            )
            return self._ore_approach_goal(pos, self._position(ore_id))
        return self.scout_target

    # ------------------------------------------------------------------
    # Cached optimistic A* with deterministic local recovery
    # ------------------------------------------------------------------

    def _move_toward(self, ct: Controller, pos: Position, goal: Position) -> bool:
        if not self._in_bounds(goal) or pos == goal:
            return False
        start_id = self._tile_id(pos)
        goal_id = self._tile_id(goal)

        # Two failed edges normally mean a dynamic traffic pocket rather than
        # an unknown static wall.  Use the bounded visible recovery before
        # discarding the failure history and re-running optimistic A*.
        if self.blocked_steps >= 2:
            if self._visible_bfs_move(ct, pos, goal):
                return True
            self.path = []
            self.path_index = 0
            self.blocked_steps = 0

        path_invalid = (
            self.path_goal != goal_id
            or self.path_index >= len(self.path)
        )
        if not path_invalid:
            next_id = self.path[self.path_index]
            next_pos = self._position(next_id)
            if (
                abs(next_pos.x - pos.x) + abs(next_pos.y - pos.y) != 1
                or (self.terrain is not None and self.terrain[next_id] == 2)
                or next_id in self.hard_blocks
                or next_id in self.known_blocked
            ):
                path_invalid = True

        if path_invalid:
            self.path = self._astar(start_id, goal_id)
            self.path_index = 0
            self.path_goal = goal_id
            # Do not reset blocked_steps here: a failed optimistic edge clears
            # the path, and the next retry must be able to trigger the bounded
            # visible-BFS escape route above.  A successful move resets it.

        if self.path_index < len(self.path):
            next_id = self.path[self.path_index]
            next_pos = self._position(next_id)
            direction = DIR_FROM_DELTA.get((next_pos.x - pos.x, next_pos.y - pos.y))
            if direction is not None and ct.can_move(direction):
                ct.move(direction)
                self.path_index += 1
                self.blocked_steps = 0
                self._record_history(next_pos)
                return True

            # The blocked tile is adjacent and therefore observable.  Learn a
            # new wall immediately, then replan next turn instead of repeatedly
            # retrying an optimistic edge.
            if (
                self.terrain is not None
                and self._in_bounds(next_pos)
                and ct.get_tile_env(next_pos) == Environment.WALL
            ):
                self.terrain[next_id] = 2
            # A blocked edge is also the moment at which a newly sighted
            # structure matters most to route choice.  Refresh rather than
            # retaining a seven-turn-old local obstacle view.
            self._observe(ct, pos, force=True)
            self.blocked_steps += 1
            self.path = []
            self.path_index = 0
        else:
            # An unreachable optimistic goal (for example, a known boundary
            # wall) deserves the same congestion recovery rather than a
            # permanent idle loop.
            self.blocked_steps += 1

        # Dynamic units are not permanent A* obstacles.  A cheap deterministic
        # sidestep breaks most traffic jams without corrupting the route model.
        if self._try_alternate_move(ct, pos, goal):
            return True
        if self.blocked_steps >= 2:
            return self._visible_bfs_move(ct, pos, goal)
        return False

    def _astar(self, start_id: int, goal_id: int) -> list[int]:
        """Optimistic cardinal A* over <=900 cells, with no Position churn."""

        if start_id == goal_id or self.terrain is None or self.neighbors is None:
            return []
        count = self.width * self.height
        cost = [-1] * count
        parent = [-1] * count
        cost[start_id] = 0
        gx = goal_id % self.width
        gy = goal_id // self.width
        start_h = abs(start_id % self.width - gx) + abs(start_id // self.width - gy)
        heap: list[tuple[int, int, int, int]] = [
            (start_h, 0, self._oriented_tile_key(start_id), start_id)
        ]

        while heap:
            _, distance, _, node = heapq.heappop(heap)
            if distance != cost[node]:
                continue
            if node == goal_id:
                path: list[int] = []
                cursor = node
                while cursor != start_id:
                    path.append(cursor)
                    cursor = parent[cursor]
                path.reverse()
                return path

            next_distance = distance + 1
            for neighbor in self.neighbors[node]:
                if (
                    self.terrain[neighbor] == 2
                    or neighbor in self.hard_blocks
                    or neighbor in self.known_blocked
                    or (cost[neighbor] >= 0 and cost[neighbor] <= next_distance)
                ):
                    continue
                cost[neighbor] = next_distance
                parent[neighbor] = node
                nx = neighbor % self.width
                ny = neighbor // self.width
                heuristic = abs(nx - gx) + abs(ny - gy)
                heapq.heappush(
                    heap,
                    (
                        next_distance + heuristic,
                        next_distance,
                        self._oriented_tile_key(neighbor),
                        neighbor,
                    ),
                )
        return []

    def _try_alternate_move(
        self, ct: Controller, pos: Position, goal: Position
    ) -> bool:
        options: list[tuple[int, int, Direction, Position]] = []
        for direction in CARDINALS:
            target = pos.add(direction)
            if not self._in_bounds(target) or not ct.can_move(direction):
                continue
            tile_id = self._tile_id(target)
            congestion = self.recent.count(tile_id) * 5
            score = manhattan(target, goal) + congestion
            # Use Store-assigned personas rather than globally shared entity
            # IDs to spread equal sidesteps.  This preserves congestion relief
            # without making a team's response depend on creation order.
            tie = self._oriented_position_key(target)
            if self.role % 2:
                tie = -tie
            options.append((score, tie, direction, target))
        if not options:
            return False
        _, _, direction, target = min(options)
        ct.move(direction)
        self._record_history(target)
        self.path = []
        self.path_index = 0
        self.blocked_steps = 0
        return True

    def _visible_bfs_move(self, ct: Controller, pos: Position, goal: Position) -> bool:
        """Bounded local BFS for a pocket where optimistic A* keeps colliding."""

        if not self.visible_ids or self.terrain is None or self.neighbors is None:
            return False
        start_id = self._tile_id(pos)
        # The search deliberately visits at most 64 visible tiles.  A sparse
        # first-step map keeps this recovery local even if a harness supplies
        # a board bigger than the competition maximum.
        first: dict[int, int] = {start_id: start_id}
        queue = [start_id]
        head = 0
        best = start_id
        best_score = manhattan(pos, goal)

        while head < len(queue) and len(queue) < 64:
            node = queue[head]
            head += 1
            for neighbor in self._ordered_neighbors(node):
                if (
                    neighbor not in self.visible_ids
                    or neighbor in first
                    or self.terrain[neighbor] == 2
                    or neighbor in self.hard_blocks
                    or neighbor in self.known_blocked
                ):
                    continue
                if len(queue) >= 64:
                    break
                first[neighbor] = neighbor if node == start_id else first[node]
                queue.append(neighbor)
                candidate = self._position(neighbor)
                score = manhattan(candidate, goal) + self.recent.count(neighbor) * 4
                if score < best_score or (
                    score == best_score
                    and self._oriented_tile_key(neighbor)
                    < self._oriented_tile_key(best)
                ):
                    best = neighbor
                    best_score = score

        if best == start_id:
            return False
        next_id = first[best]
        next_pos = self._position(next_id)
        direction = DIR_FROM_DELTA.get((next_pos.x - pos.x, next_pos.y - pos.y))
        if direction is None or not ct.can_move(direction):
            return False
        ct.move(direction)
        self._record_history(next_pos)
        self.path = []
        self.path_index = 0
        self.blocked_steps = 0
        return True

    def _record_history(self, pos: Position) -> None:
        tile_id = self._tile_id(pos)
        if self.history and self.history[-1] == tile_id:
            return
        if self.history:
            previous_pos = self._position(self.history[-1])
            if manhattan(previous_pos, pos) != 1:
                # A Launcher can move a Builder without it taking a cardinal
                # step.  Its old trail is no longer a valid conveyor route.
                self.history = []
        try:
            previous = self.history.index(tile_id)
        except ValueError:
            self.history.append(tile_id)
        else:
            # Erasing loops keeps a simple outbound path for later conveyor
            # construction without storing an expensive explored-map graph.
            del self.history[previous + 1 :]
        self.recent.append(tile_id)
        if len(self.recent) > 12:
            del self.recent[0]

    # ------------------------------------------------------------------
    # Turrets
    # ------------------------------------------------------------------

    def _load_turret_context(self, ct: Controller) -> None:
        self._ensure_world(ct)
        if self.core_pos is None:
            self._set_core(self._read_store_position(ct, SLOT_CORE))
        if self.enemy_core is None:
            self._set_enemy_core(self._read_store_position(ct, SLOT_ENEMY_CORE))

    def _turret_target_score(
        self, ct: Controller, target: Position, own_team: int
    ) -> int:
        building_id = ct.get_tile_building_id(target)
        if building_id is not None:
            if ct.get_team(building_id) == own_team:
                return -1
            entity_type = ct.get_entity_type(building_id)
            score = {
                EntityType.CORE: 1000,
                EntityType.SENTINEL: 280,
                EntityType.GUNNER: 245,
                EntityType.LAUNCHER: 220,
                EntityType.HARVESTER: 185,
                EntityType.CONVEYOR: 145,
                EntityType.SPLITTER: 140,
                # Barriers are not harmless scenery.  A Gunner must be
                # willing to clear the screen that blocks a core or lane.
                EntityType.BARRIER: 65,
            }.get(entity_type, 1)
            if entity_type in (EntityType.CONVEYOR, EntityType.SPLITTER):
                try:
                    if ct.get_stored_resource(building_id) is not None:
                        score += 55
                except Exception:
                    pass
            return score
        bot_id = ct.get_tile_builder_bot_id(target)
        if bot_id is not None and ct.get_team(bot_id) != own_team:
            return 205
        return -1

    def _report_fire_demand(self, ct: Controller, score: int) -> None:
        if score >= 0:
            ct.write_store(SLOT_AMMO_REQUEST, ct.get_current_round() + 10)

    def _run_gunner(self, ct: Controller) -> None:
        self._load_turret_context(ct)
        own_team = ct.get_team()
        target = ct.get_gunner_target()
        if target is not None:
            target_score = self._turret_target_score(ct, target, own_team)
            if target_score >= 0:
                # Request before checking ammunition.  A fresh Gunner starts
                # empty; waiting for a successful shot caused a permanent
                # zero-ammo deadlock in pressure phase.
                self._report_fire_demand(ct, target_score)
                if ct.can_fire(target):
                    ct.fire(target)
                # Keep a valid aim while ammunition converts instead of
                # paying rotation cost to wander away from the real target.
                return

        # Rotate only toward a visible high-value target.  ``can_rotate``
        # performs the authoritative affordability/action check; refusing at
        # 10--21 titanium previously left affordable defenders inert.
        gun_pos = ct.get_position()
        # Store the target tie-break too, rather than reconstructing one from
        # its facing direction (which is ambiguous at different ranges).
        best: tuple[int, int, Direction] | None = None
        for entity_id in ct.get_nearby_entities():
            if ct.get_team(entity_id) == own_team:
                continue
            entity_type = ct.get_entity_type(entity_id)
            if entity_type not in (
                EntityType.BUILDER_BOT,
                EntityType.GUNNER,
                EntityType.SENTINEL,
                EntityType.LAUNCHER,
                EntityType.CORE,
                EntityType.HARVESTER,
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.BARRIER,
            ):
                continue
            target_pos = ct.get_position(entity_id)
            direction = gun_pos.direction_to(target_pos)
            if not ct.can_fire_from(
                gun_pos, direction, EntityType.GUNNER, target_pos
            ):
                continue
            score = self._turret_target_score(ct, target_pos, own_team)
            if score < 0:
                continue
            candidate = (score, -self._oriented_position_key(target_pos), direction)
            if best is None or candidate[:2] > best[:2]:
                best = candidate
        if best is not None and ct.can_rotate(best[2]):
            ct.rotate(best[2])

    def _run_sentinel(self, ct: Controller) -> None:
        self._load_turret_context(ct)
        own_team = ct.get_team()
        best_target: Position | None = None
        best_score = -1
        for target in ct.get_attackable_tiles():
            if not ct.is_in_vision(target):
                continue
            score = self._turret_target_score(ct, target, own_team)
            if score > best_score:
                best_score = score
                best_target = target
        if best_target is not None:
            self._report_fire_demand(ct, best_score)
            if ct.can_fire(best_target):
                ct.fire(best_target)
