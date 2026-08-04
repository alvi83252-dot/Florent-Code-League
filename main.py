"""
Florent Code League / Cambridge Battlecode — competitive AI bot.

Architecture
------------
1. Core Logic     — spawn schedule, ammo conversion, global-store publishing
2. Builder Logic  — role-based economy / defense / attack
3. Turret Logic   — gunner auto-fire, sentinel line shots, launcher throws

Inter-unit coordination uses a marker-backed global store (slots 0–7).
Marker writes become reliably readable next round, so callers plan one turn ahead.

API reference: https://docs.battlecode.cam/
"""

from __future__ import annotations

import random
from typing import Optional

from cambc import (
    Controller,
    Direction,
    EntityType,
    Environment,
    GameConstants,
    Position,
    Team,
)

# ---------------------------------------------------------------------------
# Constants & direction sets
# ---------------------------------------------------------------------------

# Cardinal-only movement / conveyor facing (API requires cardinal for conveyors).
CARDINALS = [Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST]

# All non-centre directions (used for scanning adjacency when allowed).
ALL_DIRS = [d for d in Direction if d != Direction.CENTRE]

# Global-store slot indices (strategy contract).
SLOT_CORE_X = 0
SLOT_CORE_Y = 1
SLOT_HARVESTER_COUNT = 2
SLOT_ORE_PACKED = 3          # pack_xy(x, y); 0 = unknown
SLOT_ROLE_HINT = 4           # 0=harvester, 1=defender, 2=attacker (hint for new bots)
SLOT_ATTACK_STAGE = 5
SLOT_DEFENSE_RADIUS = 6
SLOT_CONVEYOR_REDUNDANCY = 7

ROLE_HARVESTER = 0
ROLE_DEFENDER = 1
ROLE_ATTACKER = 2

# Economy / combat thresholds.
TARGET_HARVESTERS = 5
DEFENSE_HARVESTER_GATE = 3
ATTACK_HARVESTER_GATE = 4
ATTACK_TURRET_GATE = 2
MAX_BUILDERS = 4
STUCK_ROUNDS = 3

# Titanium budgeting: keep a reserve so we do not starve ammo / emergency builds.
TI_RESERVE_LOW = 40
TI_RESERVE_HIGH = 80

# Core convert() targets — keep titanium ammo buffer for combat builds.
AMMO_BUFFER_LOW = 25
AMMO_BUFFER_HIGH = 50


# ===========================================================================
# Global store (marker-backed shared memory)
# ===========================================================================
#
# Cambridge Battlecode allows at most ONE marker placement per unit per round.
# We pack slots 0,1,2,4,5,6,7 into a single "state" marker. Shared ore (slot 3)
# uses a second fixed tile that builders update when they find ore.
#
# State marker layout (u32):
#   [0..7]   core_x
#   [8..15]  core_y
#   [16..19] harvester count
#   [20..21] role hint
#   [22..24] attack stage
#   [25..28] defense radius
#   [29]     conveyor redundancy flag

_STATE_OFFSET = (-3, 0)
_ORE_OFFSET = (3, 0)


def pack_xy(x: int, y: int) -> int:
    """Pack two map coordinates into one u32 marker value."""
    return ((x & 0xFFFF) << 16) | (y & 0xFFFF)


def unpack_xy(value: int):
    """Unpack a marker value into a Position, or None if unset/zero."""
    if value is None or value == 0:
        return None
    return Position((value >> 16) & 0xFFFF, value & 0xFFFF)


def _state_pos(core: Position) -> Position:
    return Position(core.x + _STATE_OFFSET[0], core.y + _STATE_OFFSET[1])


def _ore_marker_pos(core: Position) -> Position:
    return Position(core.x + _ORE_OFFSET[0], core.y + _ORE_OFFSET[1])


def _pack_state(core_x, core_y, harvesters, role_hint, attack_stage, defense_radius, redundancy) -> int:
    return (
        (core_x & 0xFF)
        | ((core_y & 0xFF) << 8)
        | ((harvesters & 0xF) << 16)
        | ((role_hint & 0x3) << 20)
        | ((attack_stage & 0x7) << 22)
        | ((defense_radius & 0xF) << 25)
        | ((redundancy & 0x1) << 29)
    )


def _unpack_state(value: int) -> dict:
    return {
        SLOT_CORE_X: value & 0xFF,
        SLOT_CORE_Y: (value >> 8) & 0xFF,
        SLOT_HARVESTER_COUNT: (value >> 16) & 0xF,
        SLOT_ROLE_HINT: (value >> 20) & 0x3,
        SLOT_ATTACK_STAGE: (value >> 22) & 0x7,
        SLOT_DEFENSE_RADIUS: (value >> 25) & 0xF,
        SLOT_CONVEYOR_REDUNDANCY: (value >> 29) & 0x1,
    }


def _place_or_replace_marker(ct: Controller, pos: Position, value: int) -> bool:
    """Destroy an allied marker on pos if needed, then place the new value."""
    if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
        return False
    bid = ct.get_tile_building_id(pos)
    if bid is not None:
        try:
            if ct.get_entity_type(bid) == EntityType.MARKER and ct.get_team(bid) == ct.get_team():
                if ct.can_destroy(pos):
                    ct.destroy(pos)
            else:
                return False
        except Exception:
            return False
    if ct.can_place_marker(pos):
        ct.place_marker(pos, value)
        return True
    return False


def _read_marker_at(ct: Controller, pos: Position):
    if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
        return None
    if not ct.is_in_vision(pos):
        return None
    bid = ct.get_tile_building_id(pos)
    if bid is None:
        return None
    try:
        if ct.get_entity_type(bid) == EntityType.MARKER and ct.get_team(bid) == ct.get_team():
            return int(ct.get_marker_value(bid)) & 0xFFFFFFFF
    except Exception:
        return None
    return None


def publish_state(ct, core, harvesters, role_hint, attack_stage, defense_radius, redundancy) -> bool:
    """Core writes the full packed state marker (consumes the one marker / round)."""
    for name in ("write_global_store", "set_shared_array", "write_shared"):
        fn = getattr(ct, name, None)
        if callable(fn):
            try:
                packed = _pack_state(core.x, core.y, harvesters, role_hint, attack_stage, defense_radius, redundancy)
                for slot, val in _unpack_state(packed).items():
                    fn(slot, val)
                return True
            except Exception:
                break
    packed = _pack_state(core.x, core.y, harvesters, role_hint, attack_stage, defense_radius, redundancy)
    return _place_or_replace_marker(ct, _state_pos(core), packed)


def write_store(ct: Controller, slot: int, value: int, core=None) -> bool:
    """
    Write one logical store slot.

    Slot 3 (ore) uses the dedicated ore marker. Other slots are merged into the
    packed state marker — prefer publish_state() from the core each round.
    """
    value = int(value) & 0xFFFFFFFF
    if core is None:
        core = get_core_pos(ct)

    for name in ("write_global_store", "set_shared_array", "write_shared"):
        fn = getattr(ct, name, None)
        if callable(fn):
            try:
                fn(slot, value)
                return True
            except Exception:
                break

    if slot == SLOT_ORE_PACKED:
        return _place_or_replace_marker(ct, _ore_marker_pos(core), value)

    existing = _read_marker_at(ct, _state_pos(core)) or 0
    data = _unpack_state(existing)
    data[slot] = value
    if slot != SLOT_CORE_X and not data[SLOT_CORE_X]:
        data[SLOT_CORE_X] = core.x
    if slot != SLOT_CORE_Y and not data[SLOT_CORE_Y]:
        data[SLOT_CORE_Y] = core.y
    if slot != SLOT_DEFENSE_RADIUS and not data[SLOT_DEFENSE_RADIUS]:
        data[SLOT_DEFENSE_RADIUS] = 3
    packed = _pack_state(
        data[SLOT_CORE_X],
        data[SLOT_CORE_Y],
        data[SLOT_HARVESTER_COUNT],
        data[SLOT_ROLE_HINT],
        data[SLOT_ATTACK_STAGE],
        data[SLOT_DEFENSE_RADIUS],
        data[SLOT_CONVEYOR_REDUNDANCY],
    )
    return _place_or_replace_marker(ct, _state_pos(core), packed)


def read_store(ct: Controller, slot: int, core=None) -> int:
    """Read one logical store slot (0 if unknown / out of vision)."""
    for name in ("read_global_store", "get_shared_array", "read_shared"):
        fn = getattr(ct, name, None)
        if callable(fn):
            try:
                return int(fn(slot)) & 0xFFFFFFFF
            except Exception:
                break

    if core is None:
        if ct.get_entity_type() == EntityType.CORE:
            core = ct.get_position()
        else:
            core = _discover_core(ct)

    if core is None:
        return 0

    if slot == SLOT_ORE_PACKED:
        val = _read_marker_at(ct, _ore_marker_pos(core))
        return 0 if val is None else val

    packed = _read_marker_at(ct, _state_pos(core))
    if packed is None:
        return 0
    return _unpack_state(packed).get(slot, 0)


def _discover_core(ct: Controller):
    """Find allied core from vision or by decoding the state marker."""
    my_team = ct.get_team()
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_entity_type(eid) == EntityType.CORE and ct.get_team(eid) == my_team:
                return ct.get_position(eid)
        except Exception:
            continue

    for eid in ct.get_nearby_buildings():
        try:
            if ct.get_entity_type(eid) != EntityType.MARKER or ct.get_team(eid) != my_team:
                continue
            pos = ct.get_position(eid)
            val = int(ct.get_marker_value(eid)) & 0xFFFFFFFF
            data = _unpack_state(val)
            hypo = Position(data[SLOT_CORE_X], data[SLOT_CORE_Y])
            expected = _state_pos(hypo)
            if expected.x == pos.x and expected.y == pos.y:
                return hypo
        except Exception:
            continue
    return ct.get_position()


def get_core_pos(ct: Controller) -> Position:
    """Best-effort allied core centre from store or vision."""
    if ct.get_entity_type() == EntityType.CORE:
        return ct.get_position()
    x = read_store(ct, SLOT_CORE_X)
    y = read_store(ct, SLOT_CORE_Y)
    if x and y:
        return Position(x, y)
    found = _discover_core(ct)
    return found if found is not None else ct.get_position()


# ===========================================================================
# Helper functions
# ===========================================================================

def can_act(ct: Controller) -> bool:
    """True when action cooldown is clear (user-facing name for cooldown == 0)."""
    return ct.get_action_cooldown() == 0


def cardinal_direction_to(pos: Position, target: Position) -> Direction:
    """
    Pure cardinal step toward target (strategy rule: builders never move diagonally).
    Prefer the axis with the larger absolute delta; break ties randomly.
    """
    dx = target.x - pos.x
    dy = target.y - pos.y
    if dx == 0 and dy == 0:
        return Direction.CENTRE
    if abs(dx) > abs(dy):
        return Direction.EAST if dx > 0 else Direction.WEST
    if abs(dy) > abs(dx):
        return Direction.SOUTH if dy > 0 else Direction.NORTH
    # Tie: pick one cardinal randomly for path variety.
    choices = []
    if dx != 0:
        choices.append(Direction.EAST if dx > 0 else Direction.WEST)
    if dy != 0:
        choices.append(Direction.SOUTH if dy > 0 else Direction.NORTH)
    return random.choice(choices) if choices else Direction.CENTRE


def orthogonal_neighbors(pos: Position) -> list[Position]:
    return [pos.add(d) for d in CARDINALS]


def facing_toward(from_pos: Position, to_pos: Position) -> Direction:
    """Cardinal facing from from_pos toward to_pos for conveyors / turrets."""
    d = cardinal_direction_to(from_pos, to_pos)
    return Direction.NORTH if d == Direction.CENTRE else d


def facing_away(from_pos: Position, origin: Position) -> Direction:
    """Cardinal facing from origin outward through from_pos (for defensive turrets)."""
    return facing_toward(origin, from_pos)


def ti_available(ct: Controller) -> int:
    ti, _ax = ct.get_global_resources()
    return ti


def can_afford_reserve(ct: Controller, cost_ti: int, reserve: int = TI_RESERVE_LOW) -> bool:
    """Spend only if we keep a titanium reserve for ammo / emergencies."""
    return ti_available(ct) - cost_ti >= reserve


def count_nearby(ct: Controller, etype: EntityType, team: Optional[Team] = None) -> int:
    team = ct.get_team() if team is None else team
    n = 0
    for eid in ct.get_nearby_buildings():
        try:
            if ct.get_entity_type(eid) == etype and ct.get_team(eid) == team:
                n += 1
        except Exception:
            continue
    return n


def count_harvesters(ct: Controller) -> int:
    """Prefer store value (team-wide); fall back to local vision count."""
    stored = read_store(ct, SLOT_HARVESTER_COUNT, get_core_pos(ct) if ct.get_entity_type() != EntityType.CORE else ct.get_position())
    if stored:
        return stored
    return count_nearby(ct, EntityType.HARVESTER)


def count_turrets(ct: Controller) -> int:
    n = 0
    my_team = ct.get_team()
    for eid in ct.get_nearby_buildings():
        try:
            t = ct.get_entity_type(eid)
            if t in (EntityType.GUNNER, EntityType.SENTINEL, EntityType.BREACH, EntityType.LAUNCHER):
                if ct.get_team(eid) == my_team:
                    n += 1
        except Exception:
            continue
    return n


def enemy_near_core(ct: Controller, core: Position, radius_sq: int = 36) -> bool:
    """High-threat detector: enemy bot or turret near our core."""
    my_team = ct.get_team()
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_team(eid) == my_team:
                continue
            pos = ct.get_position(eid)
            if core.distance_squared(pos) <= radius_sq:
                et = ct.get_entity_type(eid)
                if et in (
                    EntityType.BUILDER_BOT,
                    EntityType.GUNNER,
                    EntityType.SENTINEL,
                    EntityType.BREACH,
                    EntityType.LAUNCHER,
                    EntityType.CORE,
                ):
                    return True
        except Exception:
            continue
    return False


def estimate_enemy_core(ct: Controller, our_core: Position) -> Position:
    """Assume mirror spawn (common map layout); refine if we spot enemy core."""
    my_team = ct.get_team()
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_entity_type(eid) == EntityType.CORE and ct.get_team(eid) != my_team:
                return ct.get_position(eid)
        except Exception:
            continue
    w, h = ct.get_map_width(), ct.get_map_height()
    return Position(w - 1 - our_core.x, h - 1 - our_core.y)


def mid_map(ct: Controller) -> Position:
    return Position(ct.get_map_width() // 2, ct.get_map_height() // 2)


def is_ore(ct: Controller, pos: Position) -> bool:
    if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
        return False
    env = ct.get_tile_env(pos)
    return env in (Environment.ORE_TITANIUM, Environment.ORE_AXIONITE)


def find_nearest_ore(ct: Controller) -> Optional[Position]:
    """
    Locate the closest ore deposit in vision.
    Prefer titanium ore; publish result into the shared ore slot when found.
    """
    me = ct.get_position()
    core = get_core_pos(ct)

    # Honour shared ore if still valid.
    shared = unpack_xy(read_store(ct, SLOT_ORE_PACKED, core))
    if shared is not None and is_ore(ct, shared):
        bid = ct.get_tile_building_id(shared)
        if bid is None or ct.get_entity_type(bid) != EntityType.HARVESTER:
            return shared

    best_ti = None
    best_ax = None
    best_ti_d = 10**9
    best_ax_d = 10**9
    for pos in ct.get_nearby_tiles():
        if not is_ore(ct, pos):
            continue
        bid = ct.get_tile_building_id(pos)
        if bid is not None:
            continue  # already occupied (harvester or other)
        d = me.distance_squared(pos)
        env = ct.get_tile_env(pos)
        if env == Environment.ORE_TITANIUM and d < best_ti_d:
            best_ti, best_ti_d = pos, d
        elif env == Environment.ORE_AXIONITE and d < best_ax_d:
            best_ax, best_ax_d = pos, d

    chosen = best_ti if best_ti is not None else best_ax
    if chosen is not None:
        # Only publish ore when we can see the ore-marker tile (near core).
        ore_pos = _ore_marker_pos(core)
        if ct.is_in_vision(ore_pos):
            write_store(ct, SLOT_ORE_PACKED, pack_xy(chosen.x, chosen.y), core)
    return chosen


def ensure_walkable(ct: Controller, pos: Position, face: Optional[Direction] = None) -> bool:
    """
    Make `pos` walkable for a builder: prefer conveyor facing core, else road.
    Returns True if the tile is already walkable or we successfully built.
    """
    if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
        return False
    # Already passable for our team?
    try:
        if ct.is_tile_passable(pos) or (
            ct.get_tile_building_id(pos) is not None
            and ct.get_entity_type(ct.get_tile_building_id(pos))
            in (
                EntityType.CONVEYOR,
                EntityType.SPLITTER,
                EntityType.ARMOURED_CONVEYOR,
                EntityType.BRIDGE,
                EntityType.ROAD,
                EntityType.CORE,
            )
        ):
            # is_passable requires no bot present; for building under ourselves we still ok.
            bid = ct.get_tile_building_id(pos)
            if bid is not None:
                return True
            # Empty tile — need to build.
    except Exception:
        bid = ct.get_tile_building_id(pos)
        if bid is not None:
            try:
                et = ct.get_entity_type(bid)
                if et in (
                    EntityType.CONVEYOR,
                    EntityType.SPLITTER,
                    EntityType.ARMOURED_CONVEYOR,
                    EntityType.BRIDGE,
                    EntityType.ROAD,
                    EntityType.CORE,
                ):
                    return True
            except Exception:
                pass

    if not can_act(ct):
        return False

    core = get_core_pos(ct)
    face = face or facing_toward(pos, core)

    # Lay conveyor toward core while expanding — doubles as logistics.
    if ct.can_build_conveyor(pos, face) and can_afford_reserve(ct, ct.get_conveyor_cost()[0], TI_RESERVE_LOW // 2):
        ct.build_conveyor(pos, face)
        return True
    if ct.can_build_road(pos) and can_afford_reserve(ct, ct.get_road_cost()[0], 10):
        ct.build_road(pos)
        return True
    return False


def move_safely(ct: Controller, target: Position, stuck_counter: int = 0) -> tuple[bool, int]:
    """
    Cardinal move toward target with fallback directions and stuck recovery.
    Lays conveyors/roads as we walk. Returns (moved, new_stuck_counter).
    """
    if ct.get_move_cooldown() != 0:
        return False, stuck_counter

    me = ct.get_position()
    if me.x == target.x and me.y == target.y:
        return False, 0

    primary = cardinal_direction_to(me, target)
    # Prefer primary, then rotate through other cardinals (pathfinding fallback).
    order = [primary]
    for d in CARDINALS:
        if d not in order:
            order.append(d)
    if stuck_counter >= STUCK_ROUNDS:
        random.shuffle(order)

    for d in order:
        if d == Direction.CENTRE:
            continue
        next_pos = me.add(d)
        if not (0 <= next_pos.x < ct.get_map_width() and 0 <= next_pos.y < ct.get_map_height()):
            continue
        # Prepare floor if needed (uses action; may block same-round move if we act).
        bid = ct.get_tile_building_id(next_pos)
        if bid is None:
            if can_act(ct):
                ensure_walkable(ct, next_pos)
            # After building, move cooldown may still allow move if we didn't fail.
        if ct.can_move(d):
            ct.move(d)
            return True, 0

    return False, stuck_counter + 1


def heal_adjacent(ct: Controller) -> bool:
    """Heal the most damaged orthogonally-adjacent friendly tile."""
    if not can_act(ct) or ti_available(ct) < 1:
        return False
    me = ct.get_position()
    my_team = ct.get_team()
    best = None
    best_missing = 0

    candidates = [me] + orthogonal_neighbors(me)
    for pos in candidates:
        if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
            continue
        if me.distance_squared(pos) > GameConstants.ACTION_RADIUS_SQ:
            continue
        if not ct.can_heal(pos):
            continue
        # Estimate damage on tile.
        missing = 0
        bid = ct.get_tile_building_id(pos)
        if bid is not None:
            try:
                if ct.get_team(bid) == my_team:
                    missing += max(0, ct.get_max_hp(bid) - ct.get_hp(bid))
            except Exception:
                pass
        uid = ct.get_tile_builder_bot_id(pos)
        if uid is not None:
            try:
                if ct.get_team(uid) == my_team:
                    missing += max(0, ct.get_max_hp(uid) - ct.get_hp(uid))
            except Exception:
                pass
        if missing > best_missing:
            best_missing = missing
            best = pos

    if best is not None and ct.can_heal(best):
        ct.heal(best)
        return True
    return False


def sabotage_enemy(ct: Controller) -> bool:
    """
    Attack enemy logistics: stand on / fire own-tile attack against enemy conveyors,
    or destroy is ally-only — so we use builder fire() on the tile we stand on.
    Also try to build over gaps; if adjacent to enemy conveyor and we can move on it, fire.
    """
    if not can_act(ct):
        return False
    me = ct.get_position()
    my_team = ct.get_team()

    # Own-tile sabotage (builder fire damages building underneath).
    bid = ct.get_tile_building_id(me)
    if bid is not None:
        try:
            if ct.get_team(bid) != my_team:
                et = ct.get_entity_type(bid)
                if et in (
                    EntityType.CONVEYOR,
                    EntityType.SPLITTER,
                    EntityType.BRIDGE,
                    EntityType.ROAD,
                    EntityType.HARVESTER,
                ):
                    if ct.can_fire(me) and ti_available(ct) >= 2:
                        ct.fire(me)
                        return True
        except Exception:
            pass

    # Step onto adjacent enemy logistics if walkable for us.
    for d in CARDINALS:
        pos = me.add(d)
        if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
            continue
        bid = ct.get_tile_building_id(pos)
        if bid is None:
            continue
        try:
            if ct.get_team(bid) == my_team:
                continue
            et = ct.get_entity_type(bid)
            if et in (EntityType.CONVEYOR, EntityType.SPLITTER, EntityType.BRIDGE, EntityType.ROAD):
                if ct.can_move(d):
                    ct.move(d)
                    return True
        except Exception:
            continue
    return False


def build_supply_chain(ct: Controller, ore_pos: Position) -> bool:
    """
    Economy helper:
    - Build harvester on ore when orthogonally adjacent
    - Ensure a conveyor on the harvester's core-facing neighbor
    - Place a splitter near the core for dual routes (redundancy)
    """
    if not can_act(ct):
        return False

    me = ct.get_position()
    core = get_core_pos(ct)

    # 1) Build harvester on ore (orthogonal adjacency only — strategy rule).
    if me.distance_squared(ore_pos) == 1 and ct.can_build_harvester(ore_pos):
        cost = ct.get_harvester_cost()[0]
        if can_afford_reserve(ct, cost, 20):
            ct.build_harvester(ore_pos)
            # Core recounts harvesters on its next publish_state().
            return True

    # 2) Conveyor next to harvester, facing the core.
    if me.distance_squared(ore_pos) <= 2:
        for npos in orthogonal_neighbors(ore_pos):
            if npos.x == me.x and npos.y == me.y:
                continue
            if not (0 <= npos.x < ct.get_map_width() and 0 <= npos.y < ct.get_map_height()):
                continue
            face = facing_toward(npos, core)
            if ct.can_build_conveyor(npos, face) and can_afford_reserve(ct, ct.get_conveyor_cost()[0], 15):
                ct.build_conveyor(npos, face)
                return True

    # 3) Splitter near core for redundant routes (once per economy phase).
    redundancy = read_store(ct, SLOT_CONVEYOR_REDUNDANCY, core)
    if not redundancy:
        for npos in orthogonal_neighbors(core):
            # Prefer tiles between ore and core.
            if ore_pos.distance_squared(npos) > ore_pos.distance_squared(core) + 8:
                continue
            if me.distance_squared(npos) != 1:
                continue
            face = facing_toward(npos, core)
            if ct.can_build_splitter(npos, face) and can_afford_reserve(ct, ct.get_splitter_cost()[0], 25):
                ct.build_splitter(npos, face)
                # Core will observe the splitter and set the redundancy flag.
                return True

    # 4) While walking, lay conveyors facing core.
    for d in CARDINALS:
        step = me.add(d)
        if not (0 <= step.x < ct.get_map_width() and 0 <= step.y < ct.get_map_height()):
            continue
        if ct.get_tile_building_id(step) is not None:
            continue
        # Only pave tiles closer-ish to the supply corridor.
        if step.distance_squared(core) > me.distance_squared(core) + 2:
            continue
        face = facing_toward(step, core)
        if ct.can_build_conveyor(step, face) and can_afford_reserve(ct, ct.get_conveyor_cost()[0], 20):
            ct.build_conveyor(step, face)
            return True

    return False


def build_defense_cluster(ct: Controller) -> bool:
    """
    Defender builds outward-facing gunners, sentinels behind them, and barriers.
    Perimeter radius comes from the global store (default 3).
    """
    if not can_act(ct):
        return False

    me = ct.get_position()
    core = get_core_pos(ct)
    radius = read_store(ct, SLOT_DEFENSE_RADIUS, core) or 3

    # Prefer healing damaged defenses first.
    if heal_adjacent(ct):
        return True

    # Candidate ring around core at ~radius.
    candidates: list[Position] = []
    for dx in range(-radius - 1, radius + 2):
        for dy in range(-radius - 1, radius + 2):
            if max(abs(dx), abs(dy)) < radius - 1:
                continue
            if abs(dx) + abs(dy) > radius + 2:
                continue
            p = Position(core.x + dx, core.y + dy)
            if 0 <= p.x < ct.get_map_width() and 0 <= p.y < ct.get_map_height():
                candidates.append(p)

    # Sort by adjacency to us, then distance from core.
    candidates.sort(key=lambda p: (0 if me.distance_squared(p) == 1 else 1, core.distance_squared(p)))

    gunners = count_nearby(ct, EntityType.GUNNER)
    sentinels = count_nearby(ct, EntityType.SENTINEL)

    for pos in candidates:
        if me.distance_squared(pos) != 1:
            continue
        face = facing_away(pos, core)

        # Gunner on the outer ring.
        if gunners < 4 and ct.can_build_gunner(pos, face) and can_afford_reserve(ct, ct.get_gunner_cost()[0], TI_RESERVE_LOW):
            ct.build_gunner(pos, face)
            return True

        # Sentinel one step closer to core than a gunner would be.
        if sentinels < 2 and gunners >= 1:
            if ct.can_build_sentinel(pos, face) and can_afford_reserve(ct, ct.get_sentinel_cost()[0], TI_RESERVE_HIGH):
                ct.build_sentinel(pos, face)
                return True

        # Barriers to block enemy approaches (cheap).
        if ct.can_build_barrier(pos) and can_afford_reserve(ct, ct.get_barrier_cost()[0], TI_RESERVE_LOW):
            # Don't wall ourselves in completely — skip tiles toward mid-map corridor.
            mid = mid_map(ct)
            if pos.distance_squared(mid) + 4 >= me.distance_squared(mid):
                ct.build_barrier(pos)
                return True

    return False


def build_attack_cluster(ct: Controller, stage: int) -> bool:
    """Forward gunner + sentinel nest used during attack wave stages 1–2."""
    if not can_act(ct):
        return False

    me = ct.get_position()
    core = get_core_pos(ct)
    enemy = estimate_enemy_core(ct, core)
    face = facing_toward(me, enemy)

    # Build on an orthogonal empty neighbor closer to the enemy.
    spots = sorted(
        orthogonal_neighbors(me),
        key=lambda p: p.distance_squared(enemy),
    )
    for pos in spots:
        if not (0 <= pos.x < ct.get_map_width() and 0 <= pos.y < ct.get_map_height()):
            continue
        if me.distance_squared(pos) != 1:
            continue
        if stage == 1 and ct.can_build_gunner(pos, face) and can_afford_reserve(ct, ct.get_gunner_cost()[0], 30):
            ct.build_gunner(pos, face)
            return True
        if stage == 2 and ct.can_build_sentinel(pos, face) and can_afford_reserve(ct, ct.get_sentinel_cost()[0], 40):
            ct.build_sentinel(pos, face)
            return True
    return False


def push_forward_turrets(ct: Controller) -> bool:
    """
    Stage 3–4 helper: heal forward turrets, optionally add another gunner, and
    keep advancing the attack front toward the enemy core.
    """
    if heal_adjacent(ct):
        return True
    core = get_core_pos(ct)
    stage = read_store(ct, SLOT_ATTACK_STAGE, core)
    if stage <= 2:
        return build_attack_cluster(ct, max(1, stage))
    # Stage 4: try a long-range sentinel facing enemy core.
    if stage >= 4:
        return build_attack_cluster(ct, 2)
    return build_attack_cluster(ct, 1)


def assign_role(ct: Controller) -> int:
    """
    Assign this builder a role from global-store conditions.

    Priority:
    - Need economy → harvester builder
    - Harvesters ≥ 3 and no defender yet → defender
    - Harvesters ≥ 4 and ≥ 2 turrets → attacker
    - Otherwise honour SLOT_ROLE_HINT, default harvester
    """
    core = get_core_pos(ct)
    harvesters = read_store(ct, SLOT_HARVESTER_COUNT, core) or count_nearby(ct, EntityType.HARVESTER)
    turrets = count_turrets(ct)
    hint = read_store(ct, SLOT_ROLE_HINT, core)

    # Local sticky role if already set on this Player instance.
    return_role = ROLE_HARVESTER

    if harvesters < DEFENSE_HARVESTER_GATE:
        return_role = ROLE_HARVESTER
    elif hint == ROLE_DEFENDER or (harvesters >= DEFENSE_HARVESTER_GATE and hint != ROLE_ATTACKER):
        # First eligible bot after gate becomes defender when hint says so.
        return_role = ROLE_DEFENDER if harvesters >= DEFENSE_HARVESTER_GATE else ROLE_HARVESTER
    if harvesters >= ATTACK_HARVESTER_GATE and turrets >= ATTACK_TURRET_GATE:
        if hint == ROLE_ATTACKER:
            return_role = ROLE_ATTACKER

    # If still default and economy is done, pick based on missing roles via hint.
    if return_role == ROLE_HARVESTER and harvesters >= TARGET_HARVESTERS:
        return_role = hint if hint in (ROLE_DEFENDER, ROLE_ATTACKER) else ROLE_DEFENDER

    return return_role


# ===========================================================================
# Core logic
# ===========================================================================

def run_core(player: "Player", ct: Controller) -> None:
    """
    Core each round:
    1. Publish core position + team stats into the global store
    2. Convert axionite → titanium for a dynamic ammo / spend buffer
    3. Spawn builders on a controlled schedule
    """
    core = ct.get_position()
    player.core_pos = core

    # --- Sense economy / threat ------------------------------------------------
    harvesters = count_nearby(ct, EntityType.HARVESTER)
    # Also count via nearby entities in case buildings query is limited.
    if harvesters == 0:
        for eid in ct.get_nearby_entities():
            try:
                if ct.get_entity_type(eid) == EntityType.HARVESTER and ct.get_team(eid) == ct.get_team():
                    harvesters += 1
            except Exception:
                pass

    gunners = count_nearby(ct, EntityType.GUNNER)
    sentinels = count_nearby(ct, EntityType.SENTINEL)
    turrets = gunners + sentinels + count_nearby(ct, EntityType.LAUNCHER)
    threat = enemy_near_core(ct, core)

    player.harvester_count = harvesters
    player.defense_ready = gunners >= 2 or (gunners >= 1 and sentinels >= 1)
    player.attack_ready = harvesters >= ATTACK_HARVESTER_GATE and turrets >= ATTACK_TURRET_GATE

    # Defense perimeter grows slightly once we have economy.
    radius = 4 if harvesters >= DEFENSE_HARVESTER_GATE else 3

    # Role hints for builders reading the store next round.
    if harvesters < DEFENSE_HARVESTER_GATE:
        role_hint = ROLE_HARVESTER
    elif not player.defense_ready:
        role_hint = ROLE_DEFENDER
    elif player.attack_ready:
        role_hint = ROLE_ATTACKER
    else:
        role_hint = ROLE_DEFENDER

    # Attack wave stage machine (core advances when conditions met).
    stage = read_store(ct, SLOT_ATTACK_STAGE, core)
    if player.attack_ready:
        if stage < 1:
            stage = 1
        # Nudge stage forward slowly so attackers can execute each phase.
        round_n = ct.get_current_round()
        if round_n % 40 == 0 and stage < 4:
            stage += 1

    # Detect redundancy flag from vision (splitter near core).
    redundancy = 1 if count_nearby(ct, EntityType.SPLITTER) > 0 else read_store(ct, SLOT_CONVEYOR_REDUNDANCY, core)

    # --- Publish global store in ONE marker (readable next round) --------------
    publish_state(ct, core, harvesters, role_hint, stage, radius, redundancy)

    # --- Dynamic ammo / titanium buffer via convert() --------------------------
    ti, ax = ct.get_global_resources()
    target_buffer = AMMO_BUFFER_HIGH if threat else AMMO_BUFFER_LOW
    # convert(amount) spends `amount` refined axionite → amount*4 titanium.
    if ax > 0 and ti < target_buffer:
        need_ti = target_buffer - ti
        # Each ax → 4 ti.
        convert_amt = min(ax, max(1, (need_ti + 3) // 4))
        # Under high threat convert more aggressively (40–60 ti worth).
        if threat:
            convert_amt = min(ax, max(convert_amt, 10))
        else:
            convert_amt = min(ax, max(1, min(convert_amt, 8)))
        try:
            ct.convert(convert_amt)
        except Exception:
            pass
    elif ax > 15 and ti < TI_RESERVE_HIGH:
        # Idle refine overflow → titanium for builds.
        try:
            ct.convert(min(ax - 5, 5))
        except Exception:
            pass

    # --- Controlled spawn schedule ---------------------------------------------
    # Early: spawn up to 3 quickly. Mid: 4th once economy exists. Never exceed MAX.
    want = 2
    if ct.get_current_round() > 5:
        want = 3
    if harvesters >= 2 and player.builders_spawned >= 3:
        want = MAX_BUILDERS
    if threat and player.builders_spawned < MAX_BUILDERS:
        want = MAX_BUILDERS

    if player.builders_spawned < want and can_act(ct):
        ti_now, _ = ct.get_global_resources()
        cost = ct.get_builder_bot_cost()[0]
        # Keep reserve before spawning late builders.
        reserve = 20 if player.builders_spawned < 3 else TI_RESERVE_LOW
        if ti_now - cost >= reserve or player.builders_spawned < 2:
            # Spawn on a free core tile (3×3 footprint).
            spots = [core] + [core.add(d) for d in ALL_DIRS]
            random.shuffle(spots)
            for spot in spots:
                if ct.can_spawn(spot):
                    ct.spawn_builder(spot)
                    player.builders_spawned += 1
                    break


# ===========================================================================
# Builder logic (roles)
# ===========================================================================

def run_harvester_builder(player: "Player", ct: Controller) -> None:
    """Find ore, build harvesters, pave conveyor chains toward the core."""
    core = get_core_pos(ct)
    ore = find_nearest_ore(ct)

    # Opportunistic heal if something is burning next to us.
    if heal_adjacent(ct):
        return

    if ore is not None:
        # Act on supply chain when in range; otherwise path there.
        if ct.get_position().distance_squared(ore) <= 2:
            if build_supply_chain(ct, ore):
                return
        moved, player.stuck = move_safely(ct, ore, player.stuck)
        if moved:
            # After moving, try to pave under / behind us toward core.
            build_supply_chain(ct, ore)
            return
        if player.stuck >= STUCK_ROUNDS:
            # Abandon this ore target locally; core/shared ore refreshes later.
            player.stuck = 0
            player.wander_target = None
            ore = None
    else:
        # Explore toward mid / away from core until ore is spotted.
        if player.wander_target is None or player.stuck >= STUCK_ROUNDS:
            mid = mid_map(ct)
            player.wander_target = Position(
                mid.x + random.randint(-5, 5),
                mid.y + random.randint(-5, 5),
            )
            player.stuck = 0
        moved, player.stuck = move_safely(ct, player.wander_target, player.stuck)
        if not moved and can_act(ct):
            # Pave in place toward core while stuck.
            me = ct.get_position()
            for d in CARDINALS:
                step = me.add(d)
                face = facing_toward(step, core)
                if ct.can_build_conveyor(step, face):
                    ct.build_conveyor(step, face)
                    break


def run_defender(player: "Player", ct: Controller) -> None:
    """Hold near core: gunners, sentinels, barriers, continuous healing."""
    core = get_core_pos(ct)
    radius = read_store(ct, SLOT_DEFENSE_RADIUS, core) or 3

    # Always try heal before building.
    if heal_adjacent(ct):
        return

    if build_defense_cluster(ct):
        return

    # Orbit the defense ring.
    me = ct.get_position()
    if me.distance_squared(core) < (radius - 1) ** 2 or me.distance_squared(core) > (radius + 1) ** 2:
        # Move onto the ring.
        # Target a cardinal point on the ring toward the enemy / mid.
        enemy = estimate_enemy_core(ct, core)
        ring = Position(
            core.x + max(-radius, min(radius, enemy.x - core.x)),
            core.y + max(-radius, min(radius, enemy.y - core.y)),
        )
        # Project to exact chebyshev radius.
        dx, dy = ring.x - core.x, ring.y - core.y
        if dx == 0 and dy == 0:
            ring = Position(core.x + radius, core.y)
        moved, player.stuck = move_safely(ct, ring, player.stuck)
        if moved:
            return

    # Micro-patrol along the ring when idle.
    if player.wander_target is None or player.stuck >= STUCK_ROUNDS:
        d = random.choice(CARDINALS)
        dx, dy = d.delta()
        player.wander_target = Position(core.x + dx * radius, core.y + dy * radius)
        player.stuck = 0
    move_safely(ct, player.wander_target, player.stuck)


def run_attacker(player: "Player", ct: Controller) -> None:
    """
    Attack wave stages:
      0 → reach mid map
      1 → build forward gunner
      2 → build sentinel behind gunner
      3 → heal turrets and push
      4 → sentinel snipes toward enemy core + sabotage
    """
    core = get_core_pos(ct)
    stage = read_store(ct, SLOT_ATTACK_STAGE, core)
    enemy = estimate_enemy_core(ct, core)
    mid = mid_map(ct)
    me = ct.get_position()

    # Sabotage opportunity always wins.
    if sabotage_enemy(ct):
        return

    # Local stage can lead the shared store when the attacker is far from core
    # (cannot safely rewrite the packed state marker out of vision).
    local_stage = max(stage, player.local_attack_stage or 0)

    if local_stage <= 0:
        target = mid
        if me.distance_squared(mid) <= 8:
            player.local_attack_stage = 1
            local_stage = 1
        else:
            move_safely(ct, target, player.stuck)
            return

    if local_stage == 1:
        if build_attack_cluster(ct, 1):
            player.local_attack_stage = 2
            return
        # Approach a forward tile between mid and enemy.
        fwd = Position((mid.x + enemy.x) // 2, (mid.y + enemy.y) // 2)
        move_safely(ct, fwd, player.stuck)
        return

    if local_stage == 2:
        if build_attack_cluster(ct, 2):
            player.local_attack_stage = 3
            return
        if push_forward_turrets(ct):
            return
        move_safely(ct, enemy, player.stuck)
        return

    if local_stage == 3:
        if push_forward_turrets(ct):
            return
        if heal_adjacent(ct):
            return
        # Creep forward.
        moved, player.stuck = move_safely(ct, enemy, player.stuck)
        if me.distance_squared(enemy) < 40:
            player.local_attack_stage = 4
        return

    # Stage 4+: snipe pressure + logistics raid.
    if heal_adjacent(ct):
        return
    if build_attack_cluster(ct, 2):
        return
    if sabotage_enemy(ct):
        return
    move_safely(ct, enemy, player.stuck)


def run_builder(player: "Player", ct: Controller) -> None:
    """Role dispatcher for builder bots."""
    if player.role is None:
        player.role = assign_role(ct)
        player.role_locked_round = ct.get_current_round()

    # Allow rare re-assignment if economy state changed dramatically early on.
    if ct.get_current_round() - (player.role_locked_round or 0) > 80:
        new_role = assign_role(ct)
        if new_role != player.role:
            player.role = new_role
            player.role_locked_round = ct.get_current_round()

    # Lay conveyor underfoot toward core when standing on empty (shouldn't happen)
    # — actually builders always need walkable tiles; ensure next steps in move_safely.

    if player.role == ROLE_DEFENDER:
        run_defender(player, ct)
    elif player.role == ROLE_ATTACKER:
        run_attacker(player, ct)
    else:
        run_harvester_builder(player, ct)


# ===========================================================================
# Turret logic
# ===========================================================================

def run_gunner(ct: Controller) -> None:
    """Fire automatically at get_gunner_target(); rotate if a better threat is off-axis."""
    if not can_act(ct):
        return

    target = None
    try:
        target = ct.get_gunner_target()
    except Exception:
        target = None

    if target is not None and ct.can_fire(target):
        ct.fire(target)
        return

    # If nothing on the forward ray, try rotating toward nearest enemy (costs 10 Ti).
    ti, _ = ct.get_global_resources()
    if ti < TI_RESERVE_HIGH:
        return

    me = ct.get_position()
    my_team = ct.get_team()
    best = None
    best_d = 10**9
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_team(eid) == my_team:
                continue
            et = ct.get_entity_type(eid)
            if et not in (EntityType.BUILDER_BOT, EntityType.GUNNER, EntityType.SENTINEL, EntityType.CORE, EntityType.BREACH):
                continue
            pos = ct.get_position(eid)
            d = me.distance_squared(pos)
            if d < best_d:
                best, best_d = pos, d
        except Exception:
            continue

    if best is None:
        return
    face = facing_toward(me, best)
    try:
        if ct.can_rotate(face):
            ct.rotate(face)
    except Exception:
        pass


def run_sentinel(ct: Controller) -> None:
    """Long-range line (±1) shots at the best valid enemy in the attack pattern."""
    if not can_act(ct):
        return

    me = ct.get_position()
    my_team = ct.get_team()
    best = None
    best_d = 10**9

    # Prefer geometric attack tiles that contain enemies.
    try:
        pattern = ct.get_attackable_tiles()
    except Exception:
        pattern = []

    for pos in pattern:
        bid = ct.get_tile_building_id(pos)
        bot = ct.get_tile_builder_bot_id(pos)
        victim_team = None
        if bot is not None:
            try:
                victim_team = ct.get_team(bot)
            except Exception:
                pass
        elif bid is not None:
            try:
                victim_team = ct.get_team(bid)
            except Exception:
                pass
        if victim_team is None or victim_team == my_team:
            continue
        d = me.distance_squared(pos)
        if d < best_d and ct.can_fire(pos):
            best, best_d = pos, d

    if best is not None:
        ct.fire(best)
        return

    # Fallback: scan nearby enemies and fire if legal.
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_team(eid) == my_team:
                continue
            pos = ct.get_position(eid)
            if ct.can_fire(pos):
                ct.fire(pos)
                return
        except Exception:
            continue


def run_launcher(ct: Controller) -> None:
    """
    Reposition builder bots for attack waves: throw an adjacent allied builder
    toward mid-map / enemy core when attack stage ≥ 1.
    """
    if not can_act(ct):
        return

    me = ct.get_position()
    my_team = ct.get_team()
    core = get_core_pos(ct)
    stage = read_store(ct, SLOT_ATTACK_STAGE, core)
    if stage < 1:
        return

    enemy = estimate_enemy_core(ct, core)
    dest = mid_map(ct) if stage < 3 else Position(
        (me.x + enemy.x) // 2,
        (me.y + enemy.y) // 2,
    )

    # Find adjacent allied builder.
    for d in ALL_DIRS:
        bpos = me.add(d)
        bot = ct.get_tile_builder_bot_id(bpos)
        if bot is None:
            continue
        try:
            if ct.get_team(bot) != my_team:
                continue
            if ct.get_entity_type(bot) != EntityType.BUILDER_BOT:
                continue
        except Exception:
            continue

        # Choose a passable landing tile near dest within launcher range.
        if ct.can_launch(bpos, dest):
            ct.launch(bpos, dest)
            return
        # Try nearby tiles around dest.
        for dd in CARDINALS:
            land = dest.add(dd)
            if ct.can_launch(bpos, land):
                ct.launch(bpos, land)
                return


def run_breach(ct: Controller) -> None:
    """Fire breach at the densest enemy cluster in cone if possible."""
    if not can_act(ct):
        return
    my_team = ct.get_team()
    for eid in ct.get_nearby_entities():
        try:
            if ct.get_team(eid) == my_team:
                continue
            pos = ct.get_position(eid)
            if ct.can_fire(pos):
                ct.fire(pos)
                return
        except Exception:
            continue


# ===========================================================================
# Player entry point
# ===========================================================================

class Player:
    """
    One instance per unit. Instance fields persist across rounds for that unit
    only — cross-unit coordination goes through the global store.
    """

    def __init__(self) -> None:
        # Core tracking
        self.builders_spawned = 0
        self.harvester_count = 0
        self.defense_ready = False
        self.attack_ready = False
        self.core_pos: Optional[Position] = None

        # Builder tracking
        self.role: Optional[int] = None
        self.role_locked_round: Optional[int] = None
        self.stuck = 0
        self.wander_target: Optional[Position] = None
        self.local_attack_stage = 0

    def run(self, ct: Controller) -> None:
        etype = ct.get_entity_type()

        if etype == EntityType.CORE:
            run_core(self, ct)
        elif etype == EntityType.BUILDER_BOT:
            run_builder(self, ct)
        elif etype == EntityType.GUNNER:
            run_gunner(ct)
        elif etype == EntityType.SENTINEL:
            run_sentinel(ct)
        elif etype == EntityType.LAUNCHER:
            run_launcher(ct)
        elif etype == EntityType.BREACH:
            run_breach(ct)
