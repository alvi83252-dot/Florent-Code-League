#!/usr/bin/env python3
"""Inventory the tunable numbers in the bot and classify how brittle each is.

A hardcoded number is only a defect when the game already knows the answer, or
when it silently means different things on different boards or at different
points on the cost-scaling curve.  Sorting them by *that* test, rather than by
whether they happen to be spelled in capitals, is the point of this report:

  ENGINE      an exact engine fact.  ``fcode.GameConstants`` exports these, so
              writing the number out by hand is a copy that can go stale.
  UNSCALED    an absolute titanium figure added to a cost that *is* scaled.
              Costs run 100% + 20% per living unit, so a flat "+10" is half a
              Harvester in the opening and a fifth of one by the midgame: the
              protection it provides erodes exactly as the game gets tighter.
  UNSCALED_XY a distance or area threshold that does not scale with the board.
              The maps here run from 20x20 to 40x40; eighteen tiles is most of
              a small board and a third of a large one.
  MEASURED    a value with a recorded experiment behind it.  These are evidence
              and must not be "cleaned up" on aesthetic grounds -- re-deriving
              ATTACK_GUNNER_RESERVE would undo a measured 70 -> 20 result.
  STRUCTURAL  an identifier: store slot, phase, persona, direction table.
              Not a tunable at all.

Also flags bare numeric literals that appear three or more times, because a
threshold repeated at six call sites with no name is the case where the copies
drift apart.

    python3 automation/constant_audit.py [path]
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STRUCTURAL = re.compile(r"^(SLOT_|PHASE_|PERSONA_|CLAIM_SLOTS|CARDINALS|ALL_DIRECTIONS|DIR_FROM_DELTA)")

# Constants with a recorded experiment in INSTRUCTIONS.md or an inline comment
# citing a measurement.  Listed explicitly so the report never invites someone
# to refactor away a result.
MEASURED = {
    "ATTACK_GUNNER_RESERVE": "70 -> 20; the escort was never affordable at 70",
    "LANE_CUT_ROUND": "RAID_ROUND(70) -> 24; their network is 24 transports by turn 60",
    "ROUTE_STALE_ROUNDS": "45 -> 8; severed lanes went unnoticed for 45 rounds",
    "ARMED_AMMO_FLOOR": "0 -> 60; 60.1% of armed turn-slices held under one shot",
    "OWED_SEAL_ROUNDS": "seal latency, median 6 turns -> 1",
    "EXPANSION_CONVEYORS": "perimeter-scaled 5-10 -> 3; 79% of arrivals were refused",
    "TURRET_AMMO_ESCORT": "37.1% of turrets never fired without an ammunition escort",
}

# Exact functions of engine facts.  Value is the expression that derives them.
ENGINE_DERIVED = {
    "TURRET_INCOME_FLOOR": "PASSIVE_TITANIUM_AMOUNT / PASSIVE_TITANIUM_INTERVAL, twice over",
    "BUILDER_FINISH_HP": "BUILDER_BOT_ATTACK_DAMAGE x a tolerable number of turns",
    "TURRET_FORWARD_RANGE": "gunner range + 1, from GUNNER firing geometry",
}

UNSCALED_TITANIUM = {"ATTACK_GUNNER_RESERVE"}
UNSCALED_DISTANCE: set[str] = set()

# Board-relative ratios and values derived from GameConstants: fixed.
DERIVED = {
    "PASSIVE_INCOME_RATE": "GameConstants.PASSIVE_TITANIUM_*",
    "TURRET_INCOME_FLOOR": "PASSIVE_INCOME_RATE x 3 - 0.5",
    "BUILDER_FINISH_HP": "GameConstants.BUILDER_BOT_ATTACK_DAMAGE x 4",
    "SUPPLY_WALL_RESERVE_CONVEYORS": "x get_conveyor_cost() at each site",
    "RAID_GUARD_CORE_RADIUS_RATIO": "x _board_distance()",
    "DENIAL_WALK_LIMIT_RATIO": "x _board_distance()",
    "SEAL_WALK_LIMIT_RATIO": "x _board_distance()",
    "LANE_WALK_LIMIT_RATIO": "x _board_distance()",
    "MEDIC_RECALL_RANGE_RATIO": "x _board_distance()",
    "EXPANSION_CONVEYORS": "x get_conveyor_cost() at each site",
}


def classify(name: str) -> tuple[str, str]:
    if name in DERIVED:
        return "DERIVED", DERIVED[name]
    if STRUCTURAL.match(name):
        return "STRUCTURAL", ""
    if name in ENGINE_DERIVED:
        return "ENGINE", ENGINE_DERIVED[name]
    if name in UNSCALED_TITANIUM:
        return "UNSCALED", "absolute titanium added to a cost-scaled price"
    if name in UNSCALED_DISTANCE:
        return "UNSCALED_XY", "fixed tile distance on boards from 20x20 to 40x40"
    if name in MEASURED:
        return "MEASURED", MEASURED[name]
    return "MEASURED", "no recorded experiment -- treat as unverified tuning"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", default=str(ROOT / "submission" / "main.py"))
    parser.add_argument("--repeats", type=int, default=3)
    arguments = parser.parse_args()

    source = Path(arguments.path).read_text()
    tree = ast.parse(source)

    buckets: dict[str, list[tuple[str, str, str]]] = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name) or not target.id.isupper():
            continue
        try:
            value = ast.literal_eval(node.value)
        except ValueError:
            value = "<expr>"
        if isinstance(value, (tuple, dict)):
            value = f"<{type(value).__name__}>"
        kind, note = classify(target.id)
        buckets.setdefault(kind, []).append((target.id, str(value), note))

    order = ["UNSCALED", "UNSCALED_XY", "ENGINE", "MEASURED", "DERIVED", "STRUCTURAL"]
    for kind in order:
        rows = buckets.get(kind, [])
        if not rows:
            continue
        print(f"\n== {kind} ({len(rows)}) ==")
        for name, value, note in rows:
            print(f"  {name:<26}{value:<8}{note}")

    # Bare literals repeated across call sites.  Skip the ones that are almost
    # always structural (0, 1, 2) and would drown the signal.
    literals: Counter[int] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for operand in node.comparators:
                if isinstance(operand, ast.Constant) and isinstance(operand.value, int):
                    if abs(operand.value) > 2:
                        literals[operand.value] += 1
    repeated = [(v, n) for v, n in literals.items() if n >= arguments.repeats]
    if repeated:
        print(f"\n== UNNAMED, repeated {arguments.repeats}+ times in comparisons ==")
        for value, count in sorted(repeated, key=lambda item: -item[1]):
            print(f"  {value:<8}{count} call sites")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
