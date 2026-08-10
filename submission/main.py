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

from fcode import (
    Controller,
    Direction,
    EntityType,
    Environment,
    GameConstants,
    Position,
)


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
# Writes are delayed by one turn: immutable facts carry shared discovery,
# while short leases only suppress a following turn.  Current-turn combat
# ownership is always elected locally instead of trusting a contested write.
SLOT_CORE = 0
SLOT_ENEMY_CORE = 1
SLOT_SCREEN_COOLDOWN = 2
SLOT_PHASE = 3
SLOT_THREAT = 4
SLOT_SIEGE_LOCK = 5
SLOT_AMMO_REQUEST = 6
SLOT_DEFENCE_LOCK = 7
SLOT_CLAIM_BASE = 8
CLAIM_SLOTS = 5
SLOT_REFUTE_BASE = 13

COUNTER_SITE_BACKOFF = 18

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
RAID_GUARD_CORE_RADIUS_RATIO = 0.30

# Offence constants.  Ranked telemetry against the top five (25 games) showed
# our income per turn running 4.3 -> 4.7 -> 2.3 -> 1.8 -> 0.0 across the game
# while theirs ran 5.1 -> 9.8 -> 11.0 -> 12.1 -> 14.9, and their conveyor count
# growing 11 -> 48 against our flat 15.  We do not lose those games in the
# opening; we lose them by stopping.  These constants drive the three answers:
# raid their lanes, wall the cut so it cannot be relaid, and keep expanding.
RAID_ROUND = 70
# A cut tile stays wall-eligible for this long after we destroy the transport
# on it.  Long enough to walk one tile and place the barrier, short enough that
# a stale memory never spends titanium on an irrelevant square.
SUPPLY_WALL_MEMORY = 60
# Barriers are buildings, so they are exempt from the 20%-per-unit cost scaling
# law.  Walling is the only form of aggression that never taxes our own future
# construction, which is why it leads the offence package.
# Walling headroom, counted in conveyors rather than titanium.  A flat "+10"
# is added to a price that *is* cost-scaled, so it was half a Harvester of
# protection in the opening and a fifth of one by the midgame -- the guard
# eroded exactly as the game got tighter.  What the reserve is really for is
# the next lane repair, so express it as that.
SUPPLY_WALL_RESERVE_CONVEYORS = 3
# A Gunner is a unit and therefore does raise every later build cost.  One
# escort per raider, and only once the raid has actually cut something, so the
# tax is paid against a demonstrated target rather than a speculative push.
# Ranked games are played broke -- our median held titanium is about 30 -- so
# a reserve of 70 on top of a cost-scaled Gunner meant the escort never became
# affordable and our turrets stayed a median 17 tiles from the enemy Core while
# theirs sat 8 tiles from ours.
ATTACK_GUNNER_RESERVE = 20
# A completed route unseen for this many rounds is presumed severed and gets a
# walk-over inspection.
#
# This was 45 and that number was the single most expensive constant in the
# bot.  Ranked replays measure our median rebuild delay on a destroyed conveyor
# at 52 turns against the top five, and only 9.3% of cuts ever rebuilt at all;
# the same teams rebuild 90.3% of theirs with a median delay of 1 turn.  The 52
# is simply this constant plus the walk.
#
# The exchange rate says rebuilding always wins.  A conveyor has 20 HP and a
# gunner does 7 damage for 4 ammo a shot, so destroying one costs them three
# shots -- 12 titanium, since ammo converts 1:1.  Replacing it costs us 3.
# Losing that trade for 52 turns is how a won opening becomes a lost game.
ROUTE_STALE_ROUNDS = 8
# How long a lane under live fire is paused before it is retried.  Short,
# because a suspended lane earns nothing and their turret may already be dead,
# dry, or rotated away.  Never permanent -- see _retire_watched_route.
ROUTE_SUSPEND_ROUNDS = 30
# The Courier's lane-inspection cadence.  Its idle turns previously went to
# scouting waypoints; a short cadence turns them into continuous repair cover.
COURIER_PATROL_ROUNDS = 3
# How many enemy logistics buildings constitute a network worth attacking.
ENEMY_ECONOMY_THRESHOLD = 5
# Furthest a worker will walk purely to wall an enemy deposit.
DENIAL_WALK_LIMIT_RATIO = 0.50
# Furthest a worker will walk to seal a gap we have already cut.  Larger than
# the denial limit because sealing is worth about seven times as much: they
# rebuild 40.1% of bare cuts and 5.7% of walled ones.
SEAL_WALK_LIMIT_RATIO = 0.70
# How long a worker keeps owing a wall to a transport it personally shot.  The
# shot may not kill outright -- a Builder deals 2 damage -- so the debt has to
# outlive a few turns of chipping, but not so long that a worker which has
# moved on keeps a stale obligation.  Beyond this the tile is still in
# ``cut_sites`` and can be sealed by the ordinary walk.
OWED_SEAL_ROUNDS = 8
# How far a worker already carrying a route will detour to seal a cut.  Kept
# tiny on purpose: a two-tile detour costs at most two turns and 3 titanium,
# while abandoning lane construction to chase distant gaps is how a walling
# bot starves itself.  Workers without a route use SEAL_WALK_LIMIT instead.
ROUTED_SEAL_DETOUR = 2
# Passive income per turn, read from the engine rather than copied out of it.
# Each connected Harvester delivers the same amount again, which makes this the
# natural unit for every income test below.
PASSIVE_INCOME_RATE = (
    GameConstants.PASSIVE_TITANIUM_AMOUNT / GameConstants.PASSIVE_TITANIUM_INTERVAL
)
# Walking limits are fractions of the board rather than tile counts.  The
# shipped maps run from 10x10 to 28x26, so half their perimeter -- the map's
# own unit of distance -- ranges from 10 to 27.  A flat eighteen-tile limit is
# the entire reachable board on fjordgate and barely a third of snowflake, so
# the same number meant "no limit" and "stay home" depending on the draw.  Each
# ratio is calibrated to reproduce the tuned tile count it replaced on a median
# board (span 20, the median of the fifteen shipped maps), and to adapt at both
# ends instead of only being right in the middle.
BOARD_SPAN_FALLBACK = 20
# Priority weight standing for our own Core tiles in the raid target table.
# It appeared as a bare 320 at four call sites, where copies drift apart.
PRIORITY_OWN_CORE = 320
# Rounds during which the first income lane keeps its full reserve.
OPENING_ROUTE_ROUNDS = 84
# Peak single-round team income proving real harvested economy rather than the
# opening bank: passive plus two connected Harvesters, less an allowance for
# arithmetic noise.  Written as the derivation so that a rules change to the
# passive drip carries through instead of silently invalidating the threshold.
TURRET_INCOME_FLOOR = PASSIVE_INCOME_RATE * 3 - 0.5
# A turret site counts as forward when it sits this close to a known enemy
# building.  Four tiles reaches a Gunner's three-tile range plus the square it
# stands on, so a site inside it can actually shoot their network.
TURRET_FORWARD_RANGE = 4
# Our own transports lost inside this many rounds, and how many it takes, to
# treat a turret as defending income rather than competing with it.
RAID_LOSS_WINDOW = 30
RAID_LOSS_TRIGGER = 2
# Earliest round a worker may walk off to sever an enemy lane.  This used to be
# RAID_ROUND (70), which is long after these games are decided -- their network
# is already at 24 transports by turn 60.  Cutting is cheap in a way turrets are
# not: a Builder shot costs 2 titanium and a Barrier is a building, so neither
# touches the unit cost scale.  The economy conditions it instead of a timer.
LANE_CUT_ROUND = 24
# Furthest a worker walks to reach an enemy lane it has not yet severed.
LANE_WALK_LIMIT_RATIO = 0.90
# Hit points at or below which a Builder may finish an enemy transport itself:
# four of its own swings.  Above this the demolition belongs to a Gunner, which
# spends no worker turn.  Derived from the engine so the trade stays correct if
# Builder damage is ever retuned.
BUILDER_FINISH_HP = GameConstants.BUILDER_BOT_ATTACK_DAMAGE * 4
# Escort Gunners one Builder may place across a whole game.
ATTACK_GUNNER_MAX = 3
# Titanium kept back beyond a Core-armour Barrier, so armouring can never
# consume the bank the Core needs for ammunition.
CORE_ARMOUR_RESERVE = 8
# Most ring squares this team will ever armour.  Twelve wrap the Core; a solid
# ring is what zeroed the economy in I57, so two thirds of them stay open.
CORE_ARMOUR_MAX = 4
# Round from which armouring is allowed at all: the opening must connect its
# first lane before any square beside the Core is spent on defence.
CORE_ARMOUR_ROUND = 60
# Armour is consumable and gets rebuilt, so the standing cap is not a spending
# cap.  One map replaced the lattice 137 times in a single game; Battlecode's
# postmortems name exactly this failure -- building constantly for defence
# exhausts the economy that was being defended.  This bounds the whole game.
CORE_ARMOUR_BUDGET = 14
# How far a medic walks back to a Core that is under fire.
MEDIC_RECALL_RANGE_RATIO = 0.70
# Standing ammunition floor once this team owns any turret.  A gunner shot costs
# 4 and a sentinel shot 10, so this is roughly fifteen gunner shots held ready.
ARMED_AMMO_FLOOR = 60
# Below this the pool cannot sustain an exchange, and ammunition outranks the
# next construction reserve.
ARMED_AMMO_URGENT = 24
# Ammunition may not pre-empt the opening route reserve before this round.
AMMO_URGENCY_ROUND = 48
# A turret must be affordable *with* ammunition to feed it.  Buying the turret
# alone produced 37.1% of our turrets never firing a single shot, each one still
# taxing every later build by 20% of base.
TURRET_AMMO_ESCORT = 12
# Conveyors pre-funded when committing to a new deposit.  This number is the
# team's growth rate: a worker beside a buildable deposit is refused unless the
# Core holds the Harvester plus this many belts plus one of margin, and that
# refusal was 79% of every arrival.  See _try_build_adjacent_harvester, and
# _run_core, which banks exactly this figure so the two cannot drift apart.
EXPANSION_CONVEYORS = 3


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
        # A completed route has a verified Harvester and final Core ingress.
        # It may unlock local pressure decisions.  Interrupted construction is
        # useful to remember for repairs, but must never masquerade as income
        # readiness just because part of its path was planned.
        self.completed_routes: list[list[int]] = []
        self.repair_routes: list[list[int]] = []
        self.patrol_route = 0
        self.patrol_cursor = 0
        self.last_patrol_round = -1000
        self.enemy_buildings: dict[int, EntityType] = {}
        self.friendly_conveyors: dict[int, Direction] = {}
        self.local_enemies: list[tuple[Position, int, EntityType]] = []
        self.siege_site = -1
        # Builder fire is normally a tactical finish, not a standing damage
        # job.  Track one recent economic target so a nearby enemy medic
        # cannot keep a worker burning two titanium and its entire turn into a
        # Harvester that is being repaired faster than we damage it.
        self.raid_target_entity = -1
        self.raid_target_hp = -1
        self.raid_target_round = -1000
        self.raid_block_until = -1000
        # A legal firing square is not necessarily viable.  Remember a
        # freshly destroyed counter-platform only while this Builder can
        # still see the consequence; that prevents the same worker from
        # feeding an enemy gunner the identical 20-titanium replacement.
        self.counter_site_watch: dict[int, int] = {}
        self.failed_counter_sites: dict[int, int] = {}

        # Navigation state.  The path contains flattened tile ids, starting
        # with the next tile to walk to.  It is rebuilt only when necessary.
        self.path: list[int] = []
        self.path_index = 0
        self.path_goal = -1
        self.blocked_steps = 0
        self.recent: list[int] = []
        self.history: list[int] = []
        # Unlike ``history``, a birth tile is never rewritten after a
        # Launcher displacement or a route-loop cleanup.  Opening ownership
        # needs that immutable identity to avoid every survivor believing it
        # is a secondary worker after one hostile shove.
        self.birth_tile = -1
        self.last_scan_round = -1000
        self.visible_round = -1000
        self.visible_ids: set[int] = set()
        self.visible_ores: list[int] = []

        # Harvester-to-Core construction state.  route[0] is the Harvester
        # tile; route[1:] are conveyor tiles, ordered from source to Core.
        self.route: list[int] | None = None
        self.route_index = 0
        self.final_stand = -1
        # A route that has been shot apart is not an investment to defend at
        # any price.  The owner remembers a short local blacklist so it can
        # seed a different deposit instead of repeatedly rebuilding the same
        # exposed Harvester/conveyor pair while the shooter is still alive.
        # This is intentionally unit-local: only a Builder that has actually
        # seen the break may make the topology decision.
        self.abandoned_ores: dict[int, int] = {}
        self.route_break_tiles: set[int] = set()
        # Tiles where this Builder destroyed an enemy transport, and the round
        # it happened.  A cut only idles a lane until they relay it; walling
        # the gap is what turns a two-titanium shot into permanent denial.
        self.known_ores: dict[int, int] = {}
        self.cut_sites: dict[int, int] = {}
        # The one tile *this* worker just shot a transport off, which it still
        # owes a wall.  Distinct from ``cut_sites`` -- that is every gap anyone
        # made, most of them by turret fire far from any Builder, and it is
        # served by a walk.  This one is served immediately: the worker is
        # already standing beside the tile, so the Barrier is one action away
        # and nothing but a live enemy ray or Core damage may take that action
        # first.  Measured over 85 ranked games, a wall placed six turns after
        # the cut is rebuilt 8.3% of the time and one placed fourteen turns
        # after it 43.1%, because their median rebuild delay is one turn.
        self.owed_seal = -1
        self.owed_seal_round = -1000
        # Team-wide economy estimate, derived rather than broadcast: the Store
        # has sixteen slots and all of them are taken.  See _note_team_income.
        self.last_resources = -1
        self.peak_income = 0.0
        # Where and when our own transports were destroyed.  The round decides
        # whether a turret is affordable; the tile decides where it may stand.
        # Keeping only the round conflated the two and let "we are being raided
        # somewhere" license a turret anywhere, which is how the siting rule
        # was silently waived in every raided game.
        self.own_transport_losses: list[tuple[int, int]] = []
        self.walled_sites: set[int] = set()
        self.lane_cache: list[list[int]] = []
        self.lane_round = -1
        self.attack_gunner_site = -1
        self.attack_gunner_built = 0
        self.route_seen_round: dict[int, int] = {}
        self.scout_target: Position | None = None
        self.scout_stage = 0
        self.fallback_stage = 0
        # Core-ring Barriers this Builder has placed across the whole game.
        self.core_armour_spent = 0

        # Core-local state.
        self.spawned = 0
        # Round at which this team last proved it owns a turret; -1 means never.
        self.armed_since = -1
        self.last_core_hp = -1

    # ------------------------------------------------------------------
    # Entry point / unit dispatch
    # ------------------------------------------------------------------

    def run(self, ct: Controller) -> None:
        """Never let an incidental API edge case permanently kill this unit."""

        try:
            self._note_team_income(ct)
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

    def _board_distance(self, ratio: float) -> int:
        """Turn a board-relative walking limit into tiles for *this* map.

        Half the perimeter is the map's own unit of distance and is known from
        the first turn, so every limit expressed against it is right on a
        10x10 board and on a 28x26 one.  The floor keeps the smallest maps
        workable: a limit that rounds to one or two tiles would stop a worker
        leaving the tile it is standing on.
        """

        span = (self.width + self.height) // 2
        if span <= 0:
            span = BOARD_SPAN_FALLBACK
        return max(4, round(span * ratio))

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
        # Strong replay cohorts retain roughly ten Builders through the
        # first real artillery exchange.  ``spawned`` is an historical
        # placement count, so a six/eight-worker schedule silently stopped
        # replacing the route owners that died before the economy matured.
        # Add capacity only after the opening roster has claimed its first
        # lanes, and retain the existing route reserve on every later spawn.
        # The total remains dimension-scaled and below the engine unit cap.
        if round_number >= 30:
            desired_workers = min(worker_cap, 7)
        if round_number >= 100:
            desired_workers = min(worker_cap, 9)
        if round_number >= 220:
            desired_workers = min(worker_cap, 11)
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
        rotational_contact = Position(
            self.width - 2 - core.x,
            self.height - 2 - core.y,
        )
        close_rotational_contact = (
            self._in_bounds(rotational_contact)
            and manhattan(core, rotational_contact) <= 12
        )
        if requested:
            # A live contact needs enough depth to keep every engaged turret
            # firing, not merely to let one new Gunner take a first shot.  A
            # Gunner shot costs four titanium and a Sentinel shot ten, so the
            # old 36-round buffer was about nine shots for the whole team and
            # ran dry mid-exchange, leaving paid-for turrets silent.  Sweeping
            # this target against v26 over 150 paired games each gave a clean
            # single peak -- 72:44%, 140:50%, 240:58%, 400:54%, 700:49% -- and
            # 240 then confirmed on an independent seed set.  Combined that is
            # 170-130 over 300 paired games, two-sided p = 0.024.  Beyond the
            # peak the stockpile simply strands titanium the economy needed.
            ammo_target = 240
        elif 2 <= round_number < 12 and close_rotational_contact:
            # A close rotational Core can yield a verified Gunner before its
            # first request reaches the Core.  Keep only the one-shot buffer
            # needed for that compact contact; universal precharging delayed
            # every first Harvester on the long or obstructed boards where no
            # early shot could possibly pay for it.
            ammo_target = 8
        elif phase == PHASE_HOLD and enemy_near_core:
            ammo_target = 80
        elif self.armed_since >= 0:
            # A standing floor once this team has ever built a turret.  The old
            # default was zero, so ammunition was bought only inside the
            # twelve-round window after a Builder requested it -- while a turret
            # lives about sixty-four turns.  We funded each turret for a fifth
            # of its life and it sat dry for the rest.
            #
            # Measured across 25 ranked games against the top five: we held
            # fewer than four ammunition -- less than one gunner shot -- for
            # 60.1% of the turn-slices in which we owned a turret.  They were
            # dry 1.5% of the time and sat on 41-56 ammunition all game.  That
            # is the real reason 37.1% of our turrets never fired a single shot
            # against their 3.5%: not where they stood, but that they had
            # nothing to fire.
            ammo_target = ARMED_AMMO_FLOOR
        else:
            ammo_target = 0
        if requested:
            self.armed_since = round_number
        reserve = max(
            route_reserve,
            self._opening_route_reserve(ct) if round_number < OPENING_ROUTE_ROUNDS else 0,
            worker_cost if self.spawned < desired_workers else 0,
        )
        # An unfed turret is the worst purchase in the game: it has already cost
        # 20-56 titanium, it permanently raises the price of every future
        # conveyor and harvester by 20% of base, and it contributes nothing.
        # So when we own turrets and the pool is genuinely dry, ammunition
        # outranks the next construction reserve rather than queueing behind it.
        # Without this the floor above never executes -- ``spare`` is normally
        # zero or negative, which is why 60.1% of our armed turn-slices had less
        # than a single gunner shot in stock.
        # Not during the opening.  Overriding the first route's reserve to buy
        # ammunition costs the economy that funds everything later, and it
        # measurably weakened the rush defence; the first lane comes first.
        if (
            self.armed_since >= 0
            and ammo < ARMED_AMMO_URGENT
            and round_number >= AMMO_URGENCY_ROUND
        ):
            reserve = min(reserve, ARMED_AMMO_URGENT)
        # Keep the price of one more deposit banked, and keep it at the figure
        # that actually gates the purchase.
        #
        # The growth loop is not missing -- instrumented over ten games, 32.6%
        # of every worker-turn after round 60 is already spent walking to a
        # deposit.  It is starved: those walks end at a deposit the team cannot
        # pay for four times out of five, so the Harvester count sits at 3.5
        # from the opening to the end while these opponents climb to 5.8.
        #
        # v48 reserved ``harvester + conveyor`` and changed nothing, because
        # that clears the cheap pre-check and not the commitment gate.  This
        # reserves what `_try_build_adjacent_harvester` really asks for, from
        # the same constant, so the two cannot drift apart again.
        #
        # It yields the moment there is anything to fight: a live contact, an
        # enemy at our Core, or HOLD.  With none of those, a dry turret has
        # nothing to shoot and a banked deposit costs us nothing.
        if not requested and not enemy_near_core and phase != PHASE_HOLD:
            reserve = max(
                reserve,
                ct.get_harvester_cost()
                + (EXPANSION_CONVEYORS + 1) * ct.get_conveyor_cost(),
            )
        spare = resources - reserve
        # The per-turn cap has to be able to refill a drained pool inside one
        # exchange; at 32 the Core could not keep up with its own turrets.
        # ``reserve`` still protects the next income lane, so this spends only
        # genuinely spare titanium.
        amount = min(160, ammo_target - ammo, spare)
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
        # On a board with a short axis, the centre-facing exit is both the
        # shortest first income route and the first plausible Gunner contact.
        # Spreading that opening across all four sides delays both by several
        # turns, while wider boards benefit from diversified ore coverage.
        # This uses only the board's traversable geometry, not a map identity
        # or a side-specific coordinate.
        if min(self.width, self.height) <= 10:
            centre = Position(self.width // 2, self.height // 2)
            candidates.sort(
                key=lambda pos: (
                    0 if self._ingress_direction(pos) is not None else 1,
                    manhattan(pos, centre),
                    self._oriented_position_key(pos),
                )
            )
            return candidates
        # Put one Builder on each cardinal Core side before taking a second
        # from any side.  It prevents the opening roster from stacking two
        # workers on one exit while nearby ore on another remains untouched.
        # The group order and the two choices within each side are
        # Core-normalized, so this is equally valid after rotation or on a
        # rectangular board.  Diagonal ring tiles are useful later, but do
        # not displace an immediately route-capable cardinal exit.
        side_groups: list[list[Position]] = [[], [], [], []]
        corners: list[Position] = []
        for pos in candidates:
            if pos.y == core.y - 1 and core.x <= pos.x <= core.x + 1:
                side_groups[0].append(pos)
            elif pos.x == core.x + 2 and core.y <= pos.y <= core.y + 1:
                side_groups[1].append(pos)
            elif pos.y == core.y + 2 and core.x <= pos.x <= core.x + 1:
                side_groups[2].append(pos)
            elif pos.x == core.x - 1 and core.y <= pos.y <= core.y + 1:
                side_groups[3].append(pos)
            else:
                corners.append(pos)
        side_groups = [group for group in side_groups if group]
        for group in side_groups:
            group.sort(key=self._oriented_position_key)
        side_groups.sort(key=lambda group: self._oriented_position_key(group[0]))
        ordered: list[Position] = []
        for depth in range(2):
            for group in side_groups:
                if depth < len(group):
                    ordered.append(group[depth])
        corners.sort(key=self._oriented_position_key)
        return ordered + corners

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

        if self.core_pos is None or self.birth_tile < 0:
            return False
        ring = self._spawn_ring(self.core_pos)
        return (
            len(ring) > 2
            and self.birth_tile == self._tile_id(ring[2])
        )

    def _is_opening_response_authority(self, target: Position) -> bool:
        """Select a real opening Builder, with a bounded absent-owner fallback.

        The Core normally creates only the first five positions of its ring.
        Choosing from the complete ring can therefore nominate a Builder that
        will not exist until much later (or at all if a spawn tile was
        blocked).  Restrict the election to that scheduled opening subset.
        Target-order gives the best actual spawn tile the first chance; an
        eight-turn staggered window lets the next actual birth take over when
        its predecessor was skipped, destroyed, or cannot make progress.  It
        is long enough for a genuine compact contact, while a completed
        structure's normal shared siege lease prevents any later cascade.
        """

        if self.core_pos is None or self.birth_tile < 0:
            return False
        opening_ring = self._spawn_ring(self.core_pos)[:5]
        if not opening_ring:
            return False
        try:
            own_spawn_index = next(
                index
                for index, tile in enumerate(opening_ring)
                if self.birth_tile == self._tile_id(tile)
            )
        except StopIteration:
            return False
        ordered = sorted(
            enumerate(opening_ring),
            key=lambda item: (
                manhattan(item[1], target),
                self._oriented_position_key(item[1]),
            ),
        )
        round_number = max(0, self.visible_round)
        start = 0
        for priority, (spawn_index, _) in enumerate(ordered):
            # A candidate cannot claim before the Core could have spawned it.
            # Each preceding candidate gets a compact-contact window before
            # a fallback birth is permitted to take over.
            start = max(start, spawn_index)
            if spawn_index == own_spawn_index:
                # The final fallback becomes permanent only after every
                # earlier owner's window has actually elapsed.  Without the
                # ``round_number >= start`` guard it was authorised from the
                # opening turn, so delayed Store leases could let it buy a
                # duplicate contact platform beside the intended owner.
                return (
                    priority == len(ordered) - 1 and round_number >= start
                ) or (start <= round_number < start + 8)
            start += 8
        return False

    def _is_primary_pressure_owner(self) -> bool:
        """Choose the actual opening-ring worker that owns early pressure.

        A nominal Vanguard birth tile can be unavailable when an earlier
        worker steps onto it before the Core's next spawn.  Selecting the
        birth tile closest to the rotational (or confirmed) target instead
        keeps the pressure role alive on corner and irregular layouts without
        assuming a particular spawn sequence succeeded.
        """

        if self.core_pos is None:
            return False
        if self.enemy_core is not None:
            target = self.enemy_core
        else:
            candidates = self._scout_candidates()
            if candidates is None:
                return False
            target = candidates[0]
        # A genuinely compressed straight corridor is the one opening where
        # the nominal Vanguard must retain first response long enough to see
        # and contest the opposing first source.  Dynamic fallback remains
        # essential on ordinary maps with a blocked birth tile, but applying
        # it immediately in this pinch can hand the visible-contact action to
        # a worker that is already walking away from the lane.
        if (
            self._is_compressed_straight_contact(target)
            and max(0, self.visible_round) <= 11
        ):
            return self._is_primary_vanguard()
        return self._is_opening_response_authority(target)

    def _is_compressed_straight_contact(self, target: Position) -> bool:
        """Whether two Core anchors form a short, map-spanning straight lane."""

        if self.core_pos is None:
            return False
        dx = abs(target.x - self.core_pos.x)
        dy = abs(target.y - self.core_pos.y)
        # Diagonal layouts and coincident anchors are not a straight artillery
        # corridor.  For an aligned pair, require both short absolute spacing
        # and a lane that occupies at least half of that board axis; this keeps
        # the special opening out of merely nearby, roomier maps.
        if (dx == 0) == (dy == 0):
            return False
        separation = dx + dy
        axis_length = self.width if dx else self.height
        return separation <= 8 and 2 * separation >= axis_length

    def _opening_pressure_scout_active(self, ct: Controller) -> bool:
        """Whether the primary pressure worker should verify rotation first.

        Competitive maps commonly use rotational symmetry, but this remains a
        *prior*, not a permanent assumption: fresh vision refutes the
        candidate through the normal Store mechanism.  Dedicating one of the
        five opening workers to this check lets the economy establish routes
        while the pressure unit reaches a real contact on short and medium
        maps instead of serialising both jobs on the same Builder.
        """

        if (
            not self._is_primary_pressure_owner()
            or self.enemy_core is not None
            or self._candidate_refuted(ct, 0)
        ):
            return False
        candidates = self._scout_candidates()
        if candidates is None:
            return False
        # A far diagonal needs a real income lane before one worker commits
        # to the long approach.  Compact lanes retain the immediate probe;
        # long lanes release the Vanguard immediately after its first route.
        if (
            manhattan(self.core_pos, candidates[0]) > 20
            and not self.completed_routes
        ):
            return False
        # Scale the scouting window with the board perimeter.  This supports
        # unfamiliar dimensions without leaving a worker committed forever on
        # an irregular, non-rotational local test map.
        return ct.get_current_round() < max(36, self.width + self.height + 16)

    def _opening_contact_staging_active(self, ct: Controller) -> bool:
        """Whether a Vanguard should reach a published Core firing site.

        A teammate can see and publish the enemy Core before the Vanguard is
        close enough to build.  That is useful information, not a reason for
        the combat worker to abandon the approach for a local ore contract.
        This remains a one-Gunner opening: ``siege_site`` ends the staging
        duty as soon as the first validated platform is placed.
        """

        return (
            self._is_primary_pressure_owner()
            and self.enemy_core is not None
            and self.siege_site < 0
            and ct.read_store(SLOT_SIEGE_LOCK) < ct.get_current_round()
            and manhattan(self.core_pos, self.enemy_core) <= 20
            # This is staging for the fast opening contact, not an instruction
            # to park an income worker near a known Core for the entire early
            # pressure phase.  Once the r4--7 window closes, ordinary
            # pressure workers return to the economy until an actual combat
            # target or the mature pressure phase calls them forward.
            and ct.get_current_round() < 8
        )

    def _try_rotational_contact_gunner(
        self, ct: Controller, pos: Position
    ) -> bool:
        """Place one reserve-protected Gunner on a short rotational lane.

        A rotational candidate supplies a scouting goal, but construction
        requires a currently observed Core and the engine's exact firing
        predicate.  The short opening window keeps this a tempo play: a late
        forward Gunner without a completed route is an unsupported donation,
        not useful pressure.
        """

        round_number = ct.get_current_round()
        if (
            ct.get_action_cooldown() != 0
            or round_number >= 20
            or ct.read_store(SLOT_SIEGE_LOCK) >= round_number
        ):
            return False
        if (
            self.visible_round == round_number
            and self._live_asset_shooters(ct)
        ):
            # A present route/Core ray is a response problem, not a licence
            # for every opening scout to add an unrelated speculative Gunner.
            return False
        confirmed = self.enemy_core is not None
        if confirmed:
            candidate_core = self.enemy_core
        else:
            if self._candidate_refuted(ct, 0):
                return False
            candidates = self._scout_candidates()
            if candidates is None:
                return False
            candidate_core = candidates[0]
        if (
            self.core_pos is not None
            and manhattan(self.core_pos, candidate_core) > 20
            and not self.completed_routes
        ):
            return False
        if not self._is_opening_response_authority(candidate_core):
            return False

        # On a compressed straight lane, a currently visible enemy structure
        # is stronger evidence than a symmetry-based staging guess.  Returning
        # lets the direct, exact-ray platform path below handle that target;
        # the condition is deliberately geometric so it cannot turn normal
        # diagonal or roomy openings into an eager turret race.
        if (
            self._is_compressed_straight_contact(candidate_core)
            and self._offensive_targets(direct_only=True)
        ):
            return False

        # The rotational hypothesis is useful for where to scout, but not a
        # licence to buy a turret aimed at empty ground.  An observed Core is
        # the only proof that the engine can validate a target and that the
        # long siege lease is worth taking.  Until then, advance to the same
        # contact site without spending titanium; a non-rotational or walled
        # map then falls back cleanly into the normal discovery/economy plan.
        if not confirmed:
            return self._advance_to_opening_contact_site(ct, pos, candidate_core)

        # A verified contact only earns *opening* capital while it is genuinely
        # fast.  A completed route is useful income, not proof that a lone
        # Builder should turn it into a delayed Core rush: on open boards that
        # trade loses to the opponent simply expanding.  Once the window has
        # passed, normal pressure waits for the economy phase, while immediate
        # enemy artillery still follows the tactical response paths.
        if round_number < 4 or round_number >= 8:
            return False

        # Preserve a Harvester plus a short, immediately useful first lane.
        # On maps where this early shot is geometrically impossible, no
        # titanium is spent and the normal scout/economy plan continues.
        reserve = max(
            ct.get_harvester_cost() + 2 * ct.get_conveyor_cost(),
            24,
        )
        if ct.get_global_resources() < ct.get_gunner_cost() + reserve:
            return False

        for site_direction in CARDINALS:
            site = pos.add(site_direction)
            if (
                not self._in_bounds(site)
                or (
                    self._near_our_core(site, 3)
                    and self._would_choke_core(site)
                )
                or (
                    not self.completed_routes
                    and not self._near_our_core(site, 6)
                )
            ):
                continue
            for target in core_tiles(candidate_core):
                facing = site.direction_to(target)
                if facing == Direction.CENTRE:
                    continue
                if not ct.can_fire_from(site, facing, EntityType.GUNNER, target):
                    continue
                if not self._may_build_turret(
                    ct, ct.get_gunner_cost(), site
                ):
                    return self._advance_to_opening_contact_site(
                        ct, pos, candidate_core
                    )
                if ct.can_build_gunner(site, facing):
                    ct.build_gunner(site, facing)
                    self.siege_site = self._tile_id(site)
                    # This long enough opening lease is essential because
                    # Store writes are delayed: it protects the first funded
                    # contact from becoming a same-opening turret cascade.
                    ct.write_store(SLOT_SIEGE_LOCK, round_number + 28)
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 14)
                    return True
        return self._advance_to_opening_contact_site(ct, pos, candidate_core)

    def _advance_to_opening_contact_site(
        self, ct: Controller, pos: Position, candidate_core: Position
    ) -> bool:
        """Advance the sole opening owner to a real short-range Gunner stand.

        On a compact map the Core can be just beyond the first ring's Gunner
        range.  Walking all the way to its footprint wastes the timing edge;
        this bounded search instead finds a stand adjacent to a 3--5 tile
        contact site on our side of the rotational candidate.  The later
        build still needs the normal engine ray validation.
        """

        if self.core_pos is None or ct.get_move_cooldown() != 0:
            return False
        approach = candidate_core.direction_to(self.core_pos)
        if approach == Direction.CENTRE:
            return False
        facing = approach.opposite()
        choices: list[Position] = []
        for target in core_tiles(candidate_core):
            for distance in (3, 4, 5):
                dx, dy = approach.delta()
                site = Position(
                    target.x + dx * distance,
                    target.y + dy * distance,
                )
                if not self._in_bounds(site):
                    continue
                site_id = self._tile_id(site)
                if (
                    (self.terrain is not None and self.terrain[site_id] == 2)
                    or site_id in self.hard_blocks
                    or site_id in self.known_blocked
                    or target not in ct.get_attackable_tiles_from(
                        site, facing, EntityType.GUNNER
                    )
                ):
                    continue
                for stand_direction in CARDINALS:
                    stand = site.add(stand_direction)
                    if not self._in_bounds(stand):
                        continue
                    stand_id = self._tile_id(stand)
                    if (
                        (self.terrain is not None and self.terrain[stand_id] == 2)
                        or stand_id in self.hard_blocks
                        or stand_id in self.known_blocked
                    ):
                        continue
                    choices.append(stand)
        if not choices:
            return False
        goal = min(
            choices,
            key=lambda stand: (
                manhattan(pos, stand), self._oriented_position_key(stand)
            ),
        )
        return self._move_toward(ct, pos, goal)

    # ------------------------------------------------------------------
    # Builder: sensing, tactical action selection, logistics and movement
    # ------------------------------------------------------------------

    def _run_builder(self, ct: Controller) -> None:
        self._ensure_world(ct)
        pos = ct.get_position()
        if self.unit_id < 0:
            self.unit_id = ct.get_id()
            self.birth_tile = self._tile_id(pos)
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
        offence_release = self._offence_release_round()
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

        # Core damage is the one time a quiet nearby Builder must refresh
        # immediately rather than wait for its normal three-round scan.  This
        # keeps exact counterfire based on present geometry without making
        # every remote miner rescan for the duration of a shared threat lease.
        if (
            threatened
            and self._near_our_core(pos, 8)
            and self.visible_round != round_number
            and ct.get_cpu_time_elapsed() <= 6200
        ):
            self._observe(ct, pos, force=True)

        # A nearly exhausted unit should not start a scan or path replan.  It
        # can still make a constant-size tactical or movement decision.
        if ct.get_cpu_time_elapsed() > 7600:
            goal = self._fallback_goal(pos)
            if goal is not None:
                self._try_alternate_move(ct, pos, goal)
            return

        # A live, exact firing ray is more informative than proximity or a
        # generic Store alarm.  Counter it before an adjacent raid can spend
        # the only action on an unrelated economic target.
        if self._try_active_shooter_response(ct, pos):
            return

        # A damaged Core or its immediate screen takes priority over all local
        # work.  Outside a home alarm, a legal adjacent interception is more
        # perishable than routine route maintenance.
        if threatened and self._try_emergency_defence(ct, pos):
            return
        # Close any gap we are already standing beside.  It sits here, above
        # route construction and above every raid, because the opportunity is
        # the most perishable on the board: they relay a bare transport in a
        # median of one turn, and the worker beside the gap this turn will not
        # be beside it later.  Everything below can wait a turn; this cannot.
        if self._try_immediate_seal(ct, pos):
            return
        # A legal adjacent artillery hit has a one-turn expiry: healing or
        # placing the next conveyor first can let it keep firing.  Defer
        # ordinary economic raids until after an active route action, so a
        # partial lane is not abandoned merely to chip a Harvester.
        if self._try_adjacent_raid(ct, pos, combat_only=True):
            return
        if self.route is not None:
            # A live Core/route alarm can still consume this turn on repair.
            if self._try_heal_priority(ct, pos, urgent=threatened):
                return
            if self._run_connector(ct, pos):
                return
        if threatened and self._try_heal_priority(ct, pos, urgent=True):
            return
        # Walling an already-cut gap outranks chipping the next conveyor, and
        # must be tested *before* the raid rather than after it.  Ordered the
        # other way it never executed once in 45 ranked games: a Builder parked
        # beside their trunk always has some other adjacent target, so the raid
        # returned True every single turn and the wall below was unreachable.
        # Two damage to one more conveyor is worth far less than permanently
        # closing the gap we just made -- they placed 9.5 Barriers a game to
        # our 0.0.  A raider already deep keeps working through a home alarm,
        # since it cannot help at home this turn anyway.
        raider_free = not threatened or self._far_from_home(pos)
        if self._try_adjacent_raid(ct, pos):
            return
        if raider_free and self._try_attack_gunner(ct, pos):
            return
        # In quiet turns, repair after the adjacent tactical opportunity.
        # Emergency healing remains above and is never delayed.
        if self._try_heal_priority(ct, pos):
            return
        if self._try_raid_screen(ct, pos, threatened):
            return

        # On a short, still-unconfirmed rotational lane, one opening-ring
        # Builder may establish a ready Gunner before the Core itself enters
        # vision.  Real contact and threat responses above always take
        # precedence, so this cannot displace an immediate defence.
        if not threatened and self._try_rotational_contact_gunner(ct, pos):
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
        # After the tiny Core-contact window, retain one early exception for
        # a *visible artillery* target with a fully protected route budget.
        # It is a single primary-worker counter-platform, not permission for
        # every scout to turn a newly seen Harvester into a turret race.
        early_verified_artillery = (
            8 <= round_number < offence_release
            and self._is_primary_pressure_owner()
            and self.visible_round == round_number
            and ct.get_global_resources()
            >= ct.get_gunner_cost() + self._opening_route_reserve(ct) + 8
            and any(
                entity_type
                in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER)
                for _, _, entity_type in self._offensive_targets(direct_only=True)
            )
        )
        if (
            # Before the normal pressure phase, one actual opening-ring
            # owner handles contact even if the nominal Vanguard spawn was
            # blocked.  Later, the regular Vanguard roles resume the wider
            # multi-unit siege plan under the shared lease.
            (
                (round_number < offence_release and self._is_primary_pressure_owner())
                or (round_number >= offence_release and self.role == PERSONA_VANGUARD)
            )
            and (
                4 <= round_number < 8
                or early_verified_artillery
                or round_number >= offence_release
            )
            and self.siege_site < 0
            and self.visible_round == round_number
            and (
                not self._has_close_confirmed_enemy_core()
                or self._is_primary_pressure_owner()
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

        # Each Builder retains ownership of its own completed routes.  The
        # inspection cadence is low, but makes a severed Harvester recoverable
        # even if the Courier is elsewhere or dead.
        if (self.completed_routes or self.repair_routes) and self._try_watch_route(
            ct, pos
        ):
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
            if self._try_local_defense(
                ct, pos, threatened
            ):
                return

        # Vanguards and the released Warden pressure only after a Core is
        # confirmed.  Directly observed contact is handled earlier by the
        # reactive screen, so no turret is bought from a blind symmetry guess.
        attack_phase = self._attack_phase(phase, round_number)
        # ``not threatened`` used to sit here and it reintroduced, for the
        # Warden, exactly the defect ``_attack_phase`` documents removing for
        # the Vanguard: the top teams park a Gunner near our Core and leave it,
        # holding the threat lease open continuously from about turn 80, so a
        # threat-gated release never fires again for the rest of the match.
        warden_can_press = (
            self.role == PERSONA_WARDEN
            and self.enemy_core is not None
            and attack_phase
            and round_number >= self._home_watch_until()
        )
        if self.role == PERSONA_VANGUARD or warden_can_press:
            if (
                attack_phase
                and self.enemy_core is not None
                and round_number >= offence_release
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
        opening_pressure = self._opening_pressure_scout_active(ct)
        opening_staging = self._opening_contact_staging_active(ct)
        if not (opening_pressure or opening_staging) and (
            self.role in (
                PERSONA_CARTOGRAPHER,
                PERSONA_COURIER,
                PERSONA_MINER,
            )
            or (
                self.role == PERSONA_WARDEN
                and not threatened
            )
            # A nearby Core sets PHASE_PRESSURE early on compact boards, but
            # the opening target-class gate deliberately keeps speculative
            # platforms off those boards until the dimension-aware release.
            # Let the Vanguard
            # fund routes during that interval rather than idling at a siege
            # staging tile with no legal build to make.
            or (
                self.role == PERSONA_VANGUARD
                and (not attack_phase or round_number < offence_release)
            )
        ):
            if self._try_build_adjacent_harvester(ct, pos):
                return

        goal = self._choose_builder_goal(ct, pos, phase, threatened)
        if goal is not None:
            self._move_toward(ct, pos, goal)

    def _attack_phase(self, phase: int, round_number: int) -> bool:
        """Whether offensive work is unlocked for this Builder.

        PHASE_HOLD is deliberately included for the Vanguard, and that is the
        single most important rule in this bot.  The old code treated a home
        alarm as a reason to stop attacking, which sounds prudent and loses
        every game against a good opponent: ranked replays show the top teams
        parking a Gunner eight tiles from our Core and simply leaving it there,
        which holds the threat lease open continuously from around turn eighty.
        A HOLD-gated offence therefore never fires again for the rest of the
        match.  The measured symptoms are unambiguous -- our Barriers placed
        0.0 per game against their 9.5, our turrets sitting a median five tiles
        from our *own* Core while theirs sit eight tiles from it, and our 31
        shots a game against their 181 from the same number of Gunners.

        The Vanguard and the Warden are released.  Every other role and all of
        the emergency-defence priorities above remain exactly as they were, so
        a genuine rush still meets the full home response.

        The Warden was added on the I50 replay audit of 175 ranked games: a
        turret of ours standing at *their* Core is the most productive asset
        either side owns -- 96.1% of them fire and they average 34.9 shots,
        against 14.5 for our home turrets and 15.4 for the ones they park on
        us -- and we place 1.16 a game against their 11.35.  The same audit
        shows our home defence is already healthy (6.87 planted a game to their
        2.93, median life 96 turns to their 49), so nothing defensive is being
        traded away here; exactly one persona was ever allowed to create the
        asset with the best return in the game.
        """

        if phase in (PHASE_PRESSURE, PHASE_ENDGAME):
            return True
        return (
            phase == PHASE_HOLD
            and self.role in (PERSONA_VANGUARD, PERSONA_WARDEN)
            and round_number >= self._offence_release_round()
            # Only leave the income race for a target that actually exists.
            # Against a pure turret creep with no logistics there is nothing
            # to whittle, and releasing the Vanguard anyway measured a drop
            # from 3135 to 1725 titanium a game -- a miner given up for no
            # return.  Aggression has to be aimed at something.
            and self._knows_enemy_economy()
        )

    def _knows_enemy_economy(self) -> bool:
        """Whether the enemy has a supply network worth attacking.

        A single conveyor is not a network.  An all-in turret creep keeps a
        token harvester or two, and releasing the Vanguard against that trades
        a live miner for nothing -- measured as a fall from 3135 to 1760
        titanium a game against the rush probe.  Requiring a real lane keeps
        us in the income race against all-in openings while still committing
        against the economic opponents where offence actually pays.
        """

        seen = 0
        for entity_type in self.enemy_buildings.values():
            if entity_type in (
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.HARVESTER,
            ):
                seen += 1
                if seen >= ENEMY_ECONOMY_THRESHOLD:
                    return True
        return False

    def _far_from_home(self, pos: Position) -> bool:
        """Whether this Builder is deep enough to act as a raider.

        A worker next to a burning Core should be healing or screening; one
        that is already across the map cannot help there this turn anyway, so
        the home alarm must not freeze it into doing nothing.
        """

        return not self._near_our_core(pos, 10)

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

    def _offence_release_round(self) -> int:
        """Return the earliest ordinary pressure round for this board.

        Fast, verified round-4--7 contact remains a useful exception.  Every
        other platform has to compete with the first income lane, however,
        and a fixed round number made rectangular boards behave as if they
        had the same walking and routing cost.  The perimeter is the stable
        map-agnostic signal here: compact maps are released promptly while a
        long detour board receives time to complete and defend one route.
        """

        short_axis = min(self.width, self.height)
        if short_axis <= 10:
            # A narrow board can have a large perimeter but still expose both
            # cores and their first lanes across one very short axis.  Keep a
            # modest guard for a 30x8 travel lane while not postponing every
            # 21x8/8x22 counter-pressure opportunity into a lost turret race.
            return max(34, min(54, self.width + self.height + 6))
        # Release a confirmed pressure lane shortly after a normal opening
        # route can finish, while retaining the perimeter scaling and the
        # Core-confirmation gate on every map dimension.
        return max(36, min(68, self.width + self.height + 16))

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
            # ``get_nearby_tiles`` is useful for terrain refreshes, but the
            # authoritative current-vision predicate is the only safe basis
            # for refuting a global symmetry hypothesis.  Otherwise a stale
            # or broad tile list can erase the real candidate before a scout
            # has actually seen what occupies it.
            if tile_id not in self.visible_ids or not ct.is_in_vision(candidate):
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
                    # A tile that held an enemy transport and is now empty is a
                    # cut, whoever made it.  This used to be recorded only by
                    # ``_try_adjacent_raid``, so every kill our turrets made --
                    # 150 to 200 shots a game -- was invisible to the walling
                    # logic.  That is why only 19% of our cuts were ever walled.
                    # Walling matters enormously: across 70 ladder games they
                    # rebuilt 40.1% of the transports we cut and left bare, and
                    # only 5.7% of the ones we walled.  A tile our guns have
                    # already cleared is the cheapest wall site on the board.
                    former = self.enemy_buildings.pop(tile_id, None)
                    if former in (
                        EntityType.CONVEYOR,
                        EntityType.SPLITTER,
                        EntityType.HARVESTER,
                    ):
                        self.cut_sites[tile_id] = round_number
                    # The mirror image: a tile that held *our* transport and is
                    # now empty is their raid landing.  A turret bought while
                    # this is happening defends income rather than competing
                    # with it, which is the one thing the economic gate could
                    # not see -- without turrets we lose 316 conveyors against
                    # 238 with them.
                    if tile_id in self.friendly_conveyors:
                        self.own_transport_losses.append((round_number, tile_id))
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
                    # Remember deposits once seen.  ``visible_ores`` is rebuilt
                    # from current vision on every scan, so without a memory a
                    # worker standing in a mined-out pocket concludes the map
                    # has no ore left and falls through to scouting.  That is
                    # the measured cause of our conveyor count flatlining near
                    # fifteen while ranked opponents reach forty-eight.
                    self.known_ores[tile_id] = round_number
                else:
                    # Seen and not a free deposit: taken, built on, or never
                    # ore.  Forget it so the fallback cannot send a worker to
                    # a square somebody already harvested.
                    self.known_ores.pop(tile_id, None)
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

    def _raid_reference_core(self, ct: Controller) -> Position | None:
        """Return direct Core evidence, or the opening rotational prior.

        This is used only to value a *repeatedly repaired* economic target.
        Direct observation supersedes the prior as soon as it exists; until
        then, the same rotational hypothesis that drives the scout prevents a
        near-base Harvester from trapping a Builder in stationary chip fire.
        """

        if self.enemy_core is not None:
            return self.enemy_core
        # Once fresh vision has disproved rotational symmetry, do not keep
        # valuing remote targets against that obsolete opening prior.
        if self.core_pos is None or self._candidate_refuted(ct, 0):
            return None
        return Position(
            self.width - 2 - self.core_pos.x,
            self.height - 2 - self.core_pos.y,
        )

    def _is_guardable_economic_raid(
        self, target: Position, entity_type: EntityType, raid_core: Position | None
    ) -> bool:
        """Whether failed-progress fire here should release the Builder.

        A remote Harvester can be worth contesting even while repaired: its
        long unfinished return lane is an exposed investment.  By contrast,
        an income building close to the enemy base, or any transport piece,
        is the common repair-loop trap and receives the short cooldown.
        """

        if entity_type not in (
            EntityType.HARVESTER,
            EntityType.CONVEYOR,
            EntityType.SPLITTER,
            EntityType.BARRIER,
        ):
            return False
        return entity_type != EntityType.HARVESTER or (
            raid_core is not None
            and min(
                manhattan(target, core_tile) for core_tile in core_tiles(raid_core)
            ) <= self._board_distance(RAID_GUARD_CORE_RADIUS_RATIO)
        )

    def _is_protected_artillery_duel(
        self,
        ct: Controller,
        pos: Position,
        target: Position,
        building_id: int,
        entity_type: EntityType,
        hp: int,
    ) -> bool:
        """Whether firing this adjacent turret is a losing one-Builder trade.

        A Builder deals two damage, while one adjacent enemy Builder can
        restore four.  Do not let a lone worker stand in the current firing
        ray of a Gunner or Sentinel and repeat that unwinnable exchange.  The
        condition is deliberately narrow: a finishable target, an unprotected
        turret, or one not shooting this Builder remains a valid interception.
        """

        if (
            hp <= 2
            or entity_type not in (EntityType.GUNNER, EntityType.SENTINEL)
            or self.visible_round != ct.get_current_round()
        ):
            return False
        protected = any(
            enemy_type == EntityType.BUILDER_BOT
            and manhattan(enemy_pos, target) == 1
            for enemy_pos, _, enemy_type in self.local_enemies
        )
        if not protected:
            return False
        try:
            facing = ct.get_direction(building_id)
            return (
                facing != Direction.CENTRE
                and target.direction_to(pos) == facing
                and ct.can_fire_from(target, facing, entity_type, pos)
            )
        except Exception:
            return False

    def _try_adjacent_raid(
        self, ct: Controller, pos: Position, combat_only: bool = False
    ) -> bool:
        """Attack the highest-value adjacent enemy building when affordable.

        A Builder's damage is inefficient against a Core, but severing a
        terminal conveyor / splitter can idle an entire four-harvester trunk.
        """

        own_team = ct.get_team()
        round_number = ct.get_current_round()
        raid_core = self._raid_reference_core(ct)
        # Before this Builder has finished a lane, a healthy adjacent enemy
        # Harvester is an invitation to spend several turns and titanium in a
        # repair race.  It is not a reason to abandon our own first source.
        # Finishing a one-shot target remains allowed, as do all artillery
        # targets; the guard is based on income state and exact HP rather than
        # a coordinate, map family, or presumed opponent opening.
        pre_income_raid = (
            not self.completed_routes
            and round_number < self._offence_release_round()
        )
        best_pos: Position | None = None
        best_score = -1
        best_entity_id = -1
        best_type: EntityType | None = None
        best_hp = -1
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
            if combat_only and building_type not in (
                EntityType.GUNNER,
                EntityType.SENTINEL,
                EntityType.LAUNCHER,
            ):
                continue
            current_hp = ct.get_hp(building_id)
            if self._is_protected_artillery_duel(
                ct,
                pos,
                target,
                building_id,
                building_type,
                current_hp,
            ):
                continue
            if (
                pre_income_raid
                and building_type
                in (
                    EntityType.HARVESTER,
                    EntityType.CONVEYOR,
                    EntityType.SPLITTER,
                    EntityType.BARRIER,
                )
                and current_hp > 2
            ):
                continue
            # One cut per lane, then leave.  A lane is severed by a single
            # walled gap: everything upstream of it stops delivering whether or
            # not the neighbouring tiles still stand.  Continuing to chew the
            # same trunk spends ten builder-turns a conveyor to remove capacity
            # that is already earning them nothing, while a different lane goes
            # untouched.  If we have already sealed a gap within two tiles of
            # this transport, its lane is done -- move on and cut a new one.
            if building_type in (EntityType.CONVEYOR, EntityType.SPLITTER):
                if any(
                    manhattan(target, self._position(walled)) <= 2
                    for walled in self.walled_sites
                ):
                    continue
                # Do not cut what we are not allowed to close.  A bare gap is
                # relaid 84% of the time for 3 titanium, so cutting a tile we
                # cannot close spends ten Builder turns buying them a one-turn
                # repair.  Over 85 ranked games 1,808 of our 1,972 cuts were
                # left bare; refusing the unclosable ones up front is half of
                # why that number was so large.
                #
                # Near our own Core the test is deliberately weaker.  We refuse
                # to *wall* there because a Barrier blocks our ingress as
                # readily as theirs, but an enemy transport inside our own
                # ground is siphoning our deposit, and cutting it pays for
                # itself whether or not a wall follows -- and often a belt of
                # ours can take the tile instead.
                if not (
                    self._seal_is_legal(target)
                    or self._near_our_core(target, 8)
                ):
                    continue
                # One cut per lane, then leave it.  A Builder deals 2 damage
                # against a 20-hit-point conveyor, so a hand-cut costs ten
                # worker-turns -- turns that would lay three conveyors or start
                # a harvester.  Builders finish what is nearly dead and seal the
                # gap; Gunners do the demolition.  Only the raider commits to a
                # full cut, and only when a Barrier is affordable, because an
                # unsealed cut is rebuilt 40.1% of the time against 5.7% sealed.
                if ct.get_global_resources() < ct.get_barrier_cost() + 2:
                    continue
                # A Builder that may not open a healthy transport can never be
                # the unit standing beside the gap when it opens, so it can
                # never place the wall on the following turn.  That is why only
                # 27% of our seals landed within a turn of the cut while the
                # rest waited for somebody to walk over: the units allowed to
                # make gaps (turrets) and the units able to close them
                # (Builders) were never in the same place.  A worker that has
                # already reached their lane commits to the cut, then walls it;
                # the ``walled_sites`` proximity rule above still stops it
                # chewing a second conveyor on a trunk that is already dead.
                if current_hp > BUILDER_FINISH_HP and not (
                    self.role == PERSONA_VANGUARD
                    or self._far_from_home(pos)
                ):
                    continue
            # The same next-turn HP proof that releases a Builder from a
            # repaired Harvester also applies to protected artillery.  A lone
            # Builder deals two damage while one enemy medic repairs four;
            # keep firing only when allied focus actually drives the target
            # down.  Core pressure remains intentionally untracked here.
            track_progress = (
                building_type
                in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER)
                or self._is_guardable_economic_raid(
                    target, building_type, raid_core
                )
            )
            if track_progress:
                if (
                    building_id == self.raid_target_entity
                    and round_number < self.raid_block_until
                ):
                    continue
                # Only compare the turn immediately after our own shot.  A
                # later HP change may be allied progress rather than evidence
                # of a live repair loop, while a non-decrease on the next
                # turn is exact evidence that stationary Builder fire is not
                # buying the target down.
                if (
                    building_id == self.raid_target_entity
                    and self.raid_target_round == round_number - 1
                    and current_hp >= self.raid_target_hp
                ):
                    self.raid_block_until = round_number + 12
                    self.raid_target_round = -1000
                    continue
            score = value.get(building_type, 10)
            if building_type == EntityType.CORE:
                if current_hp <= 28:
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
                best_entity_id = building_id
                best_type = building_type
                best_hp = current_hp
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
            # Remember every transport tile we shoot at.  Once the building is
            # gone the tile becomes wall-eligible, which converts a temporary
            # outage into a permanent reroute for the whole lane behind it.
            if best_type in (
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.HARVESTER,
            ):
                self.cut_sites[self._tile_id(best_pos)] = round_number
                # This worker is standing beside the tile it just shot, so it
                # is the one unit on the board that can close the gap the turn
                # it opens.  Record the debt; ``_try_owed_seal`` collects it
                # ahead of route work on the next action.
                if self._seal_is_legal(best_pos):
                    self.owed_seal = self._tile_id(best_pos)
                    self.owed_seal_round = round_number
            if best_type is not None and (
                best_type
                in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER)
                or self._is_guardable_economic_raid(
                    best_pos, best_type, raid_core
                )
            ):
                self.raid_target_entity = best_entity_id
                self.raid_target_hp = best_hp
                self.raid_target_round = round_number
            return True
        return False

    # ``_try_supply_wall`` was removed here.  It had two branches and both
    # moved: adjacent cut sites are now closed by ``_try_immediate_seal``,
    # which runs above route construction rather than below it, and the
    # ore-denial branch moved into that same method.  Left in place it was
    # called 23,581 times and placed nothing, because everything it could
    # reach had already been handled one rung higher in the ladder.

    def _may_build_turret(
        self,
        ct: Controller,
        cost: int,
        site: Position | None = None,
        offensive: bool = False,
    ) -> bool:
        """Can the economy pay for one more turret, and is this a site worth it?

        The single gate in front of every turret the bot builds.  Across 85
        ranked games, in every game we won we held zero turrets at turn 30 and
        at most one at turn 60; in every game we lost we held one and two.  The
        wins go on to build three or four by turn 150, so turrets are not the
        problem -- early ones are.  The mechanism is the cost-scaling law:
        scale is 100 + 20*(units - 1) and turrets are units, so one bought at
        turn 30 taxes every later building for the whole game, before there is
        any income to pay it.

        Siting is the other half.  Our turrets land a median 5.5 tiles from our
        own base and 20 from theirs; every opponent above us puts theirs 6
        tiles from *our* base.  ``_select_platform_site`` cannot fix that -- it
        only ranks the four squares beside the Builder -- so the decision has
        to carry the requirement.

        A previous attempt gated on the round number and moved nothing, because
        it was applied to two of the seven paths that build turrets and the
        dominant one was not among them.  Hence one helper, called immediately
        before every construction call.
        """

        held = ct.get_global_resources()
        if held < cost:
            return False
        round_number = ct.get_current_round()
        if site is not None and not (
            self._turret_site_forward(site)
            or (self._under_lane_raid(round_number) and self._near_raided_lane(site))
        ):
            # A turret on our own approaches costs exactly as much scale as one
            # on their network and denies nothing.  The only home turret worth
            # its permanent tax is one standing on a lane they are actively
            # cutting, or a Core emergency, which never reaches this method.
            return False
        if not (
            offensive
            or self._economy_running()
            or self._under_lane_raid(round_number)
        ):
            # No harvested income yet, so there is nothing for a turret to
            # protect and every point of scale it adds comes out of an economy
            # that has not been built.  An offensive turret is exempt: it
            # covers a lane we have already cut so their Builders cannot walk
            # back and relay it, which is worth more than the scale.  The
            # budget test below still applies, so it cannot fire while broke.
            return False
        conveyor = ct.get_conveyor_cost()
        scale = conveyor / 3.0 if conveyor else 1.0
        # One more unit moves the multiplier from ``scale`` to ``scale + 0.2``.
        bump = (scale + 0.2) / scale if scale else 1.2
        follow_on = (ct.get_harvester_cost() + 3 * conveyor) * bump
        return held - cost >= follow_on

    def _note_team_income(self, ct: Controller) -> None:
        """Estimate the team's connected-Harvester count without a Store slot.

        The Store has exactly sixteen slots and every one is already spoken
        for, so a team-wide economy figure cannot be broadcast -- it has to be
        derived from something already team-wide.  ``get_global_resources`` is:
        it is the team bank, identical for every unit that reads it.

        Income is exactly 2.5 a turn passive plus 2.5 for each *connected*
        Harvester, both measured.  Spending only ever subtracts, so the largest
        single-round rise this unit has ever seen is a lower bound on the
        team's real income, tightened every quiet round.  A peak of 5 proves
        one connected Harvester, 7.5 proves two.

        This replaces the per-worker ``completed_routes`` test, which asked
        whether *this Builder* was delivering and so let a worker with one lane
        buy a turret while the team's economy was collapsing, and barred a
        freshly spawned worker while the team was rich.
        """

        resources = ct.get_global_resources()
        if self.last_resources >= 0:
            gain = resources - self.last_resources
            if gain > self.peak_income:
                self.peak_income = gain
        self.last_resources = resources

    def _economy_running(self) -> bool:
        """Whether the team has real harvested income, not just its opening bank."""

        return self.peak_income >= TURRET_INCOME_FLOOR

    def _under_lane_raid(self, round_number: int) -> bool:
        """Are their raiders actively dismantling our lanes right now?

        The gate exists because turrets tax the economy, but the measurement
        behind it only ever counted that tax and never what a turret prevents:
        without them we lose 316 conveyors to their Builders against 238 with
        them.  A turret bought while our own transports are being cut is
        defending income rather than competing with it, so it is exempt.
        """

        cutoff = round_number - RAID_LOSS_WINDOW
        self.own_transport_losses = [
            entry for entry in self.own_transport_losses if entry[0] >= cutoff
        ]
        return len(self.own_transport_losses) >= RAID_LOSS_TRIGGER

    def _near_raided_lane(self, site: Position) -> bool:
        """Is this square on a lane of ours they are actually cutting?

        The affordability exemption and the siting rule are different
        questions, and answering both with "we are being raided" waived siting
        in every raided game -- which is every game.  A turret defending income
        has to stand where the income is being taken, not merely somewhere on
        the board while a raid happens elsewhere.
        """

        return any(
            manhattan(site, self._position(tile_id)) <= TURRET_FORWARD_RANGE
            for _, tile_id in self.own_transport_losses
        )

    def _turret_site_forward(self, site: Position) -> bool:
        """Does this square deny *their* ground rather than screen ours?

        Measured over every real game we hold, our turrets land a median 5.5
        tiles from our own base and 20 from theirs, while every opponent above
        us puts theirs 6 tiles from *our* base.  The two profiles are mirror
        images, and the site chooser cannot fix it: it only ever ranks the four
        squares beside the Builder, so a turret lands wherever the worker
        happened to be standing when it decided to build.  The decision is
        therefore what has to carry the requirement.
        """

        for tile_id in self.enemy_buildings:
            if manhattan(site, self._position(tile_id)) <= TURRET_FORWARD_RANGE:
                return True
        if self.enemy_core is not None and self.core_pos is not None:
            return manhattan(site, self.enemy_core) <= manhattan(site, self.core_pos)
        return False

    def _turret_emergency(self, ct: Controller) -> bool:
        """The one condition that overrides the economic turret gate.

        The Core writes this lease when it loses hit points or an enemy stands
        beside it, and it is the same signal that drives emergency defence.  It
        is deliberately the override rather than a narrower damage-only test,
        because the bot must not be killable by a sudden rush at the Core --
        waiting for the first hit point before allowing a defensive turret
        would trade the failure we measured for one we already know is fatal.
        """

        round_number = ct.get_current_round()
        return ct.read_store(SLOT_THREAT) >= round_number and round_number > 0

    def _place_seal(self, ct: Controller, site: Position) -> bool:
        """Close one tile: our belt if it steals, otherwise a Barrier.

        Shared by the opportunistic wall and by the owed seal so both close a
        gap the same way, and so a change to how we close one cannot silently
        apply to only half the cuts we make.
        """

        tile_id = self._tile_id(site)
        if self._try_siphon_conveyor(ct, site):
            self.cut_sites.pop(tile_id, None)
            if self.owed_seal == tile_id:
                self.owed_seal = -1
            if self.attack_gunner_site < 0:
                self.attack_gunner_site = tile_id
            return True

        if not ct.can_build_barrier(site):
            return False
        ct.build_barrier(site)
        self.walled_sites.add(tile_id)
        self.cut_sites.pop(tile_id, None)
        if self.owed_seal == tile_id:
            self.owed_seal = -1
        if self.attack_gunner_site < 0:
            self.attack_gunner_site = tile_id
        return True

    def _seal_is_legal(self, site: Position) -> bool:
        """Can this tile actually take one of our walls?

        Asked *before* cutting as well as before walling.  A gap we are not
        allowed to close is a gap they relay for 3 titanium, so cutting it
        spends ten Builder turns to buy them a one-turn repair.
        """

        tile_id = self._tile_id(site)
        return (
            self._in_bounds(site)
            and tile_id not in self.walled_sites
            and tile_id not in self.friendly_conveyors
            and not self._near_our_core(site, 8)
        )

    def _try_immediate_seal(self, ct: Controller, pos: Position) -> bool:
        """Close any gap this worker is already standing beside, right now.

        This is the whole fix for seal *latency*, and it has to cover two kinds
        of gap because they fail for different reasons.

        A gap this worker cut itself is tracked as ``owed_seal``.  It went
        unsealed because the opportunistic wall sits *underneath* route
        construction in the action ladder: a Builder that severed a conveyor
        while holding a lane went back to laying conveyor and walled the gap a
        median fourteen turns later, by which time they had relaid it.  Their
        median rebuild delay is one turn; cuts we sealed within six turns were
        rebuilt 8.3% of the time, cuts sealed at fourteen, 43.1%.

        A gap our *turrets* made is the larger group -- they make most of the
        cuts, at 7 damage a shot against a Builder's 2 -- and it went unsealed
        because no worker was there.  But a Builder that happens to walk past
        one is in exactly the same position as the one that cut it, and closing
        it costs the same single action and 3 titanium.  Passing it by to lay
        one more conveyor is how 1,808 of our 1,972 cuts were left bare.

        Only a live enemy firing ray and a damaged Core outrank this.
        """

        if ct.get_action_cooldown() != 0:
            return False
        if (
            ct.get_global_resources()
            < ct.get_barrier_cost()
            + SUPPLY_WALL_RESERVE_CONVEYORS * ct.get_conveyor_cost()
        ):
            return False
        round_number = ct.get_current_round()
        if (
            self.owed_seal >= 0
            and round_number - self.owed_seal_round > OWED_SEAL_ROUNDS
        ):
            # Stale: the worker has moved on, or the transport survived.  The
            # tile stays in ``cut_sites`` so the ordinary walk can still get it.
            self.owed_seal = -1

        # The self-made gap first: it is the most recent, so it is the one they
        # have had least time to relay.
        candidates: list[Position] = []
        if self.owed_seal >= 0:
            candidates.append(self._position(self.owed_seal))
        deposits: list[Position] = []
        deny_ore = round_number >= RAID_ROUND or self.role == PERSONA_VANGUARD
        for direction in CARDINALS:
            neighbour = pos.add(direction)
            if self._tile_id(neighbour) in self.cut_sites:
                candidates.append(neighbour)
            elif deny_ore and not self._ore_is_safe(neighbour):
                # A Barrier may stand on ore, which deletes that deposit for
                # the rest of the game for 3 titanium and no unit.  This branch
                # used to live in ``_try_supply_wall``; that method's other
                # branch is now handled above, and leaving the deposit case
                # stranded behind a method nothing else could reach is how it
                # fell to zero placements.  Ask the engine rather than the
                # cached scan: ``visible_ores`` is rebuilt only on scan rounds.
                try:
                    if ct.get_tile_env(neighbour) == Environment.ORE_TITANIUM:
                        deposits.append(neighbour)
                except Exception:
                    pass
        # Cuts first: a gap they can relay this turn is more perishable than a
        # deposit that will still be there in fifty.
        candidates.extend(deposits)

        for site in candidates:
            if manhattan(pos, site) != 1 or not self._seal_is_legal(site):
                continue
            if ct.get_tile_building_id(site) is not None:
                # Still standing -- our shot did not finish it.  Keep the debt
                # and let the raid path below carry on chipping the same tile.
                continue
            if self._place_seal(ct, site):
                return True
        return False

    def _try_siphon_conveyor(self, ct: Controller, site: Position) -> bool:
        """Lay our belt on a cut tile that touches one of their Harvesters.

        Their Harvester then feeds us as well as them.  The belt points at
        whichever neighbour continues toward our own Core, so if a chain ever
        reaches it the titanium arrives; until then it still blocks the relay.
        """

        own_team = ct.get_team()
        adjacent_enemy_harvester = False
        for direction in CARDINALS:
            neighbour = site.add(direction)
            if not self._in_bounds(neighbour):
                continue
            building_id = ct.get_tile_building_id(neighbour)
            if (
                building_id is not None
                and ct.get_team(building_id) != own_team
                and ct.get_entity_type(building_id) == EntityType.HARVESTER
            ):
                adjacent_enemy_harvester = True
                break
        if not adjacent_enemy_harvester or self.core_pos is None:
            return False
        # Face the neighbour that moves titanium homeward.
        facing = min(
            (d for d in CARDINALS if self._in_bounds(site.add(d))),
            key=lambda d: manhattan(site.add(d), self.core_pos),
            default=None,
        )
        if facing is None or not ct.can_build_conveyor(site, facing):
            return False
        ct.build_conveyor(site, facing)
        return True

    def _try_attack_gunner(self, ct: Controller, pos: Position) -> bool:
        """Cover one cut lane so their Builders cannot simply repair it.

        A cut without cover is a delay, not a loss: their worker walks back and
        relays the tile.  A Gunner watching the gap makes the repair cost them
        a unit.  This is the one place in the offence package that buys a unit,
        so it is limited to a single Gunner per raider and is only unlocked
        after that raider has actually cut or walled something.
        """

        if (
            self.attack_gunner_built >= ATTACK_GUNNER_MAX
            or self.role not in (PERSONA_VANGUARD, PERSONA_CARTOGRAPHER)
            or ct.get_action_cooldown() != 0
            or self.visible_round != ct.get_current_round()
            or ct.get_current_round() < RAID_ROUND
            or ct.get_global_resources()
            < ct.get_gunner_cost() + ATTACK_GUNNER_RESERVE
        ):
            return False
        # Prefer a tile we have already walled, then any live enemy transport
        # in sight.  A Builder shot is two damage, so cutting a twenty-hit-point
        # conveyor by hand costs ten turns; a Gunner does seven a shot without
        # moving.  Placing it beside their lane rather than ours is the whole
        # point -- their turrets sit a median eight tiles from our Core and
        # fire 181 times a game, ours sit five tiles from our own Core and
        # fire 31.
        target: Position | None = None
        if self.attack_gunner_site >= 0:
            candidate = self._position(self.attack_gunner_site)
            if manhattan(pos, candidate) <= 4:
                target = candidate
        if target is None:
            best = 10**9
            for tile_id, entity_type in self.enemy_buildings.items():
                if entity_type not in (
                    EntityType.CONVEYOR,
                    EntityType.SPLITTER,
                    EntityType.HARVESTER,
                ):
                    continue
                if tile_id not in self.visible_ids:
                    continue
                spot = self._position(tile_id)
                distance = manhattan(pos, spot)
                if distance <= 4 and distance < best:
                    best = distance
                    target = spot
        if target is None:
            return False
        for direction in CARDINALS:
            site = pos.add(direction)
            if not self._in_bounds(site) or self._near_our_core(site, 8):
                continue
            for facing in ALL_DIRECTIONS:
                if facing == Direction.CENTRE:
                    continue
                if not ct.can_fire_from(site, facing, EntityType.GUNNER, target):
                    continue
                if not ct.can_build_gunner(site, facing):
                    continue
                if not self._may_build_turret(
                    ct, ct.get_gunner_cost(), site, offensive=True
                ):
                    return False
                ct.build_gunner(site, facing)
                # One escort per raider, permanently.  The cost-scaling law
                # taxes every later conveyor and harvester by 20% of base per
                # unit, so this stays bounded at a single turret however many
                # lanes this Builder goes on to cut.
                self.attack_gunner_site = -1
                self.attack_gunner_built += 1
                return True
        return False

    # A Builder raid goal was tested here and removed.  Sending a Vanguard to
    # hand-cut enemy lanes cost 20% of our own titanium a game and destroyed no
    # more enemy structures than leaving it mining: a Builder deals two damage
    # against a twenty-hit-point conveyor, so a single cut costs ten turns of
    # income.  Offence is carried by forward turrets instead, which fire seven
    # a shot without giving up a worker's turn.

    def _enemy_lanes(self, round_number: int) -> list[list[int]]:
        """Connected runs of remembered enemy transports, cached per round."""

        if self.lane_round == round_number:
            return self.lane_cache
        tiles = {
            tile_id
            for tile_id, entity_type in self.enemy_buildings.items()
            if entity_type in (EntityType.CONVEYOR, EntityType.SPLITTER)
        }
        lanes: list[list[int]] = []
        seen: set[int] = set()
        for tile_id in tiles:
            if tile_id in seen:
                continue
            stack = [tile_id]
            component: list[int] = []
            while stack:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                component.append(current)
                for neighbour in self._ordered_neighbors(current):
                    if neighbour in tiles and neighbour not in seen:
                        stack.append(neighbour)
            if len(component) >= 3:
                lanes.append(component)
        self.lane_cache = lanes
        self.lane_round = round_number
        return lanes

    def _lane_cut_goal(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> Position | None:
        """Walk to the nearest enemy lane we have not yet severed.

        A lane is severed by one walled gap: everything upstream stops
        delivering whether or not its neighbours still stand.  So the target is
        the nearest run we have *not* cut, not the nearest enemy building --
        which is usually on a lane we already broke.  Measured: their network
        formed about thirty distinct runs and we had a wall touching only 25.8%
        of them, while barriers piled up on the two or three we fought over.
        """

        # Reach is what actually limits this bot's denial game.  Against the
        # top teams we cut 5.7 of their transports a game, against 27 in a
        # mirror -- we simply never arrive.  The old gate was ``RAID_ROUND``
        # (70), long after these games are decided: their network is already at
        # 24 transports by turn 60 and 35 by turn 100 while ours stalls at 12.
        #
        # Cutting is cheap in exactly the way turrets are not.  A Builder shot
        # costs 2 titanium and a Barrier is a *building*, so neither touches
        # the unit cost scale that the turret gate exists to protect.  So the
        # condition is a worker that has already paid for itself -- a completed
        # lane -- rather than a clock, and the role restriction goes: a
        # Cartographer with a finished lane is as able to walk as a Vanguard.
        if (
            self.route is not None
            or ct.get_current_round() < LANE_CUT_ROUND
            or not (self.completed_routes or self.role == PERSONA_VANGUARD)
        ):
            return None
        if threatened and not self._far_from_home(pos):
            return None
        round_number = ct.get_current_round()
        walled = [self._position(w) for w in self.walled_sites]
        best: tuple[int, Position] | None = None
        for lane in self._enemy_lanes(round_number):
            if any(
                manhattan(w, self._position(tile_id)) <= 1
                for tile_id in lane
                for w in walled
            ):
                continue
            for tile_id in lane:
                target = self._position(tile_id)
                if self._near_our_core(target, 8):
                    continue
                distance = manhattan(pos, target)
                if distance > self._board_distance(LANE_WALK_LIMIT_RATIO):
                    continue
                if best is None or distance < best[0]:
                    best = (distance, target)
        if best is None:
            return None
        return self._ore_approach_goal(pos, best[1])

    def _seal_goal(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> Position | None:
        """Walk to a gap we have already cut and seal it with a Barrier.

        This is the highest-value use of an idle worker in the game, measured
        over 70 ladder games: of the enemy transports we cut and left bare they
        rebuilt 40.1%, and of the ones we walled they rebuilt 5.7%.  Sealing is
        worth about seven times the cut that created it, for 3 titanium and no
        unit -- and once sealed they must either clear a 30-hit-point wall or
        re-route the whole lane, neither of which is one turn's work.

        Only 19% of our cuts were being sealed, because walling could fire only
        when a worker already happened to stand beside the tile.  Our turrets
        make most of the cuts and they make them far from anybody, so the tiles
        worth sealing were exactly the ones nobody was standing next to.
        """

        if not self.cut_sites:
            return None
        # A worker carrying a route used to ignore cuts entirely, which meant
        # the busiest workers -- the ones actually out among their lanes --
        # never sealed anything.  Let them take a two-tile detour instead: the
        # wall costs one turn and 3 titanium, the lane resumes immediately, and
        # a bare gap they relay is worth nothing at all.  Anything further than
        # that still waits for a worker with no route.
        walk_limit = (
            self._board_distance(SEAL_WALK_LIMIT_RATIO)
            if self.route is None
            else ROUTED_SEAL_DETOUR
        )
        if threatened and not self._far_from_home(pos):
            return None
        if (
            ct.get_global_resources()
            < ct.get_barrier_cost()
            + SUPPLY_WALL_RESERVE_CONVEYORS * ct.get_conveyor_cost()
        ):
            return None
        round_number = ct.get_current_round()
        best: tuple[int, Position] | None = None
        for tile_id, cut_round in self.cut_sites.items():
            if round_number - cut_round > SUPPLY_WALL_MEMORY:
                continue
            if tile_id in self.walled_sites:
                continue
            target = self._position(tile_id)
            if self._near_our_core(target, 8):
                continue
            distance = manhattan(pos, target)
            if distance > walk_limit:
                continue
            if best is None or distance < best[0]:
                best = (distance, target)
        if best is None:
            return None
        # Stand beside the gap, never on it: ``_try_immediate_seal`` scans the
        # worker's four neighbours, so arriving on the tile makes it invisible.
        return self._ore_approach_goal(pos, best[1])

    def _denial_goal(
        self, ct: Controller, pos: Position, phase: int, threatened: bool
    ) -> Position | None:
        """Walk to a deposit on their side of the board and wall it shut.

        This is the attack the ranked leaders actually run against us, and the
        replays are unambiguous about it: they place a median nineteen Barriers
        a game, sited twenty tiles from their own Core and seven from ours,
        with only nine percent adjacent to their own conveyors.  They are not
        screening their lanes -- they are permanently deleting our deposits.

        It is also the cheapest attack in the game.  A Barrier costs three
        titanium, is a building and so pays nothing to the unit cost-scaling
        law, and can be placed directly on ore.  Once there, the deposit is
        gone for the rest of the match: no repair, no rebuild, no counterplay
        short of destroying the wall.  Compare a Builder raid, which spends ten
        turns of mining to remove one conveyor they can relay in one.
        """

        if self.route is not None or self.enemy_core is None:
            return None
        # Deliberately open to every role, not just the Vanguard.  The audit in
        # ``automation/fire_audit.py`` showed ``_next_scout_goal`` returning a
        # destination 4185 times across eight games -- roughly five hundred
        # worker-turns a game spent walking to symmetry waypoints with nothing
        # to do on arrival -- while ``_denial_goal`` fired fourteen times in
        # total, because the Vanguard's siege staging returned before denial
        # was ever reached.  Walking to delete one of their deposits is a
        # strictly better use of those same turns than walking to look around.
        if threatened and not self._far_from_home(pos):
            return None
        if (
            ct.get_global_resources()
            < ct.get_barrier_cost()
            + SUPPLY_WALL_RESERVE_CONVEYORS * ct.get_conveyor_cost()
        ):
            return None
        best: tuple[int, Position] | None = None
        for tile_id in self.known_ores:
            if tile_id in self.walled_sites:
                continue
            target = self._position(tile_id)
            # ``_ore_is_safe`` is the income predicate: deposits it accepts are
            # ours to mine.  Its complement is precisely the set worth denying.
            if self._ore_is_safe(target):
                continue
            distance = manhattan(pos, target)
            # Denial must stay cheap.  Walking twenty tiles to place a three
            # titanium wall is a worse trade than the mining those turns would
            # have produced -- lifting this cap cost a measured 3695 -> 2855
            # titanium a game.  A nearby deposit is worth deleting; a distant
            # one is not.
            if distance > self._board_distance(DENIAL_WALK_LIMIT_RATIO):
                continue
            if best is None or distance < best[0]:
                best = (distance, target)
        if best is None:
            return None
        # Stand *beside* the deposit, never on it.  ``_try_immediate_seal`` scans
        # the four neighbours of the worker's tile, so a worker standing on the
        # ore can never see it and the barrier is never placed -- the same
        # shape of defect as the raid/wall ordering bug.
        return self._ore_approach_goal(pos, best[1])

    def _stale_route_goal(self, ct: Controller, pos: Position) -> Position | None:
        """Walk a completed lane that nobody has looked at for a long time.

        The existing repair path only ever inspects tiles already in vision, so
        a link shot behind the worker's back stayed broken permanently.  That
        is measurable: in ranked games our income fell below the 2.5/turn
        passive trickle from turn 100 while three harvesters and fifteen
        conveyors were still standing -- alive, but disconnected.

        That patrol was written over ``completed_routes`` alone, and this is the
        I62 fix.  ``_retire_watched_route`` moves a lane that is being shot
        **out of** ``completed_routes`` and into ``repair_routes``, so the
        instant a lane is cut -- which is the one moment it needs a worker to
        walk it -- it stopped being patrolled, permanently.  ``_try_watch_route``
        does read both lists, but it only repairs tiles *already in vision*, and
        this goal is what puts them in vision.  Measured over 160 real games at
        I60: in a lost game we hold three harvesters and fifteen conveyors with
        **zero connected**, earning the 2.50/turn passive drip exactly, and
        conveyor losses are *lower* in losses than in wins.  The lanes are built
        and severed, not destroyed and not unaffordable.

        Retired lanes are walked on the same staleness rule, with one guard:
        never before their suspension expires.  ``_retire_watched_route``
        deliberately parks the deposit in ``abandoned_ores`` for
        ``ROUTE_SUSPEND_ROUNDS`` so we stop feeding conveyors into a live firing
        line; honouring that window is what keeps this from marching a worker
        into the ray that cut the lane in the first place.  Once it expires the
        turret may be dead, out of ammunition or rotated away, which is exactly
        the moment the retirement comment says to try again.
        """

        if not self.completed_routes and not self.repair_routes:
            return None
        round_number = ct.get_current_round()
        # The Courier is the line-walker.  It has no deposit of its own to
        # defend and its idle turns were going into ``_next_scout_goal``, which
        # returned a symmetry waypoint 438 times a game -- pure pacing.  Giving
        # it a much shorter staleness threshold converts those turns into
        # continuous lane inspection, which is how the ranked leaders keep 90%
        # of their cuts rebuilt within a single turn.
        threshold = (
            COURIER_PATROL_ROUNDS
            if self.role == PERSONA_COURIER
            else ROUTE_STALE_ROUNDS
        )
        oldest_round = round_number
        oldest: list[int] | None = None
        # Same slot numbering as ``_try_watch_route``: completed lanes first,
        # then the retired ones, so ``route_seen_round`` means the same thing in
        # both places and an inspection recorded there is read back here.
        completed_count = len(self.completed_routes)
        for index, route in enumerate(self.completed_routes + self.repair_routes):
            if not route:
                continue
            # A retired lane keeps its deposit in ``abandoned_ores`` until the
            # suspension expires.  Walking it before then is walking into the
            # ray that retired it.
            if (
                index >= completed_count
                and self.abandoned_ores.get(route[0], -1) >= round_number
            ):
                continue
            seen = self.route_seen_round.get(index, -(10**9))
            if round_number - seen < threshold:
                continue
            if seen < oldest_round:
                oldest_round = seen
                oldest = route
        if oldest is None:
            return None
        # Aim at the far end of the lane, so walking there sweeps every link
        # through vision on the way rather than only the tile itself.
        return self._position(oldest[0])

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
            if entity_type == EntityType.CORE and not self._is_core_medic(ct, pos):
                # Core treatment always has one elected medic.  Applying the
                # election only after a delayed alarm allowed several nearby
                # Builders to spend the opening bank on duplicate top-ups
                # before a counter-platform could be placed.
                continue
            missing_hp = ct.get_max_hp(building_id) - ct.get_hp(building_id)
            score = priority.get(entity_type, 0) + missing_hp
            if not urgent and self.role != PERSONA_WARDEN and entity_type in (
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.BARRIER,
            ):
                continue
            # One Gunner hit is seven damage while one Builder repair is
            # four.  Requiring a full repair increment leaves a small chip
            # rather than sending a second same-turn Builder to spend an
            # action (and titanium) on a three-HP top-up.
            threshold = 4
            if missing_hp >= threshold and score > best_score:
                best_score = score
                best_pos = target
        if best_pos is not None:
            ct.heal(best_pos)
            return True
        return False

    def _core_medic_goal(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> Position | None:
        """Send the three elected medics to a wounded Core.

        ``_is_core_medic`` elects up to three healers but only from Builders
        *already* orthogonally adjacent to the Core, and nothing ever sent one
        there -- so the rule silently degraded to "whoever happens to be
        standing next to the Core heals it".  Across 25 ranked games our Core
        took 1889 damage ticks and received 205 heals, with no healing at all in
        13 of them.  This is the missing half: walk the medics in.
        """

        if (
            not threatened
            or self.core_pos is None
            or self.route is not None
            or self.role not in (PERSONA_WARDEN, PERSONA_COURIER, PERSONA_MINER)
        ):
            return None
        nearest = min(
            core_tiles(self.core_pos), key=lambda tile: manhattan(pos, tile)
        )
        distance = manhattan(pos, nearest)
        if distance <= 1 or distance > self._board_distance(MEDIC_RECALL_RANGE_RATIO):
            return None
        return nearest

    def _is_core_medic(self, ct: Controller, pos: Position) -> bool:
        """Elect one current-vision Builder to own urgent Core repairs."""

        if self.core_pos is None:
            return False
        own_team = ct.get_team()
        own_id = ct.get_id()
        candidates: list[tuple[int, int, int]] = [
            (self._oriented_position_key(pos), own_id, own_id)
        ]
        for entity_id in ct.get_nearby_entities():
            if entity_id == own_id or ct.get_team(entity_id) != own_team:
                continue
            if ct.get_entity_type(entity_id) != EntityType.BUILDER_BOT:
                continue
            other_pos = ct.get_position(entity_id)
            if min(
                manhattan(other_pos, core_tile) for core_tile in core_tiles(self.core_pos)
            ) != 1:
                continue
            candidates.append(
                (
                    self._oriented_position_key(other_pos),
                    entity_id,
                    entity_id,
                )
            )
        # A heal restores 4 HP for 1 titanium, while a Core under fire loses a
        # measured 4.8 HP per turn (45 benchmark games; median first damage
        # turn 75, dead 104 turns later).  Electing a single medic therefore
        # loses the race by 0.8 HP/turn, which is exactly the slow grind that
        # kills us -- in the Kings College Munich set we out-collected them
        # 8540-5620 and still bled out at 1.3 HP/turn over four hundred turns.
        # Three electors win it by 7.2.  Healing only fires when something
        # adjacent is actually damaged, so this costs nothing in quiet games:
        # measured 76-74 against the one-medic build over 150 paired games.
        ranked = sorted(candidates)[:3]
        return any(item[2] == own_id for item in ranked)

    def _counter_site_backoff_live(self, tile_id: int, round_number: int) -> bool:
        return self.failed_counter_sites.get(tile_id, -1) >= round_number

    def _refresh_counter_site_memory(self, ct: Controller) -> None:
        """Black-list a locally witnessed, immediately lost platform.

        This is intentionally local rather than another contested Store
        write.  A Builder only learns a failure it can currently verify, so
        moving combat can still reuse a square after the short cooldown.
        """

        round_number = ct.get_current_round()
        for tile_id, until in tuple(self.failed_counter_sites.items()):
            if until < round_number:
                del self.failed_counter_sites[tile_id]
        if self.visible_round != round_number:
            return
        own_team = ct.get_team()
        for tile_id, built_round in tuple(self.counter_site_watch.items()):
            if round_number <= built_round or tile_id not in self.visible_ids:
                continue
            site = self._position(tile_id)
            try:
                building_id = ct.get_tile_building_id(site)
                still_live = (
                    building_id is not None
                    and ct.get_team(building_id) == own_team
                    and ct.get_entity_type(building_id)
                    in (EntityType.GUNNER, EntityType.SENTINEL)
                )
            except Exception:
                still_live = True
            if still_live:
                # A platform that survives several turns has demonstrated a
                # useful exchange.  Do not treat a much later combat death as
                # proof that this square is intrinsically bad.
                if round_number - built_round >= 8:
                    del self.counter_site_watch[tile_id]
            else:
                if round_number - built_round <= 12:
                    self.failed_counter_sites[tile_id] = (
                        round_number + COUNTER_SITE_BACKOFF
                    )
                del self.counter_site_watch[tile_id]

    def _remember_counter_site(self, site: Position, round_number: int) -> None:
        self.counter_site_watch[self._tile_id(site)] = round_number

    def _enemy_current_ray_damage(self, ct: Controller, site: Position) -> int:
        """Return current artillery damage a newly built site would receive.

        ``can_fire_from`` requires the prospective site to be occupied, so it
        cannot answer whether a *new* Gunner would be exposed.  The raw ray
        predicate supplies that geometry; for ordinary Gunners, remembered
        walls and a presently occupied nearer blocker make the square safe.
        Sentinels intentionally remain conservative because their piercing
        ray does not gain that protection.
        """

        if self.visible_round != ct.get_current_round():
            return 0
        damage = 0
        for enemy_pos, enemy_id, enemy_type in self.local_enemies:
            if enemy_type not in (EntityType.GUNNER, EntityType.SENTINEL):
                continue
            try:
                facing = ct.get_direction(enemy_id)
                if (
                    facing == Direction.CENTRE
                    or site
                    not in ct.get_attackable_tiles_from(
                        enemy_pos, facing, enemy_type
                    )
                ):
                    continue
            except Exception:
                continue
            if enemy_type == EntityType.SENTINEL:
                damage += 18
                continue

            dx = site.x - enemy_pos.x
            dy = site.y - enemy_pos.y
            step_x = 0 if dx == 0 else (1 if dx > 0 else -1)
            step_y = 0 if dy == 0 else (1 if dy > 0 else -1)
            cursor = Position(enemy_pos.x + step_x, enemy_pos.y + step_y)
            blocked = False
            while cursor != site:
                if not self._in_bounds(cursor):
                    blocked = True
                    break
                tile_id = self._tile_id(cursor)
                if self.terrain is not None and self.terrain[tile_id] == 2:
                    blocked = True
                    break
                try:
                    if (
                        ct.get_tile_building_id(cursor) is not None
                        or ct.get_tile_builder_bot_id(cursor) is not None
                    ):
                        blocked = True
                        break
                except Exception:
                    # An unobservable intermediary is not sufficient proof
                    # of cover, so keep the candidate conservative.
                    pass
                cursor = Position(cursor.x + step_x, cursor.y + step_y)
            if not blocked:
                damage += 7
        return damage

    def _enemy_current_ray_covers(self, ct: Controller, site: Position) -> bool:
        """Whether a visible artillery unit is already aimed through ``site``."""

        return self._enemy_current_ray_damage(ct, site) > 0

    def _counter_site_risk(self, ct: Controller, site: Position) -> tuple[int, bool]:
        """Return a relative risk and whether a platform has local support."""

        round_number = ct.get_current_round()
        tile_id = self._tile_id(site)
        if self._counter_site_backoff_live(tile_id, round_number):
            return 10_000, False
        incoming = self._enemy_current_ray_damage(ct, site)
        own_team = ct.get_team()
        supporting_builders = 1  # The constructing Builder remains adjacent.
        for entity_id in ct.get_nearby_entities():
            if entity_id == ct.get_id() or ct.get_team(entity_id) != own_team:
                continue
            entity_type = ct.get_entity_type(entity_id)
            other_pos = ct.get_position(entity_id)
            if entity_type == EntityType.BUILDER_BOT and manhattan(other_pos, site) == 1:
                supporting_builders += 1
        for enemy_pos, _, enemy_type in self.local_enemies:
            if enemy_type == EntityType.BUILDER_BOT and manhattan(enemy_pos, site) == 1:
                incoming += 2
        # A Builder restores four HP.  A site is durable only when the local
        # repair team can match the currently visible ray; this distinguishes
        # a 7-damage Gunner from an 18-damage Sentinel instead of treating
        # either exposure as the same small penalty.
        return incoming, incoming == 0 or 4 * supporting_builders >= incoming

    def _select_platform_site(
        self,
        ct: Controller,
        pos: Position,
        target: Position,
        turret_type: EntityType,
        allow_exposed: bool = False,
    ) -> tuple[Position, Direction] | None:
        """Choose the safest exact legal firing square for one target."""

        self._refresh_counter_site_memory(ct)
        candidates: list[tuple[int, int, int, Position, Direction]] = []
        for move_direction in CARDINALS:
            site = pos.add(move_direction)
            if not self._in_bounds(site):
                continue
            if self._near_our_core(site, 3) and self._would_choke_core(site):
                continue
            facing = site.direction_to(target)
            if facing == Direction.CENTRE:
                continue
            if turret_type == EntityType.GUNNER:
                can_build = ct.can_build_gunner(site, facing)
            else:
                can_build = ct.can_build_sentinel(site, facing)
            if not can_build or not ct.can_fire_from(site, facing, turret_type, target):
                continue
            risk, supported = self._counter_site_risk(ct, site)
            if risk >= 10_000 or (not supported and not allow_exposed):
                continue
            candidates.append(
                (
                    0 if supported else 1,
                    risk,
                    self._oriented_position_key(site),
                    site,
                    facing,
                )
            )
        if not candidates:
            return None
        _, _, _, site, facing = min(candidates)
        return site, facing

    def _can_stage_counter_from(
        self, ct: Controller, builder_pos: Position, target: Position
    ) -> bool:
        """Whether a visible Builder has an unoccupied geometric counter site."""

        for move_direction in CARDINALS:
            site = builder_pos.add(move_direction)
            if not self._in_bounds(site):
                continue
            tile_id = self._tile_id(site)
            if (
                (self.terrain is not None and self.terrain[tile_id] == 2)
                or tile_id in self.hard_blocks
            ):
                continue
            try:
                if (
                    ct.get_tile_building_id(site) is not None
                    or ct.get_tile_builder_bot_id(site) is not None
                ):
                    continue
            except Exception:
                # Unknown occupancy cannot prove a viable build site for a
                # different Builder, so leave it out of the local election.
                continue
            if self._near_our_core(site, 3) and self._would_choke_core(site):
                continue
            facing = site.direction_to(target)
            if facing == Direction.CENTRE:
                continue
            try:
                if ct.can_fire_from(site, facing, EntityType.GUNNER, target):
                    return True
                if ct.can_fire_from(site, facing, EntityType.SENTINEL, target):
                    return True
            except Exception:
                continue
        return False

    def _is_counter_platform_owner(
        self, ct: Controller, pos: Position, target: Position
    ) -> bool:
        """Elect one *viable* Builder before Store writes become visible."""

        own_team = ct.get_team()
        own_id = ct.get_id()
        candidates: list[tuple[int, int, int]] = []
        if self._can_stage_counter_from(ct, pos, target):
            candidates.append(
                (manhattan(pos, target), self._oriented_position_key(pos), own_id)
            )
        for entity_id in ct.get_nearby_entities():
            if entity_id == own_id or ct.get_team(entity_id) != own_team:
                continue
            if ct.get_entity_type(entity_id) != EntityType.BUILDER_BOT:
                continue
            other_pos = ct.get_position(entity_id)
            if not self._can_stage_counter_from(ct, other_pos, target):
                continue
            candidates.append(
                (
                    manhattan(other_pos, target),
                    self._oriented_position_key(other_pos),
                    entity_id,
                )
            )
        return bool(candidates) and min(candidates)[2] == own_id

    def _try_sentinel_platform(
        self,
        ct: Controller,
        pos: Position,
        targets: tuple[Position, ...],
        reserve: int = 12,
        allow_exposed: bool = False,
    ) -> bool:
        """Build a viable Sentinel only if its actual ray can hit a target."""

        cost = ct.get_sentinel_cost()
        if ct.get_global_resources() < cost + reserve:
            return False

        for target in targets:
            choice = self._select_platform_site(
                ct,
                pos,
                target,
                EntityType.SENTINEL,
                allow_exposed=allow_exposed,
            )
            if choice is None:
                continue
            if not self._may_build_turret(
                ct, ct.get_sentinel_cost(), choice[0]
            ):
                return False
            site, facing = choice
            ct.build_sentinel(site, facing)
            self._remember_counter_site(site, ct.get_current_round())
            # The Core sees this buffered request next turn and buys enough
            # ammunition for the platform to fire immediately.
            ct.write_store(SLOT_AMMO_REQUEST, ct.get_current_round() + 12)
            return True
        return False

    def _protected_asset_targets(
        self, ct: Controller
    ) -> list[tuple[int, Position]]:
        """Return currently meaningful friendly targets in response order.

        A turret that can merely reach the Core is not necessarily firing it:
        a closer conveyor may be the actual first Gunner target.  Keep the
        current Core footprint plus *visible, verified* route assets so a
        response is based on an exact live ray rather than distance or a
        symmetry assumption.
        """

        targets: list[tuple[int, Position]] = []
        seen: set[int] = set()
        if self.core_pos is not None:
            for target in core_tiles(self.core_pos):
                tile_id = self._tile_id(target)
                seen.add(tile_id)
                targets.append((PRIORITY_OWN_CORE, target))

        own_team = ct.get_team()
        route_groups: list[tuple[int, list[int]]] = []
        if self.route is not None:
            route_groups.append((260, self.route))
        route_groups.extend((220, route) for route in self.completed_routes)
        route_groups.extend((180, route) for route in self.repair_routes)
        for base_priority, route in route_groups:
            for index, tile_id in enumerate(route):
                if tile_id in seen or tile_id not in self.visible_ids:
                    continue
                target = self._position(tile_id)
                try:
                    building_id = ct.get_tile_building_id(target)
                    expected = (
                        EntityType.HARVESTER
                        if index == 0
                        else EntityType.CONVEYOR
                    )
                    valid = (
                        building_id is not None
                        and ct.get_team(building_id) == own_team
                        and ct.get_entity_type(building_id) == expected
                    )
                except Exception:
                    valid = False
                if valid:
                    seen.add(tile_id)
                    # The source is the only irrecoverable tile in a route;
                    # protect it slightly ahead of a later conveyor segment.
                    targets.append((base_priority - min(index, 18), target))

        targets.sort(
            key=lambda item: (-item[0], self._oriented_position_key(item[1]))
        )
        return targets

    def _enemy_hits_target(
        self,
        ct: Controller,
        enemy_pos: Position,
        enemy_id: int,
        enemy_type: EntityType,
        target: Position,
        direction: Direction | None = None,
    ) -> bool:
        """Whether a visible artillery unit is facing an exact live target."""

        if enemy_type not in (EntityType.GUNNER, EntityType.SENTINEL):
            return False
        try:
            if direction is None:
                direction = ct.get_direction(enemy_id)
            return direction != Direction.CENTRE and ct.can_fire_from(
                enemy_pos, direction, enemy_type, target
            )
        except Exception:
            # A unit can disappear between a visibility snapshot and this
            # query.  Treat that as no current firing proof, never as a
            # reason to discard the Builder's entire turn.
            return False

    def _live_asset_shooters(
        self, ct: Controller
    ) -> list[tuple[int, Position, int, EntityType, Position]]:
        """Find artillery that currently has a ray into our Core or route."""

        targets = self._protected_asset_targets(ct)
        if not targets:
            return []
        shooters: list[tuple[int, Position, int, EntityType, Position]] = []
        for enemy_pos, enemy_id, enemy_type in self.local_enemies:
            if enemy_type not in (EntityType.GUNNER, EntityType.SENTINEL):
                continue
            try:
                direction = ct.get_direction(enemy_id)
            except Exception:
                continue
            if direction == Direction.CENTRE:
                continue
            aligned = [
                (priority, target)
                for priority, target in targets
                if enemy_pos.direction_to(target) == direction
            ]
            # A Gunner can only select the first occupied target on its ray,
            # so testing it nearest-first both reflects the engine and caps
            # expensive hypothetical-ray calls on long conveyor paths.  A
            # Sentinel pierces the intervening line, where asset priority is
            # the useful choice instead.
            if enemy_type == EntityType.GUNNER:
                aligned.sort(
                    key=lambda item: (
                        manhattan(enemy_pos, item[1]),
                        -item[0],
                    )
                )
            else:
                aligned.sort(key=lambda item: -item[0])
            for priority, target in aligned[:12]:
                if self._enemy_hits_target(
                    ct, enemy_pos, enemy_id, enemy_type, target, direction
                ):
                    shooters.append(
                        (priority, enemy_pos, enemy_id, enemy_type, target)
                    )
                    break
        shooters.sort(
            key=lambda item: (
                -item[0],
                self._oriented_position_key(item[1]),
                item[2],
            )
        )
        return shooters

    def _try_active_shooter_response(self, ct: Controller, pos: Position) -> bool:
        """Build the cheapest exact counter to artillery firing a real asset.

        This deliberately runs before broad proximity heuristics.  It never
        answers a merely nearby turret: the candidate must be facing a ray
        that the engine says hits our Core, Harvester, or conveyor *now*.
        A Gunner is cheapest and fastest when it has a return ray; Sentinel
        is the geometry/piercing fallback when no such Gunner site exists.
        """

        round_number = ct.get_current_round()
        # The normal observer intentionally scans quiet Builders only every
        # few rounds.  Do not treat a cached enemy coordinate as a current
        # turret position: a false exact ray is worse than deferring to the
        # generic emergency paths until fresh vision arrives.
        if (
            ct.get_action_cooldown() != 0
            or not self.local_enemies
            or self.visible_round != round_number
        ):
            return False
        if ct.read_store(SLOT_DEFENCE_LOCK) >= round_number:
            return False
        shooters = self._live_asset_shooters(ct)
        if not shooters:
            return False
        target_priority, enemy_pos, _, enemy_type, _ = shooters[0]
        if not self._is_counter_platform_owner(ct, pos, enemy_pos):
            return False
        resources = ct.get_global_resources()
        # A route-only contact before any completed lane gets one measured
        # counter commitment, then the shared lease returns the team to
        # connecting income.  Repeatedly buying Gunners for every exposed
        # first conveyor is exactly the compact-board collapse this response
        # is meant to avoid.  A Core ray keeps the shorter retry window.
        defence_lock_round = round_number + (
            12 if target_priority < PRIORITY_OWN_CORE and not self.completed_routes else 6
        )

        # Keep four titanium beyond the build where possible: the Core can
        # translate it into one Gunner shot on the following turn.  A live
        # exact counter is allowed to spend the opening reserve; preserving a
        # route is no help if the Core or its source is already being shot.
        if resources >= ct.get_gunner_cost() + 4:
            choice = self._select_platform_site(
                ct,
                pos,
                enemy_pos,
                EntityType.GUNNER,
                allow_exposed=target_priority >= PRIORITY_OWN_CORE,
            )
            # A live ray on a real asset is the one case the economic gate
            # yields to: the alternative to answering it is losing the asset.
            if choice is not None and (
                self._turret_emergency(ct)
                or self._may_build_turret(ct, ct.get_gunner_cost(), choice[0])
            ):
                site, facing = choice
                ct.build_gunner(site, facing)
                self._remember_counter_site(site, round_number)
                # One proven counter lane needs time to receive ammo and
                # trade its first shots.  The pre-income route case is
                # deliberately longer (see defence_lock_round above).
                ct.write_store(SLOT_DEFENCE_LOCK, defence_lock_round)
                ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                return True

        if (
            # A Sentinel is not a route-repair substitute.  Keep this costly
            # fallback for a live Core ray, a mature income lane, or a
            # piercing Sentinel that a Gunner cannot answer safely.
            (target_priority >= PRIORITY_OWN_CORE or self.completed_routes or enemy_type == EntityType.SENTINEL)
            and
            resources >= ct.get_sentinel_cost() + 4
            and self._try_sentinel_platform(
                ct,
                pos,
                (enemy_pos,),
                reserve=4,
                allow_exposed=target_priority >= PRIORITY_OWN_CORE,
            )
        ):
            ct.write_store(SLOT_DEFENCE_LOCK, defence_lock_round)
            return True
        return False

    def _core_ring_armour_count(self, ct: Controller) -> int:
        """Our Barriers already standing on the Core's ring, from live vision."""

        if self.core_pos is None:
            return 0
        own_team = ct.get_team()
        seen = 0
        for tile in self._spawn_ring(self.core_pos):
            try:
                building_id = ct.get_tile_building_id(tile)
                if (
                    building_id is not None
                    and ct.get_team(building_id) == own_team
                    and ct.get_entity_type(building_id) == EntityType.BARRIER
                ):
                    seen += 1
            except Exception:
                continue
        return seen

    def _try_core_armour(self, ct: Controller, pos: Position) -> bool:
        """Armour alternating Core-ring squares instead of repairing.

        This is the Core-survival rebuild, and it is an *exchange rate* change
        rather than a new capability.  Measured over 275 ranked games from
        replay HP deltas, our Core takes **1128 damage a game and we repair
        736 of it across 184 repair actions** -- more repair than any opponent
        manages, in 88% of games, and still not enough, because a repair
        restores **4 HP**.  A Barrier costs 3 base, has **30 HP**, and a Gunner
        must chew all of it at 7 damage a shot before its ray reaches the Core
        again.  The same Builder action, from the same square, buys about
        **thirty** points of absorbed damage instead of four, and denies the
        square as a point-blank platform at the same time.

        **It is a lattice, not a wall, and that distinction is the whole
        change.**  The first version of this armoured every ring square it
        could reach and was catastrophic: six losses from six, game length
        halved, and *zero titanium collected* on two maps, because Builders
        cannot cross the Core and the ring is the only ingress our lanes have
        (ENGINE_FACTS).  Battlecode's postmortems describe the same failure and
        the same fix -- solid walls "immobilize your own units and prevent
        economy development", while a checkerboard lattice holds ground and
        keeps the interior mobile -- and Mindustry's defensive doctrine is to
        leave a deliberate gap rather than seal a perimeter.

        So: only squares of one parity, so no two armoured squares are ever
        orthogonally adjacent and a corridor always survives between them; at
        most ``CORE_ARMOUR_MAX`` of the twelve; never before the opening lane
        is up; and only while the Core is genuinely under threat.
        """

        if self.core_pos is None or ct.get_action_cooldown() != 0:
            return False
        round_number = ct.get_current_round()
        if round_number < CORE_ARMOUR_ROUND:
            return False
        if ct.read_store(SLOT_THREAT) < round_number:
            return False
        if ct.get_global_resources() < ct.get_barrier_cost() + CORE_ARMOUR_RESERVE:
            return False
        if self.core_armour_spent >= CORE_ARMOUR_BUDGET:
            return False
        if self._core_ring_armour_count(ct) >= CORE_ARMOUR_MAX:
            return False
        ring = {self._tile_id(tile) for tile in self._spawn_ring(self.core_pos)}
        # One fixed parity, anchored to the Core so every Builder picks the
        # same lattice without needing to agree through the Store.
        parity = (self.core_pos.x + self.core_pos.y) % 2
        home = core_tiles(self.core_pos)
        best: tuple[int, int, Position] | None = None
        for direction in CARDINALS:
            site = pos.add(direction)
            if not self._in_bounds(site):
                continue
            if (site.x + site.y) % 2 != parity:
                continue
            tile_id = self._tile_id(site)
            if tile_id not in ring:
                continue
            if self._would_choke_core(site):
                continue
            try:
                if not ct.can_build_barrier(site):
                    continue
            except Exception:
                continue
            candidate = (
                min(manhattan(site, tile) for tile in home),
                self._oriented_position_key(site),
                site,
            )
            if best is None or candidate[:2] < best[:2]:
                best = candidate
        if best is None:
            return False
        ct.build_barrier(best[2])
        self.core_armour_spent += 1
        return True

    def _try_emergency_defence(self, ct: Controller, pos: Position) -> bool:
        """Stabilise Core HP, then counter a live threat from nearby cover."""

        if not self._near_our_core(pos, 5):
            return False
        # Armour before repair: both cost this Builder the same single action,
        # and the Barrier absorbs about thirty damage where the repair restores
        # four.  Repair still runs whenever the lattice is full or unbuildable.
        if self._try_core_armour(ct, pos):
            return True
        # _try_active_shooter_response has already had first claim on any
        # verified artillery ray.  If it could not build an exact counter,
        # restoring the actual Core damage is more reliable than buying a
        # broad proximity Gunner: one adjacent Builder can sustain repair
        # while the rest continue completing the first income lane.
        if self._try_heal_priority(ct, pos, urgent=True):
            return True
        # A Barrier buys a single short interruption; a validated Gunner can
        # remove the attacker and keep protecting the route.  Building the
        # barrier first created a loop where every available action repaired
        # the same screen while no unit ever established counterfire.
        if self._try_local_defense(ct, pos, threatened=True):
            return True
        return False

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

    # ``_try_defensive_screen`` was removed here.  Over two versions and more
    # than forty ranked games it was called 24,183 times and placed a Barrier
    # zero times: its guard required a fresh scan round, no defence lock, no
    # screen cooldown, an exact Gunner ray on a Core tile and local counter
    # ownership, all at once.  That is the defect class ``fire_audit`` exists
    # to name -- reachable, correct, and dead.  Its job is covered twice over
    # by ``_try_local_defense`` (98 fires) and ``_try_emergency_defence``
    # (4,771), both of which answer the same ray with a turret rather than a
    # wall, so nothing is lost and every turn gets 24,000 fewer guard
    # evaluations against the time limit.

    def _try_local_defense(
        self, ct: Controller, pos: Position, threatened: bool
    ) -> bool:
        if (
            self.core_pos is None
            or self.visible_round != ct.get_current_round()
        ):
            return False
        live_shooters = self._live_asset_shooters(ct)
        if live_shooters and not self._is_counter_platform_owner(
            ct, pos, live_shooters[0][1]
        ):
            # The exact shooter responder is elected before this broader
            # proximity path.  Without the same election, a Warden can buy a
            # second Gunner from the identical start-of-turn snapshot.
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
        if (
            round_number < 32
            and not self._is_opening_response_authority(nearest_pos)
        ):
            return False

        # A cheap rotatable Gunner is the first answer to a nearby contact.
        # It can fire next turn from a just-in-time ammo request and keeps
        # working if a raider changes lane.  This includes an observed
        # Sentinel: try the fast exact counter-lane before paying the
        # Sentinel premium.  A Sentinel remains the wall-piercing/range
        # fallback only when that Gunner lane is impossible.
        if (
            (
                threatened
                or nearest_type
                in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.LAUNCHER)
            )
            and ct.get_global_resources() >= ct.get_gunner_cost() + 12
        ):
            choice = self._select_platform_site(
                ct,
                pos,
                nearest_pos,
                EntityType.GUNNER,
                allow_exposed=threatened,
            )
            if choice is not None and (
                threatened
                or self._may_build_turret(ct, ct.get_gunner_cost(), choice[0])
            ):
                site, facing = choice
                ct.build_gunner(site, facing)
                self._remember_counter_site(site, round_number)
                # A live contact may need a second Gunner next round; do not
                # use the old multi-turn defensive freeze.
                ct.write_store(SLOT_DEFENCE_LOCK, round_number)
                ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                return True

        # Generic proximity is intentionally not enough to buy a Sentinel
        # against an ordinary Gunner.  The exact-live-ray path above handles
        # the geometric fallback when it is genuinely necessary; keeping this
        # broad heuristic Sentinel-only avoids turning every short opening
        # contact into a 30-titanium defensive overreaction.
        if nearest_type == EntityType.SENTINEL and self._try_sentinel_platform(
            ct, pos, (nearest_pos,), reserve=12, allow_exposed=threatened
        ):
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

        if (
            ct.get_action_cooldown() != 0
            or not self.local_enemies
            or self.visible_round != ct.get_current_round()
        ):
            return False
        live_shooters = self._live_asset_shooters(ct)
        if live_shooters and not self._is_counter_platform_owner(
            ct, pos, live_shooters[0][1]
        ):
            # A verified Core/route ray is more precise than this generic
            # raid heuristic and has already elected its one responder.
            return False
        round_number = ct.get_current_round()
        if ct.read_store(SLOT_DEFENCE_LOCK) >= round_number:
            return False
        # On the opening bank, nearby artillery alone is not enough to make
        # every scout buy a Gunner.  The route owner can already answer an
        # exact live ray through _try_active_shooter_response; this broader
        # screen waits for a real Core alarm or the normal pressure release.
        # That prevents a single early contact from consuming the capital for
        # three simultaneous defensive platforms on a narrow board.
        if (
            round_number < self._offence_release_round()
            and not threatened
        ):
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

        # The Store lease is delayed by one turn.  On the opening ring, make
        # the closest birth-tile owner handle a shared contact so five scouts
        # cannot all convert the same snapshot into redundant platforms.
        if (
            round_number < 32
            and not self._is_opening_response_authority(targets[0][1])
        ):
            return False

        route_reserve = max(
            ct.get_harvester_cost() + 2 * ct.get_conveyor_cost(),
            self._opening_route_reserve(ct) if round_number < OPENING_ROUTE_ROUNDS else 0,
        )
        resources = ct.get_global_resources()

        # A cheap, rotatable Gunner is the normal first contact response,
        # including a hostile Sentinel or Launcher.  It comes online much
        # sooner than a Sentinel and can keep tracking a moving Builder.
        if resources < ct.get_gunner_cost() + route_reserve:
            gun_targets: list[Position] = []
        else:
            gun_targets = [
                target
                for _, target, _, reachable in targets
                if reachable or threatened
            ]
        for target in gun_targets:
            choice = self._select_platform_site(
                ct,
                pos,
                target,
                EntityType.GUNNER,
                allow_exposed=threatened,
            )
            if choice is None:
                continue
            if not (
                threatened
                or self._may_build_turret(ct, ct.get_gunner_cost(), choice[0])
            ):
                return False
            site, facing = choice
            ct.build_gunner(site, facing)
            self._remember_counter_site(site, round_number)
            ct.write_store(SLOT_DEFENCE_LOCK, round_number)
            ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
            return True

        # A Sentinel is the deliberate fallback only for a visible piercing
        # Sentinel.  A normal Gunner that is out of one local firing line is
        # a movement/positioning problem, not a reason to buy a slower turret.
        artillery = tuple(
            target
            for _, target, enemy_type, _ in targets
            if enemy_type == EntityType.SENTINEL
        )
        if (
            artillery
            and resources >= ct.get_sentinel_cost() + route_reserve
            and self._try_sentinel_platform(
                ct,
                pos,
                artillery,
                reserve=route_reserve,
                allow_exposed=threatened,
            )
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
        offence_release = self._offence_release_round()
        if ct.read_store(SLOT_SIEGE_LOCK) >= round_number:
            return False
        # A direct-only caller is the single primary pressure worker and has
        # already supplied the opening/economy authority.  Before ordinary
        # release it may counter a presently visible artillery target, but
        # the target-class checks below still prohibit a delayed speculative
        # Core or economic raid.  Live artillery against our assets always
        # remains the higher-priority _try_active_shooter_response path.
        fast_opening_contact = direct_only and 4 <= round_number < 8
        early_direct_contact = direct_only and round_number < offence_release
        if round_number < offence_release and not early_direct_contact:
            return False
        if (
            round_number < offence_release
            and self.visible_round == round_number
            and self._live_asset_shooters(ct)
        ):
            return False
        if (
            fast_opening_contact
            and self.visible_round == round_number
            and any(
                enemy_type in (EntityType.GUNNER, EntityType.SENTINEL)
                for _, _, enemy_type in self.local_enemies
            )
        ):
            # A verified enemy platform in present vision turns the fast
            # opening into a defence-first situation.  The exact responder
            # above can still construct counterfire; this path must not add a
            # separate speculative Core Gunner in the same bank window.
            return False
        # One early platform is a useful probe.  Let its owner mine/scout for
        # the opening instead of turning each short map into a solo turret
        # factory before the income lanes are established.
        if (
            not direct_only
            and self.siege_site >= 0
            and round_number < offence_release
        ):
            return False
        targets = self._offensive_targets(direct_only)
        if not targets:
            return False
        resources = ct.get_global_resources()
        combat_reserve = (
            self._opening_route_reserve(ct) if round_number < OPENING_ROUTE_ROUNDS else 12
        )
        for _, target, entity_type in targets:
            # A non-Core target may have been destroyed or reclaimed since a
            # previous scan.  ``can_fire_from`` validates geometry and
            # occupancy, not hostility, so never buy a platform from a
            # remembered enemy tile unless current vision still confirms it.
            if entity_type != EntityType.CORE:
                target_id = self._tile_id(target)
                if target_id not in self.visible_ids:
                    continue
                try:
                    building_id = ct.get_tile_building_id(target)
                    if (
                        building_id is None
                        or ct.get_team(building_id) == ct.get_team()
                        or ct.get_entity_type(building_id) != entity_type
                    ):
                        continue
                except Exception:
                    continue
            # Before a team has had time to establish its opening economy, a
            # late Core shot is a predictable way to lose the income race.
            # Preserve only the genuinely fast round-4--7 contact play.  This
            # deliberately filters *only* Core targets: a currently observed
            # Gunner, Sentinel, or Launcher still receives an immediate
            # counter-platform response on any map geometry.
            if (
                round_number < offence_release
                and entity_type == EntityType.CORE
                and not 4 <= round_number < 8
            ):
                continue
            # The same opening discipline applies to a newly observed income
            # building.  A Gunner bought only to nick a fresh Harvester,
            # conveyor, splitter, or barrier loses the expansion race on open
            # and detour layouts alike.  This is intentionally not a blanket
            # no-combat rule: live Gunner, Sentinel, and Launcher targets are
            # still eligible for an immediate counter-platform.
            if (
                round_number < offence_release
                and entity_type
                in (
                    EntityType.HARVESTER,
                    EntityType.CONVEYOR,
                    EntityType.SPLITTER,
                    EntityType.BARRIER,
                )
                and not 4 <= round_number < 8
            ):
                continue
            # A single early Gunner on a proven row/column Core corridor can
            # immediately contest a short lane.  It is an exception to the
            # opening income reserve, not permission for a generic rush: the
            # Builder records its site and all later platforms retain the
            # normal reserve.
            gunner_reserve = combat_reserve
            if (
                round_number < OPENING_ROUTE_ROUNDS
                and entity_type == EntityType.CORE
                and self.siege_site < 0
                and self._cores_share_lane()
            ):
                gunner_reserve = 12
            # Against their Core specifically, a Sentinel is the better siege
            # weapon and the Gunner is close to useless.  A Sentinel deals 18 a
            # shot at range 5 and its ray *pierces* buildings, so they cannot
            # screen it; a Gunner deals 7 at range 3 and any single Barrier
            # blocks the lane outright (ENGINE_FACTS).  Their Core has 500 hit
            # points, which is 28 Sentinel shots against 72 Gunner shots.  A
            # Sentinel cannot rotate, but a Core cannot move, so the one real
            # drawback does not apply here.  This is the siege the strong teams
            # run against us.
            if (
                entity_type == EntityType.CORE
                and resources >= ct.get_sentinel_cost() + gunner_reserve
                and self._try_sentinel_platform(
                    ct,
                    pos,
                    (target,),
                    reserve=gunner_reserve,
                    allow_exposed=True,
                )
            ):
                self.siege_site = self._tile_id(pos)
                ct.write_store(
                    SLOT_SIEGE_LOCK, round_number + (6 if direct_only else 4)
                )
                return True
            # Gunners remain the default against everything else: fast, cheap,
            # and able to rotate from the first target to an exposed route.  A
            # first-legal square is often already in a hostile firing lane,
            # however, so choose only a viable exact platform.
            if resources >= ct.get_gunner_cost() + gunner_reserve:
                choice = self._select_platform_site(
                    ct,
                    pos,
                    target,
                    EntityType.GUNNER,
                )
                if choice is not None and self._may_build_turret(
                    ct, ct.get_gunner_cost(), choice[0]
                ):
                    site, facing = choice
                    ct.build_gunner(site, facing)
                    self._remember_counter_site(site, round_number)
                    self.siege_site = self._tile_id(site)
                    ct.write_store(
                        SLOT_SIEGE_LOCK,
                        round_number + (6 if direct_only else 4),
                    )
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True

            # Sentinels are worth their higher cost only where the cheaper
            # exact Gunner lane is unavailable and the target is
            # combat-critical.  They keep the intended wall-piercing /
            # long-lane role without replacing the normal pressure.
            if entity_type not in (
                EntityType.CORE,
                EntityType.SENTINEL,
                EntityType.GUNNER,
            ):
                continue
            # A newly observed Core should receive a cheap rotating Gunner
            # first.  On a diagonal contact it can be tempting to spend
            # Sentinel-scale capital immediately, but moving to a valid
            # Gunner site is both faster and far safer for the opening
            # economy.  Sentinels retain their piercing response role when
            # the directly observed target is one itself.
            if (
                direct_only
                and round_number < 80
                and entity_type != EntityType.SENTINEL
            ):
                continue
            if resources >= ct.get_sentinel_cost() + max(16, combat_reserve):
                choice = self._select_platform_site(
                    ct,
                    pos,
                    target,
                    EntityType.SENTINEL,
                )
                if choice is not None and self._may_build_turret(
                    ct, ct.get_sentinel_cost(), choice[0]
                ):
                    site, facing = choice
                    ct.build_sentinel(site, facing)
                    self._remember_counter_site(site, round_number)
                    self.siege_site = self._tile_id(site)
                    ct.write_store(SLOT_SIEGE_LOCK, round_number + 7)
                    ct.write_store(SLOT_AMMO_REQUEST, round_number + 12)
                    return True
        return False

    # ------------------------------------------------------------------
    # Harvesting and conveyor construction
    # ------------------------------------------------------------------

    def _route_pivot_rounds(self) -> int:
        """Bound the local ore blacklist by board travel scale."""

        return max(40, min(84, self.width + self.height + 24))

    def _prune_abandoned_ores(self, round_number: int) -> None:
        for ore_id, until in tuple(self.abandoned_ores.items()):
            if until < round_number:
                del self.abandoned_ores[ore_id]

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
        round_number = ct.get_current_round()
        self._prune_abandoned_ores(round_number)
        # Do not place an expensive source on credit.  The route is planned
        # before the Harvester is built and the team must be able to fund its
        # complete first leg; otherwise a distant ore becomes a stranded
        # building and consumes the worker that was meant to grow income.
        if ct.get_global_resources() < ct.get_harvester_cost() + ct.get_conveyor_cost():
            return False
        # Once the team has real income, the Vanguard stops taking new lanes.
        #
        # Reach is the binding constraint on everything this bot does to their
        # economy: we cut 5.7 of their transports a game against 27 in a
        # mirror, and the seal machinery that turns a cut into a dead lane is
        # therefore applied to almost nothing.  The reason is not the raiding
        # code -- it is that ``_lane_cut_goal`` refuses any worker holding a
        # route, and every worker holds a route, because taking one is always
        # the locally better move.  Somebody has to be free.  One worker of
        # five is the cheapest possible standing pressure, it only starts once
        # ``_economy_running`` proves the other four are delivering, and the
        # Vanguard is the role already written to fight.
        if self.role == PERSONA_VANGUARD and self._economy_running():
            return False

        candidates: list[tuple[int, Position]] = []
        for direction in CARDINALS:
            ore = pos.add(direction)
            if not self._in_bounds(ore):
                continue
            if ct.get_tile_env(ore) != Environment.ORE_TITANIUM:
                continue
            if self._tile_id(ore) in self.abandoned_ores:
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
            # A route need not wait in place until its *entire* long-haul
            # conveyor cost is banked.  The connector owns the construction
            # task and safely pauses on a temporary shortfall, while the
            # Harvester itself becomes useful the moment the lane reaches the
            # Core.  Pre-fund the source plus a perimeter-scaled first leg
            # and repair margin: short paths remain fully funded, whereas a
            # novel large map no longer serialises expansion behind a distant
            # all-or-nothing bank target.
            # The size of that first leg is what actually bounds this team's
            # growth, and the perimeter-scaled figure it used to ask for was
            # far beyond anything we ever hold.  Instrumented over ten games:
            # a worker stands beside a buildable deposit 45.3 times a game and
            # builds 9.6 Harvesters; of the 35.7 refusals, *every one* is this
            # test.  Routing never fails (`_make_return_route` returned None
            # zero times), the deposit is almost never lost to an opponent
            # (3.8), and the claim almost never ages out (2.0).  On a mid-game
            # cost scale the old figure demanded about 120 titanium while the
            # balance sat at 43-70, so four out of five arrivals at a deposit
            # were turned away for want of roughly sixty.
            #
            # This is also why v48 changed nothing: it banked
            # ``harvester + conveyor`` -- enough for the cheap pre-check above,
            # sixty short of the gate that actually refuses.
            #
            # Fund the source, the first three conveyors, and one conveyor of
            # repair margin.  The stated reason for a longer pre-buy was that a
            # distant deposit becomes a stranded building; the connector
            # already owns the lane and pauses safely on a shortfall, which is
            # the mechanism that makes a short pre-buy sound.
            # ...but the opening is the one phase where that reasoning does not
            # hold, and this is the I63 change.  The refusal figures above were
            # measured on a *mid-game* cost scale, with the balance at 43-70.
            # The opening starts on 500 titanium plus 2.5 a turn, and a whole
            # ten-tile lane costs 20 + 30 = 50: the opening bank could fully
            # fund ten of them.  Affordability is simply not the binding
            # constraint before the bank is drawn down, so the short pre-buy
            # buys nothing there and costs the completion guarantee.
            #
            # What it costs is measurable, over the 50 gated games of the bot
            # promoted at I63.  In the first fifty turns we place 5.62
            # Harvesters in a won game and 4.43 in a lost one, and finish with
            # 2.02 and 0.96 connected -- **36% and 22%**.  Two thirds to three
            # quarters of every opening Harvester we build never delivers a
            # single unit of titanium.  It happens before the first Core damage
            # at turn 55, so it is not the siege taking them: we start more
            # lanes than we finish, and a paused lane is a Harvester earning
            # nothing while its deposit is leased and its worker committed.
            #
            # Battlecode 2025's third-place team reached the same rule from the
            # other direction: they were "basically never money-bound *except
            # at the beginning of the game, when we are trying to expand*", and
            # the fix that made their production controllable was to select one
            # thing, **save up for it, and only then build it** -- rather than
            # starting several and finishing none.  Battlecode 2021's economy
            # postmortem puts it as a good opening depending on "a good initial
            # build queue".
            #
            # So: fund the entire lane while the opening bank lasts, and keep
            # the cheap pre-buy afterwards, where the refusal measurement
            # above was actually taken and still applies.
            funded_conveyors = (
                conveyor_count
                if round_number < OPENING_ROUTE_ROUNDS
                else min(conveyor_count, EXPANSION_CONVEYORS)
            )
            commitment_cost = (
                ct.get_harvester_cost()
                + (funded_conveyors + 1) * ct.get_conveyor_cost()
            )
            if ct.get_global_resources() < commitment_cost:
                continue
            ct.build_harvester(ore)
            self._clear_claim(ct)
            self.route = route
            self.route_index = 1
            self.final_stand = -1
            self.route_break_tiles.difference_update(route)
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
        source_id = route[0]
        # A vanished source is not automatically a bad topology.  The rest of
        # an in-progress lane may already be paid for, and a single source
        # replacement is materially cheaper than walking to and wiring a new
        # deposit.  Preserve the lane as a repair task first.  The route
        # watcher records that retry and pivots only if the replacement is
        # lost again, which distinguishes one raid from a genuinely untenable
        # artillery lane.
        if source_id in self.visible_ids:
            source = self._position(source_id)
            try:
                source_building = ct.get_tile_building_id(source)
                source_live = (
                    source_building is not None
                    and ct.get_team(source_building) == ct.get_team()
                    and ct.get_entity_type(source_building)
                    == EntityType.HARVESTER
                )
            except Exception:
                source_live = True
            if not source_live:
                self._abandon_route(ct, pos)
                return False

        # Build all conveyor tiles except the Core-adjacent final tile.  For
        # tile i, stand on i+1, build i facing i+1, then advance one tile.
        if self.route_index < last:
            build_id = route[self.route_index]
            stand_id = route[self.route_index + 1]
            if current_id != stand_id:
                return self._move_toward(ct, pos, self._position(stand_id))

            direction = self._direction_between(build_id, stand_id)
            if direction is None:
                self._abandon_route(ct, pos)
                return False
            result = self._build_or_verify_conveyor(ct, build_id, direction)
            if result == 0:
                # A zero can also mean a friendly but incompatible shared
                # conveyor, not a destroyed source.  Preserve that partial
                # investment for a later repair/re-route pass; only a
                # confirmed source loss or live artillery ray earns a pivot.
                self._abandon_route(ct, pos)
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
            self._abandon_route(ct, pos)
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
            self._abandon_route(ct, pos)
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

    def _abandon_route(self, ct: Controller, pos: Position) -> None:
        """Release a partial lane for one later, targeted repair attempt."""

        route = self.route
        if route is not None and len(route) >= 2:
            self.repair_routes.append(list(route))
            if len(self.repair_routes) > 2:
                del self.repair_routes[0]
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

    def _route_is_under_live_fire(
        self, ct: Controller, route: list[int]
    ) -> bool:
        """Whether a verified artillery ray is currently selecting this lane."""

        route_tiles = set(route)
        return any(
            self._tile_id(target) in route_tiles
            for _, _, _, _, target in self._live_asset_shooters(ct)
        )

    def _try_reroute_blocked_lane(
        self, ct: Controller, pos: Position, route: list[int]
    ) -> bool:
        """Replan a lane whose break has been occupied by an enemy building.

        Rebuilding in place is impossible once they have walled the gap, and
        clearing a 30-hit-point Barrier at two damage a shot costs fifteen turns
        of a worker's life for one tile.  A detour costs three titanium a tile
        and keeps the harvester delivering, so it is strictly the better trade.
        """

        if not route or self.route is not None or self.core_pos is None:
            return False
        replanned = self._make_return_route(self._position(route[0]), pos)
        if replanned is None or len(replanned) < 2:
            return False
        # Retire the dead lane without blacklisting its deposit: the ore is
        # still good, only this particular path through the board is gone.
        self.completed_routes[:] = [
            candidate for candidate in self.completed_routes if candidate != route
        ]
        self.repair_routes[:] = [
            candidate for candidate in self.repair_routes if candidate != route
        ]
        self.route_break_tiles.difference_update(route)
        self.route = replanned
        self.route_index = 0
        return True

    def _retire_watched_route(self, ct: Controller, route: list[int]) -> None:
        """Suspend a route that is being shot, and schedule it to come back.

        This used to delete the lane outright and blacklist its deposit, which
        is the second half of why our economy dies against strong opponents.
        They do not raid a lane once; they park a turret covering it and leave
        it there.  Permanent deletion therefore turned one enemy gunner into
        the permanent loss of a harvester -- and they run seven of them, so we
        lost essentially every lane we owned.  Measured: 9.3% of our destroyed
        conveyors ever got rebuilt, against 90.3% of theirs.

        Suspending instead keeps the deposit and the lane.  We stop feeding
        conveyors into a live firing line this moment, then try again once the
        pause expires, by which time the turret may be dead, out of ammunition,
        or rotated elsewhere.
        """

        if not route:
            return
        resume = ct.get_current_round() + ROUTE_SUSPEND_ROUNDS
        self.abandoned_ores[route[0]] = resume
        self.route_break_tiles.difference_update(route)
        # Keep the lane itself.  Moving it out of ``completed_routes`` stops the
        # repair loop from walking straight back into the ray this turn, while
        # ``repair_routes`` keeps it on the inspection list so it is retried.
        self.completed_routes[:] = [
            candidate for candidate in self.completed_routes if candidate != route
        ]
        if not any(candidate == route for candidate in self.repair_routes):
            self.repair_routes.append(list(route))
        # Bound the retry list so a long game cannot accumulate stale lanes.
        while len(self.repair_routes) > 4:
            del self.repair_routes[0]

    def _try_watch_route(self, ct: Controller, pos: Position) -> bool:
        """Repair a visible break; Couriers also make a sparse patrol pass."""

        if not self.completed_routes and not self.repair_routes:
            return False
        if self.visible_round != ct.get_current_round():
            self._observe(ct, pos, force=True)
        own_team = ct.get_team()
        repairable_routes = self.completed_routes + self.repair_routes
        route_count = len(repairable_routes)
        # Inspect all locally visible tiles first.  This is cheap (at most
        # five short routes) and reacts immediately to a freshly shot link.
        round_number = ct.get_current_round()
        for route_offset in range(route_count):
            slot = (self.patrol_route + route_offset) % route_count
            route = repairable_routes[slot]
            for index, tile_id in enumerate(route):
                if tile_id not in self.visible_ids:
                    continue
                # Any tile of this lane in vision counts as an inspection, so
                # the stale-route sweep below only ever targets lanes that
                # genuinely nobody has laid eyes on.
                #
                # Recorded for retired lanes too, as of I62.  ``_stale_route_goal``
                # now walks those as well, and without an inspection mark a
                # retired lane is permanently maximally stale: the worker would
                # arrive, fail to repair a lane that is still cut, and be sent
                # straight back to it next round -- pinned to one dead trunk for
                # the rest of the match.
                self.route_seen_round[slot] = round_number
                target = self._position(tile_id)
                building_id = ct.get_tile_building_id(target)
                if index == 0:
                    # An enemy building on our deposit means the deposit is
                    # gone, not damaged: they kill the Harvester and wall the
                    # ore, which cannot be harvested again while the wall
                    # stands.  A rendered ranked game showed our Harvester on
                    # (6,2) dying about turn 45, a Barrier appearing on that
                    # exact tile, and us maintaining the three conveyors below
                    # it for the remaining ninety turns.  Retire the lane.
                    if (
                        building_id is not None
                        and ct.get_team(building_id) != own_team
                    ):
                        self.abandoned_ores[tile_id] = (
                            round_number + self._route_pivot_rounds()
                        )
                        self.completed_routes[:] = [
                            c for c in self.completed_routes if c != route
                        ]
                        self.repair_routes[:] = [
                            c for c in self.repair_routes if c != route
                        ]
                        self.route_break_tiles.difference_update(route)
                        return False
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
                    # A source replacement is deliberately remembered even
                    # after it becomes healthy: losing that same Harvester a
                    # second time is evidence that the *deposit* is exposed,
                    # not a transient traffic interruption.  Conveyor marks
                    # remain ephemeral because a connector can be blocked by
                    # a passing Builder without invalidating the whole lane.
                    if index != 0:
                        self.route_break_tiles.discard(tile_id)
                    continue

                # Do not repair into the same firing ray.  A destroyed source
                # is empty and therefore cannot satisfy ``can_fire_from``;
                # inspect the hostile's raw current lane as well, otherwise
                # a worker repeatedly rebuilds a Harvester that is selected
                # again on the next shot.
                if (
                    self._route_is_under_live_fire(ct, route)
                    or self._enemy_current_ray_covers(ct, target)
                ):
                    self._retire_watched_route(ct, route)
                    return False

                # A Builder can repair only from a cardinal neighbour.  A
                # mismatching friendly conveyor may belong to a valid shared
                # lane, so only fill an empty break; route ownership is not
                # globally recorded and must not be inferred destructively.
                if manhattan(pos, target) == 1:
                    if index == 0:
                        if building_id is None and ct.can_build_harvester(target):
                            if tile_id in self.route_break_tiles:
                                self._retire_watched_route(ct, route)
                                return False
                            ct.build_harvester(target)
                            self.route_break_tiles.add(tile_id)
                            return True
                    else:
                        if (
                            building_id is None
                            and expected_direction is not None
                            and ct.can_build_conveyor(target, expected_direction)
                        ):
                            if tile_id in self.route_break_tiles:
                                self._retire_watched_route(ct, route)
                                return False
                            ct.build_conveyor(target, expected_direction)
                            self.route_break_tiles.add(tile_id)
                            return True
                    # They cut the lane and then wall the gap.  Measured across
                    # 25 ranked games: of 408 of our destroyed conveyors, 184
                    # had an enemy building on the tile before we came back, and
                    # 120 of those were Barriers.  Waiting for the adjacent raid
                    # to clear it is not an answer -- a Barrier has 30 hit
                    # points and a Builder deals two, so fifteen turns pass
                    # while the whole trunk upstream earns nothing.  Plan a
                    # detour instead; the blocking tile is already in
                    # ``known_blocked``, so the planner avoids it for free.
                    if (
                        building_id is not None
                        and ct.get_team(building_id) != own_team
                    ):
                        self._try_reroute_blocked_lane(ct, pos, route)
                else:
                    stand = self._watch_stand_goal(tile_id)
                    if stand is not None:
                        return self._move_toward(ct, pos, stand)

        # Only the Courier walks a healthy route proactively; other personas
        # repair opportunistically and continue their economic/offensive job.
        if (
            self.role == PERSONA_COURIER
            and self.completed_routes
            and ct.get_current_round() - self.last_patrol_round >= 17
        ):
            completed_count = len(self.completed_routes)
            route = self.completed_routes[self.patrol_route % completed_count]
            self.patrol_route = (self.patrol_route + 1) % completed_count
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
        # The primary Vanguard validates the rotational candidate before it
        # takes a local ore contract.  Other opening Builders still cover the
        # economy, while this one reaches the only target from which a fast
        # confirmed-Core Gunner can be placed.  If the hypothesis is wrong,
        # _update_scout_evidence refutes it and the normal scout fallbacks
        # immediately resume.
        if self._opening_pressure_scout_active(ct):
            candidates = self._scout_candidates()
            if candidates is not None:
                return candidates[0]

        # A stored, teammate-verified Core is enough to select a staging
        # location, but not enough to construct blindly: the direct-only
        # platform path still requires the Vanguard's current vision and the
        # engine's exact firing predicate before it spends titanium.
        if self._opening_contact_staging_active(ct):
            staging = self._siege_staging_goal(pos)
            if staging is not None:
                return staging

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
        # ``not threatened`` used to sit here and it reintroduced, for the
        # Warden, exactly the defect ``_attack_phase`` documents removing for
        # the Vanguard: the top teams park a Gunner near our Core and leave it,
        # holding the threat lease open continuously from about turn 80, so a
        # threat-gated release never fires again for the rest of the match.
        warden_can_press = (
            self.role == PERSONA_WARDEN
            and self.enemy_core is not None
            and phase in (PHASE_PRESSURE, PHASE_ENDGAME)
            and ct.get_current_round() >= self._home_watch_until()
        )
        if (
            (self.role == PERSONA_VANGUARD or warden_can_press)
            and self.enemy_core is not None
            and self._attack_phase(phase, ct.get_current_round())
            and ct.get_current_round() >= self._offence_release_round()
        ):
            staging = self._siege_staging_goal(pos)
            if staging is not None:
                return staging

        # A lane nobody has looked at for a long time is the single largest
        # measured leak: alive-but-severed harvesters earning nothing.  Walking
        # it back costs one worker a few turns and restores a whole trunk, so
        # it outranks taking yet another deposit we cannot connect.
        stale = self._stale_route_goal(ct, pos)
        if stale is not None:
            return stale

        # A Core losing about 4.8 HP a turn outranks another deposit; healing
        # restores 4 HP per titanium, so three medics present win that race.
        medic = self._core_medic_goal(ct, pos, threatened)
        if medic is not None:
            return medic

        # Cartographers keep testing symmetry until a Core is confirmed; a
        # visible nearby ore is still worth taking on the way.
        ore = self._best_visible_ore(ct, pos)
        if ore is not None and (
            self.role != PERSONA_VANGUARD
            or self.enemy_core is None
            or phase in (PHASE_ECON, PHASE_ENDGAME)
            # Before the mature pressure release, Vanguards are explicitly
            # redirected into the income race.  Without this clause they can
            # be allowed to build an adjacent Harvester above yet still walk
            # back to a symmetry waypoint whenever their next ore is a few
            # tiles away.
            or ct.get_current_round() < self._offence_release_round()
        ):
            return self._ore_approach_goal(pos, ore)

        if (
            self.enemy_core is not None
            and phase == PHASE_PRESSURE
            and ct.get_current_round() >= self._offence_release_round()
        ):
            staging = self._siege_staging_goal(pos)
            if staging is not None and self.role in (
                PERSONA_CARTOGRAPHER,
                PERSONA_COURIER,
            ):
                return staging

        # Last resort before wandering.  Everything above this line is real
        # work -- mining, lane repair, staging a turret -- so reaching here
        # means this worker has nothing productive left in front of it.  Given
        # that choice, deleting one of their deposits beats walking to a
        # symmetry waypoint to look at scenery.  Denial is permanent, costs
        # three titanium, and creates no unit.
        # Sealing a gap we have already made outranks opening a new front: the
        # cut is already paid for, and a wall multiplies its value sevenfold.
        seal = self._seal_goal(ct, pos, threatened)
        if seal is not None:
            return seal

        # Then break a lane we have never touched, or delete a deposit.  Both
        # end in a Barrier and both are permanent, so they compete for the same
        # worker-turns -- and when they were tried in a fixed order the freed
        # Vanguard took every lane target and ore denial stopped happening
        # entirely (``_denial_goal`` went to zero fires).  Split them by role
        # instead of racing them: the Vanguard is the standing raider and owns
        # lane cutting, while any other worker that has run out of economic
        # work deletes a deposit, which is the cheapest permanent damage in the
        # game at 3 titanium and no unit.
        if self.role == PERSONA_VANGUARD:
            lane = self._lane_cut_goal(ct, pos, threatened)
            if lane is not None:
                return lane
            denial = self._denial_goal(ct, pos, phase, threatened)
            if denial is not None:
                return denial
        else:
            denial = self._denial_goal(ct, pos, phase, threatened)
            if denial is not None:
                return denial
            lane = self._lane_cut_goal(ct, pos, threatened)
            if lane is not None:
                return lane

        # Routing this last fallback into siege staging was tried and reverted.
        # It reads as the obvious anti-pacing fix, but it *reduced* the games
        # in which we damaged their Core from 14/16 to 9/16: extra bodies
        # crowd the staging tiles and occupy the very squares a turret platform
        # needs, so the pressure cancels itself.  Scouting keeps workers spread
        # out, and the denial goal above already converts most idle turns into
        # permanent ore denial.
        return self._next_scout_goal(ct, pos)

    def _best_visible_ore(
        self, ct: Controller, pos: Position, max_core_distance: int | None = None
    ) -> Position | None:
        round_number = ct.get_current_round()
        self._prune_abandoned_ores(round_number)
        if (
            self.claimed_ore >= 0
            and round_number - self.claim_round <= 30
        ):
            claimed = self._position(self.claimed_ore)
            if (
                self.claimed_ore in self.abandoned_ores
                or not self._ore_is_safe(claimed)
            ):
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

        # Prefer what is in front of us, but never conclude the map is mined
        # out just because this pocket is.  Remembered deposits keep the whole
        # crew expanding for the rest of the game instead of plateauing the
        # moment local vision empties.
        candidate_ores: list[int] = self.visible_ores
        if not candidate_ores:
            candidate_ores = [
                tile_id
                for tile_id in self.known_ores
                if tile_id not in self.abandoned_ores
            ]
        if not candidate_ores:
            return None
        desired = self._preferred_scout_candidate(ct, pos)
        best_id = -1
        best_score = 10**9
        for tile_id in candidate_ores:
            ore = self._position(tile_id)
            if tile_id in self.abandoned_ores:
                continue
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
            # The primary pressure worker probes rotational symmetry first;
            # its direct artillery privilege otherwise goes to a false axial
            # mirror on the standard rotational layouts.  A later Vanguard
            # still checks the axial alternative once the first result is
            # known, so novel layouts retain full symmetry coverage.
            PERSONA_VANGUARD: (
                (0, 1, 2) if self._is_primary_vanguard() else (1, 0, 2)
            ),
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

    def _core_counterfire_target(
        self, ct: Controller, gun_pos: Position, own_team: int
    ) -> tuple[Position, Direction] | None:
        """Return a visible artillery attacker this Gunner can immediately answer.

        Normal Gunner targeting values the object already in its current ray.
        That is usually right, but it must yield when a visible hostile Gunner
        or Sentinel is *currently* firing an exact ray into our Core and this
        Gunner has a return lane.  This is deliberately a current-geometry
        check, not a proximity alarm or remembered enemy position.
        """

        if self.core_pos is None:
            return None
        best: tuple[int, int, int, Position, Direction] | None = None
        for entity_id in ct.get_nearby_entities():
            if ct.get_team(entity_id) == own_team:
                continue
            entity_type = ct.get_entity_type(entity_id)
            if entity_type not in (EntityType.GUNNER, EntityType.SENTINEL):
                continue
            enemy_pos = ct.get_position(entity_id)
            try:
                enemy_direction = ct.get_direction(entity_id)
            except Exception:
                continue
            if enemy_direction == Direction.CENTRE:
                continue
            if not any(
                ct.can_fire_from(
                    enemy_pos, enemy_direction, entity_type, core_tile
                )
                for core_tile in core_tiles(self.core_pos)
            ):
                continue
            return_direction = gun_pos.direction_to(enemy_pos)
            if (
                return_direction == Direction.CENTRE
                or not ct.can_fire_from(
                    gun_pos,
                    return_direction,
                    EntityType.GUNNER,
                    enemy_pos,
                )
            ):
                continue
            candidate = (
                2 if entity_type == EntityType.SENTINEL else 1,
                -manhattan(gun_pos, enemy_pos),
                -self._oriented_position_key(enemy_pos),
                enemy_pos,
                return_direction,
            )
            if best is None or candidate[:3] > best[:3]:
                best = candidate
        return None if best is None else (best[3], best[4])

    def _run_gunner(self, ct: Controller) -> None:
        self._load_turret_context(ct)
        own_team = ct.get_team()
        gun_pos = ct.get_position()
        target = ct.get_gunner_target()
        counterfire = self._core_counterfire_target(ct, gun_pos, own_team)
        if counterfire is not None:
            counter_target, counter_direction = counterfire
            # Publish demand even when this Gunner cannot shoot until its next
            # turn; a newly rotated defensive lane must not wait through an
            # empty-ammo cycle while the enemy continues to hit the Core.
            self._report_fire_demand(ct, 500)
            if target == counter_target:
                if ct.can_fire(counter_target):
                    ct.fire(counter_target)
                return
            if ct.can_fire(counter_target):
                ct.fire(counter_target)
                return
            if ct.can_rotate(counter_direction):
                ct.rotate(counter_direction)
                return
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
