"""Generate ``test_support/probes/besieger.py`` -- the Core-siege referee.

Not submission code.  This is a measurement instrument.

Why it is generated from ``submission/main.py`` rather than written fresh:
the two existing creeps both fail for the same reason, and it is not their
siege.  Measured over 60 paired games each, ``rusher.py`` collects **0.0**
titanium a game and ``waller.py`` a median 850 over 203 turns -- barely above
the 2.5/round passive income.  Neither ever completes a belt to its Core, so
neither can fund a siege, and v50 beats both 60-0 while an ablation with all
of its Core defence deleted *also* beats both 60-0.  A creep that cannot pay
for turrets cannot referee a defence.

The ranked opponents that actually kill us have a compounding economy *and* a
siege.  The cheapest correct way to get the first is to reuse the one economy
in this repository that is known to work, so this graft is v50 plus a siege
crew: named personas stop doing economy and instead walk to the enemy Core and
plant turrets with a verified ray on it, for the whole game.

The profile it is tuned against, measured over the 100 ranked games of
I42/I45 (see INSTRUCTIONS.md I46):

    enemy Gunners planted                  14.82/game
      within chebyshev 4 of our Core        7.89
    enemy Sentinels planted                 1.20/game
    first enemy turret within 8 of Core     median turn 17, 99/100 games

Usage:

    python3.13 test_support/make_besieger.py [--crew vanguard,warden]
                                             [--radius 8] [--start 0]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "submission" / "main.py"
TARGET = ROOT / "test_support" / "probes" / "besieger.py"

ROLE_NAMES = {
    "cartographer": "PERSONA_CARTOGRAPHER",
    "courier": "PERSONA_COURIER",
    "miner": "PERSONA_MINER",
    "warden": "PERSONA_WARDEN",
    "vanguard": "PERSONA_VANGUARD",
}

CONSTANT_ANCHOR = "PERSONA_VANGUARD = 4\n"

CONSTANTS = """
# --- siege graft -----------------------------------------------------------
# Personas that abandon the economy and besiege the enemy Core all game.
SIEGE_ROLES = ({roles},)
# Chebyshev band from the enemy Core inside which a siege Builder stops
# walking and starts looking for a firing square.
SIEGE_RADIUS = {radius}
# Round from which the siege crew leaves home.  The ranked profile puts the
# first turret within 8 tiles of the defender's Core at median turn 17, so
# the crew departs immediately and the walk itself supplies the delay.
SIEGE_START_ROUND = {start}
# A besieger keeps this much titanium for its economy and spends the rest on
# turrets.  It is not trying to win an economic game, only to stay funded.
SIEGE_RESERVE = {reserve}
# Sentinels a single siege Builder may ever plant.  The ranked profile is 94%
# Gunners (14.82 against 1.20), and an uncapped fallback plants a Sentinel
# every time the Core sits at range 4-5 where a Gunner's 3-tile ray cannot
# reach -- which produced 10.35 a game and a siege that does not resemble the
# one being reproduced.  Capping it makes the Builder walk closer instead.
SIEGE_SENTINEL_CAP = {sentinel_cap}
# Whether the siege crew returns to the unmodified defensive stack while its
# own Core is under a live threat lease.
HOME_GUARD = {home_guard}
"""

METHOD_ANCHOR = "    def _run_builder(self, ct: Controller) -> None:\n"

METHODS = '''    # ------------------------------------------------------------------
    # Siege graft (measurement instrument only -- never submission code)
    # ------------------------------------------------------------------

    # Per-Builder Sentinel budget.  Declared lazily so the graft needs no
    # edit to ``__init__``.
    siege_sentinels = 0

    def _siege_chebyshev(self, a: Position, b: Position) -> int:
        return max(abs(a.x - b.x), abs(a.y - b.y))

    def _siege_targets(self, ct: Controller) -> tuple[Position, ...]:
        """The enemy Core footprint, from the shared coordinate or symmetry.

        Waiting for a scout to confirm the Core would put the first turret
        far later than the measured median turn 17, so an unconfirmed
        rotational guess is used until real vision replaces it.
        """

        enemy = self.enemy_core
        if enemy is None and self.core_pos is not None:
            mirror = Position(
                self.width - 2 - self.core_pos.x,
                self.height - 2 - self.core_pos.y,
            )
            if self._in_bounds(mirror):
                enemy = mirror
        if enemy is None:
            return ()
        return tuple(tile for tile in core_tiles(enemy) if self._in_bounds(tile))

    def _try_plant_siege_turret(
        self, ct: Controller, pos: Position, targets: tuple[Position, ...]
    ) -> bool:
        """Plant the cheapest turret that has a verified ray on the Core.

        Gunner first: it is 94% of the measured ranked siege, is the cheaper
        unit, and can rotate afterwards.  Sentinel is the range and piercing
        fallback, which the profile shows at 1.2 a game.
        """

        if ct.get_action_cooldown() != 0:
            return False
        resources = ct.get_global_resources() - SIEGE_RESERVE
        gunner_cost = ct.get_gunner_cost()
        sentinel_cost = ct.get_sentinel_cost()
        if resources < min(gunner_cost, sentinel_cost):
            return False
        best: tuple[int, int, int, Position, Direction, EntityType] | None = None
        for move_direction in CARDINALS:
            site = pos.add(move_direction)
            if not self._in_bounds(site):
                continue
            for target in targets:
                facing = site.direction_to(target)
                if facing == Direction.CENTRE:
                    continue
                try:
                    if (
                        resources >= gunner_cost
                        and ct.can_fire_from(
                            site, facing, EntityType.GUNNER, target
                        )
                        and ct.can_build_gunner(site, facing)
                    ):
                        kind, rank = EntityType.GUNNER, 0
                    elif (
                        self.siege_sentinels < SIEGE_SENTINEL_CAP
                        and resources >= sentinel_cost
                        and ct.can_fire_from(
                            site, facing, EntityType.SENTINEL, target
                        )
                        and ct.can_build_sentinel(site, facing)
                    ):
                        kind, rank = EntityType.SENTINEL, 1
                    else:
                        continue
                except Exception:
                    continue
                candidate = (
                    rank,
                    self._siege_chebyshev(site, target),
                    self._oriented_position_key(site),
                    site,
                    facing,
                    kind,
                )
                if best is None or candidate[:3] < best[:3]:
                    best = candidate
        if best is None:
            return False
        _, _, _, site, facing, kind = best
        if kind == EntityType.GUNNER:
            ct.build_gunner(site, facing)
        else:
            ct.build_sentinel(site, facing)
            self.siege_sentinels += 1
        # A planted turret is worthless dry, and this crew plants all game.
        ct.write_store(SLOT_AMMO_REQUEST, ct.get_current_round() + 24)
        return True

    def _try_siege_demolish(self, ct: Controller, pos: Position) -> bool:
        """Chew an adjacent enemy building rather than idle against a wall."""

        if ct.get_action_cooldown() != 0:
            return False
        own_team = ct.get_team()
        for move_direction in CARDINALS:
            tile = pos.add(move_direction)
            if not self._in_bounds(tile):
                continue
            try:
                building = ct.get_tile_building_id(tile)
                if building is None or ct.get_team(building) == own_team:
                    continue
                if ct.can_fire(tile):
                    ct.fire(tile)
                    return True
            except Exception:
                continue
        return False

    def _run_siege_builder(self, ct: Controller, pos: Position) -> bool:
        """Walk to the enemy Core and keep planting turrets aimed at it."""

        if ct.get_current_round() < SIEGE_START_ROUND:
            return False
        # A creep that besieges but never defends is not the opponent being
        # reproduced, and it corrupts the measurement: with its own Core
        # undefended the game becomes a race, and a *defence-ablated* bot
        # scored 63-70% against the first two versions of this creep purely
        # by killing it first.  The ranked teams both siege and hold.  While
        # the home Core is under a live threat the crew falls through to the
        # unmodified v50 stack, which already defends, rather than
        # duplicating a second defence here.
        if HOME_GUARD and ct.read_store(SLOT_THREAT) >= ct.get_current_round() > 0:
            return False
        targets = self._siege_targets(ct)
        if not targets:
            return False
        goal = min(targets, key=lambda tile: manhattan(pos, tile))
        if self._siege_chebyshev(pos, goal) <= SIEGE_RADIUS:
            if self._try_plant_siege_turret(ct, pos, targets):
                return True
            # Inside the band with no legal firing square: clear whatever is
            # in the way before stepping, so the crew never deadlocks against
            # the defender's own belt.
            if self._siege_chebyshev(pos, goal) <= 2 and self._try_siege_demolish(
                ct, pos
            ):
                return True
        self._move_toward(ct, pos, goal)
        return True

'''

DISPATCH_ANCHOR = """        round_number = ct.get_current_round()
        offence_release = self._offence_release_round()
        phase = ct.read_store(SLOT_PHASE)
"""

DISPATCH = """        # --- siege graft: named personas never return to the economy -------
        if self.role in SIEGE_ROLES and self._run_siege_builder(ct, pos):
            return

"""


def insert_once(source: str, anchor: str, addition: str, *, before: bool) -> str:
    if source.count(anchor) != 1:
        raise SystemExit(
            f"anchor is not unique ({source.count(anchor)} matches): {anchor!r:.60}"
        )
    replacement = addition + anchor if before else anchor + addition
    return source.replace(anchor, replacement)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crew",
        default="vanguard,warden",
        help="comma-separated personas that besiege instead of mining",
    )
    parser.add_argument("--radius", type=int, default=8)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--reserve", type=int, default=0)
    parser.add_argument("--sentinel-cap", type=int, default=1)
    parser.add_argument(
        "--no-home-guard", dest="home_guard", action="store_false",
        help="let the siege crew ignore its own Core (corrupts the measurement)",
    )
    parser.add_argument("--out", type=Path, default=TARGET)
    args = parser.parse_args()

    roles = []
    for name in args.crew.split(","):
        name = name.strip().lower()
        if name not in ROLE_NAMES:
            parser.error(f"unknown persona {name!r}; pick from {sorted(ROLE_NAMES)}")
        roles.append(ROLE_NAMES[name])

    source = SOURCE.read_text()
    source = insert_once(
        source,
        CONSTANT_ANCHOR,
        CONSTANTS.format(
            roles=", ".join(roles),
            radius=args.radius,
            start=args.start,
            reserve=args.reserve,
            sentinel_cap=args.sentinel_cap,
            home_guard=args.home_guard,
        ),
        before=False,
    )
    source = insert_once(source, METHOD_ANCHOR, METHODS, before=True)
    source = insert_once(source, DISPATCH_ANCHOR, DISPATCH, before=False)

    banner = (
        "# BESIEGER -- generated by test_support/make_besieger.py.\n"
        f"# v50 economy + a siege crew ({args.crew}), radius {args.radius},\n"
        f"# from round {args.start}, reserve {args.reserve},\n"
        f"# sentinel cap {args.sentinel_cap} per Builder, "
        f"home guard {args.home_guard}.\n"
        "# A measurement instrument only.  Never submit this file.\n"
    )
    args.out.write_text(banner + source)
    try:
        shown = args.out.resolve().relative_to(ROOT)
    except ValueError:
        shown = args.out
    print(f"{shown}  crew={args.crew} radius={args.radius}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
