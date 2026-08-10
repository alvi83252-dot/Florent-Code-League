"""Test opponent: the barrier blockade the top-ranked teams actually run.

Not submission code.  It exists because the defect it is built to expose does
not occur in a mirror.  Measured across 25 ranked replays against the top five
(sporks, Pantheon, Pivot, Lorem Ipsum, not_adgato), the opponents placed 19.0
barriers a game -- 41% of them within three tiles of *our* core, 58% more in
our half, and 1% in their own, at a median turn of 250.  v46 answered that by
spending 26% of every point of damage it dealt on those walls, against 5%
reaching their core.  A v46 mirror places 2.5 barriers a game, so the whole
exchange is invisible there and a local A/B scores the fix at chance.

This bot reproduces the signature and nothing else it does not need:

* a compounding economy -- keep taking new deposits all game, not a fixed
  installation (theirs went 3.3 harvesters at turn 30 to 6.8 by turn 250);
* a standing wall crew that plants barriers around the enemy core from the
  midgame onwards, replacing them as they are destroyed;
* turrets aimed at the enemy core, kept fed (88% of their shots hit ours).

Use it as the ``baseline`` argument to ``automation/local_ab.py`` or as
``--opponent`` to ``automation/local_replays.py`` when testing fire discipline
or economy persistence.
"""

from __future__ import annotations

from fcode import Controller, Direction, EntityType, Environment, Position

CARDINALS = (Direction.NORTH, Direction.EAST, Direction.SOUTH, Direction.WEST)

SLOT_CORE_X, SLOT_CORE_Y = 0, 1
SLOT_ENEMY_X, SLOT_ENEMY_Y = 2, 3
SLOT_INDEX = 4

CREW = 6
# Four of six keep taking deposits for the whole game; the rest wall and press.
# Their measured Harvester curve climbs all game, so the mining crew never
# converts to anything else.
MINERS = 4
# Round from which the wall crew leaves home.  Their median barrier lands at
# turn 250, but the crew has to walk there first.
BLOCKADE_ROUND = 60
# How close to the enemy core a barrier counts as blockade rather than scenery.
BLOCKADE_RADIUS = 3
WALL_BUDGET = 26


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
        self.walls = 0
        self.stuck = 0
        self.last = None
        self.route: list[Position] = []
        self.pending: tuple[Position, Direction, bool] | None = None

    def run(self, ct: Controller) -> None:
        try:
            kind = ct.get_entity_type()
            if kind == EntityType.CORE:
                self._core(ct)
            elif kind == EntityType.BUILDER_BOT:
                self._builder(ct)
            elif kind in (EntityType.GUNNER, EntityType.SENTINEL):
                self._turret(ct)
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
                        ct.write_store(SLOT_INDEX, self.spawned)
                        self.spawned += 1
                        return

        # Keep the turrets fed but never at the price of the next deposit.
        want = 120 if ct.get_current_round() > 20 else 24
        amount = min(80, want - ct.get_global_ammo(), max(0, resources - 60))
        if amount > 0 and ct.can_convert_ammo(amount):
            ct.convert_ammo(amount)

    # ------------------------------------------------------------------

    def _locate(self, ct: Controller) -> bool:
        if self.core is None:
            x, y = ct.read_store(SLOT_CORE_X), ct.read_store(SLOT_CORE_Y)
            if not x or not y:
                return False
            self.core = Position(x - 1, y - 1)
            self.index = ct.read_store(SLOT_INDEX)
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
            if (
                ct.get_team(entity) != own
                and ct.get_entity_type(entity) == EntityType.CORE
            ):
                self.enemy = ct.get_position(entity)
                ct.write_store(SLOT_ENEMY_X, self.enemy.x + 1)
                ct.write_store(SLOT_ENEMY_Y, self.enemy.y + 1)
        return True

    def _builder(self, ct: Controller) -> None:
        if not self._locate(ct):
            return
        pos = ct.get_position()
        round_number = ct.get_current_round()

        if self.index is not None and self.index < MINERS:
            if self._lay_route(ct, pos):
                return
            if self._mine(ct, pos):
                return
            ore = self._nearest_ore(ct, pos)
            if ore is not None:
                self._advance(ct, pos, ore)
                return
            self._advance(ct, pos, self.core)
            return

        if round_number < BLOCKADE_ROUND:
            # Before the blockade opens, the wall crew mines like everyone
            # else.  Their economy is still growing at this point.
            if self._lay_route(ct, pos):
                return
            if self._mine(ct, pos):
                return
            ore = self._nearest_ore(ct, pos)
            if ore is not None:
                self._advance(ct, pos, ore)
                return

        target = min(footprint(self.enemy), key=lambda t: taxicab(pos, t))
        if self._plant_turret(ct, pos, target):
            return
        if self._plant_wall(ct, pos):
            return
        self._advance(ct, pos, target)

    # ------------------------------------------------------------------

    def _nearest_ore(self, ct: Controller, pos: Position) -> Position | None:
        best = None
        best_gap = 10**9
        width, height = ct.get_map_width(), ct.get_map_height()
        for dx in range(-9, 10):
            for dy in range(-9, 10):
                tile = Position(pos.x + dx, pos.y + dy)
                if not (0 <= tile.x < width and 0 <= tile.y < height):
                    continue
                try:
                    if not ct.is_in_vision(tile):
                        continue
                    if ct.get_tile_env(tile) != Environment.ORE_TITANIUM:
                        continue
                    if ct.get_tile_building_id(tile) is not None:
                        continue
                except Exception:
                    continue
                gap = taxicab(pos, tile)
                if gap < best_gap:
                    best_gap, best = gap, tile
        return best

    def _mine(self, ct: Controller, pos: Position) -> bool:
        if ct.get_action_cooldown() != 0:
            return False
        if ct.get_global_resources() < ct.get_harvester_cost() + 3 * ct.get_conveyor_cost():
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
                    # Walk the belt home from here.
                    self.route = [pos]
                    self.pending = None
                    return True
            except Exception:
                continue
        return False

    def _lay_route(self, ct: Controller, pos: Position) -> bool:
        """Walk home dropping a belt on each tile *behind* us.

        The link that matters is the first one: a Harvester feeds only the
        conveyors orthogonally adjacent to it, and the builder is standing on
        that tile when it builds.  So the belt has to be laid behind, one tile
        at a time -- step off, then build on the square just vacated facing the
        way we went.  Building ahead instead leaves the ore-adjacent square
        empty and the whole lane delivers nothing.
        """

        if not self.route:
            return False
        home = footprint(self.core)

        if self.pending is not None and ct.get_action_cooldown() == 0:
            tile, facing, last = self.pending
            self.pending = None
            try:
                if ct.can_build_conveyor(tile, facing):
                    ct.build_conveyor(tile, facing)
                    if last:
                        self.route = []
                    return True
            except Exception:
                pass

        gap = min(taxicab(pos, tile) for tile in home)
        if gap <= 1:
            # On the doorstep.  The final belt goes on the square we are
            # standing on and must point *into* the Core, so step aside first
            # and queue that exact link -- a lane that stops one tile short
            # delivers nothing at all, which is how this probe first scored a
            # flat zero titanium collected across every map.
            door = min(home, key=lambda t: taxicab(pos, t))
            self.pending = (pos, pos.direction_to(door), True)
            for direction in CARDINALS:
                if ct.can_move(direction):
                    ct.move(direction)
                    return True
            self.pending = None
            self.route = []
            return False

        before = pos
        self._advance(ct, pos, self.core)
        moved = ct.get_position()
        if moved != before:
            self.pending = (before, before.direction_to(moved), False)
        return True

    def _plant_wall(self, ct: Controller, pos: Position) -> bool:
        if ct.get_action_cooldown() != 0 or self.walls >= WALL_BUDGET:
            return False
        if taxicab(pos, self.enemy) > BLOCKADE_RADIUS + 4:
            return False
        if ct.get_global_resources() < ct.get_barrier_cost() + 10:
            return False
        for direction in CARDINALS:
            site = pos.add(direction)
            if taxicab(site, self.enemy) > BLOCKADE_RADIUS + 2:
                continue
            try:
                if ct.can_build_barrier(site):
                    ct.build_barrier(site)
                    self.walls += 1
                    return True
            except Exception:
                continue
        return False

    def _plant_turret(self, ct: Controller, pos: Position, target: Position) -> bool:
        if ct.get_action_cooldown() != 0 or self.turrets >= 3:
            return False
        if taxicab(pos, target) > 7:
            return False
        resources = ct.get_global_resources()
        for site in [pos.add(d) for d in CARDINALS]:
            if not (
                0 <= site.x < ct.get_map_width() and 0 <= site.y < ct.get_map_height()
            ):
                continue
            aim = site.direction_to(target)
            if aim == Direction.CENTRE:
                continue
            for facing in (aim, aim.rotate_left(), aim.rotate_right()):
                try:
                    if (
                        resources >= ct.get_sentinel_cost() + 40
                        and ct.can_fire_from(site, facing, EntityType.SENTINEL, target)
                        and ct.can_build_sentinel(site, facing)
                    ):
                        ct.build_sentinel(site, facing)
                        self.turrets += 1
                        return True
                    if (
                        resources >= ct.get_gunner_cost() + 20
                        and ct.can_fire_from(site, facing, EntityType.GUNNER, target)
                        and ct.can_build_gunner(site, facing)
                    ):
                        ct.build_gunner(site, facing)
                        self.turrets += 1
                        return True
                except Exception:
                    continue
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

    def _turret(self, ct: Controller) -> None:
        own = ct.get_team()
        pos = ct.get_position()
        best = None
        best_rank = -1
        for entity in ct.get_nearby_entities():
            if ct.get_team(entity) == own:
                continue
            spot = ct.get_position(entity)
            kind = ct.get_entity_type(entity)
            # They shoot the core: 88% of their measured hits landed on ours.
            rank = {
                EntityType.CORE: 100,
                EntityType.GUNNER: 60,
                EntityType.SENTINEL: 60,
                EntityType.HARVESTER: 40,
                EntityType.BUILDER_BOT: 35,
                EntityType.CONVEYOR: 20,
            }.get(kind, 1)
            try:
                if not ct.can_fire(spot):
                    continue
            except Exception:
                continue
            if rank > best_rank:
                best_rank, best = rank, spot
        if best is not None:
            ct.fire(best)
            return
        known = (ct.read_store(SLOT_ENEMY_X), ct.read_store(SLOT_ENEMY_Y))
        if known[0] and known[1]:
            aim = pos.direction_to(Position(known[0] - 1, known[1] - 1))
            if aim != Direction.CENTRE and ct.can_rotate(aim):
                ct.rotate(aim)
