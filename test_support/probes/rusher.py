"""Test opponent: the turret creep that the ranked teams actually run.

Not submission code. It exists because anti-rush changes cannot be measured
against v26 — v26 does not rush, so a counter to a rush scores exactly 50% in
that mirror. This bot reproduces the behaviour measured in 50 ranked replays:

* first gunner around turn 16 (v26's is turn 31);
* a turret planted within six tiles of the enemy core in ~all games, median
  turn 41;
* turrets aimed at the core, backed by a deep ammunition pool.

It keeps a token economy only so the creep stays funded. Use it as the
``baseline`` argument to ``automation/local_ab.py`` when testing defence.
"""

from __future__ import annotations

from fcode import Controller, Direction, EntityType, Environment, Position

CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)
FACINGS = tuple(d for d in Direction if d != Direction.CENTRE)

SLOT_CORE_X, SLOT_CORE_Y = 0, 1
SLOT_ENEMY_X, SLOT_ENEMY_Y = 2, 3

CREW = 5
MINERS = 2


def taxicab(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


def footprint(core: Position):
    return (
        core,
        Position(core.x + 1, core.y),
        Position(core.x, core.y + 1),
        Position(core.x + 1, core.y + 1),
    )


class Player:
    def __init__(self) -> None:
        self.spawned = 0
        self.index = None
        self.core = None
        self.enemy = None
        self.turrets = 0
        self.stuck = 0
        self.last = None

    def run(self, ct: Controller) -> None:
        try:
            kind = ct.get_entity_type()
            if kind == EntityType.CORE:
                self._core(ct)
            elif kind == EntityType.BUILDER_BOT:
                self._builder(ct)
            elif kind == EntityType.GUNNER:
                self._gunner(ct)
            elif kind == EntityType.SENTINEL:
                self._sentinel(ct)
        except Exception:
            return

    # ------------------------------------------------------------------

    def _core(self, ct: Controller) -> None:
        core = ct.get_position()
        ct.write_store(SLOT_CORE_X, core.x + 1)
        ct.write_store(SLOT_CORE_Y, core.y + 1)
        resources = ct.get_global_resources()

        if (
            self.spawned < CREW
            and ct.get_action_cooldown() == 0
            and resources >= ct.get_builder_bot_cost()
        ):
            for dy in range(-1, 3):
                for dx in range(-1, 3):
                    if 0 <= dx <= 1 and 0 <= dy <= 1:
                        continue
                    site = Position(core.x + dx, core.y + dy)
                    if ct.can_spawn(site):
                        ct.spawn_builder(site)
                        ct.write_store(4, self.spawned)
                        self.spawned += 1
                        return

        # A creep is worthless without shots to fire.
        want = 200 if ct.get_current_round() > 12 else 40
        amount = min(120, want - ct.get_global_ammo(), max(0, resources - 30))
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    # ------------------------------------------------------------------

    def _builder(self, ct: Controller) -> None:
        pos = ct.get_position()
        if self.core is None:
            x, y = ct.read_store(SLOT_CORE_X), ct.read_store(SLOT_CORE_Y)
            if not x or not y:
                return
            self.core = Position(x - 1, y - 1)
            self.index = ct.read_store(4)
        if self.enemy is None:
            stored = (ct.read_store(SLOT_ENEMY_X), ct.read_store(SLOT_ENEMY_Y))
            if stored[0] and stored[1]:
                self.enemy = Position(stored[0] - 1, stored[1] - 1)
            else:
                self.enemy = Position(
                    ct.get_map_width() - 2 - self.core.x,
                    ct.get_map_height() - 2 - self.core.y,
                )

        own = ct.get_team()
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) != own and ct.get_entity_type(entity) == EntityType.CORE:
                self.enemy = ct.get_position(entity)
                ct.write_store(SLOT_ENEMY_X, self.enemy.x + 1)
                ct.write_store(SLOT_ENEMY_Y, self.enemy.y + 1)

        # A couple of miners keep the creep funded; everyone else attacks.
        if self.index is not None and self.index < MINERS and self._mine(ct, pos):
            return

        target = min(footprint(self.enemy), key=lambda t: taxicab(pos, t))
        if self._plant(ct, pos, target):
            return
        self._advance(ct, pos, target)

    def _mine(self, ct: Controller, pos: Position) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        for direction in CARDINALS:
            tile = pos.add(direction)
            try:
                if (
                    ct.get_tile_env(tile) == Environment.ORE_TITANIUM
                    and ct.get_tile_building_id(tile) is None
                    and ct.can_build_harvester(tile)
                ):
                    ct.build_harvester(tile)
                    return True
            except Exception:
                continue
        return False

    def _plant(self, ct: Controller, pos: Position, target: Position) -> bool:
        """Aim a turret at the enemy core the moment the geometry allows it."""

        if ct.get_action_cooldown() != 0 or self.turrets >= 4:
            return False
        gap = taxicab(pos, target)
        if gap > 7:
            return False
        resources = ct.get_global_resources()
        for site in [pos.add(d) for d in CARDINALS]:
            if not (0 <= site.x < ct.get_map_width() and 0 <= site.y < ct.get_map_height()):
                continue
            aim = site.direction_to(target)
            if aim == Direction.CENTRE:
                continue
            for facing in (aim, aim.rotate_left(), aim.rotate_right()):
                if resources >= ct.get_sentinel_cost() and ct.can_fire_from(
                    site, facing, EntityType.SENTINEL, target
                ) and ct.can_build_sentinel(site, facing):
                    ct.build_sentinel(site, facing)
                    self.turrets += 1
                    return True
                if resources >= ct.get_gunner_cost() and ct.can_fire_from(
                    site, facing, EntityType.GUNNER, target
                ) and ct.can_build_gunner(site, facing):
                    ct.build_gunner(site, facing)
                    self.turrets += 1
                    return True
        return False

    def _advance(self, ct: Controller, pos: Position, target: Position) -> None:
        if pos == self.last:
            self.stuck += 1
        else:
            self.stuck = 0
        self.last = pos
        order = sorted(CARDINALS, key=lambda d: taxicab(pos.add(d), target))
        if self.stuck > 2:
            order = order[1:] + order[:1]
        for direction in order:
            if ct.can_move(direction):
                ct.move(direction)
                return
        # Blocked by a structure: shoot through it.
        if ct.get_action_cooldown() == 0:
            for direction in CARDINALS:
                tile = pos.add(direction)
                try:
                    building = ct.get_tile_building_id(tile)
                    if building is not None and ct.get_team(building) != ct.get_team():
                        if ct.can_fire(tile):
                            ct.fire(tile)
                            return
                except Exception:
                    continue

    # ------------------------------------------------------------------

    def _gunner(self, ct: Controller) -> None:
        target = ct.get_gunner_target()
        if target is not None and ct.can_fire(target):
            ct.fire(target)
            return
        known = (ct.read_store(SLOT_ENEMY_X), ct.read_store(SLOT_ENEMY_Y))
        if not (known[0] and known[1]):
            return
        aim = ct.get_position().direction_to(Position(known[0] - 1, known[1] - 1))
        if aim != Direction.CENTRE and ct.can_rotate(aim):
            ct.rotate(aim)

    def _sentinel(self, ct: Controller) -> None:
        own = ct.get_team()
        pos = ct.get_position()
        spots = [
            ct.get_position(e) for e in ct.get_nearby_entities() if ct.get_team(e) != own
        ]
        for spot in sorted(spots, key=lambda s: taxicab(pos, s)):
            if ct.can_fire(spot):
                ct.fire(spot)
                return
