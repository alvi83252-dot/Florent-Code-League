# Measured Fcode engine facts

Every statement here was produced by running a probe bot under `fcode run` and
reading back a log, not by inspecting engine source or any archived bot. The
probes are in `test_support/probes/`; each fact names the one that proves it.
Re-run them after any engine update.

Probes log through **stderr or a file** — bot `print()` to stdout is swallowed,
but `sys.stderr` and ordinary file writes both survive (`probe_telemetry.py`).
That is the whole debugging channel for a live bot.

## Costs scale with the team's living unit count

```
scale_percent = 100 + 20 * (get_unit_count() - 1)
cost = base_cost * scale_percent / 100
```

Measured with `probe_mechanics.py`: spawning builders one per round drove
`get_scale_percent()` 100 → 280 in lockstep with `get_unit_count()` 1 → 10.

**Units are builders, turrets, launchers and the core. Buildings — conveyor,
splitter, harvester, barrier — are not units and never raise the scale.** A
single extra builder makes every future conveyor and harvester 20% of base
dearer for the rest of the game, so a large early crew is self-defeating: at
10 units a conveyor costs 8 instead of 3 and a harvester 56 instead of 20.

Base costs: conveyor 3, splitter 6, barrier 3, harvester 20, gunner 20,
launcher 20, sentinel 30, builder 30.

## A unit may move or act in a round, never both

`probe_order.py` ran a single builder (so titanium never bound) trying
build-then-move for twelve rounds and move-then-build for twelve more. After a
build, `can_move` was false in all four directions; after a move,
`can_build_conveyor` was false on all four neighbours — even with the action
cooldown reading 0. Both cooldowns clear by the next round, so a builder acts
every round, but only once.

**Travel is therefore the dominant economic cost**: every step walked is a
structure not built. Laying a spur of length *m* costs roughly `3m + 2` rounds.

## A harvester earns nothing without a complete belt to the core

`probe_plan.py` executed three scripted layouts on `eider` seed 101:

| Layout | Titanium collected in 1000 rounds |
| --- | --- |
| Harvester alone on ore | **0** |
| Harvester + belt that stops short of the core | **0** |
| Harvester + belt running into the core | **2470** |

A connected harvester is worth **+2.5 titanium/round**, exactly doubling the
2.5/round passive income (`PASSIVE_TITANIUM_AMOUNT` 10 every 4 rounds).

**Conveyors accept input from any side and only output along their facing**, so
harvesters merge onto a shared trunk with no loss: two harvesters feeding one
belt measured 7.5/round total, perfectly additive. Splitters are not needed for
merging. Practical ceiling is about four harvesters per trunk, since each emits
one item per 4 rounds and a belt advances one tile per round.

**A harvester feeds an adjacent conveyor regardless of which team owns it, and
splits its output between competing outlets.** Measured on `eider` with fully
scripted plans (`probe_plan.py`, PLAN_A/PLAN_B), harvester on (11,8):

| Setup | Owner collected | Thief collected |
| --- | --- | --- |
| Owner belt only | 2470 | — |
| **No owner belt**, thief chain to thief core | **0** | **2460** |
| **Owner belt *and* thief chain** | **1240** | **1230** |

So one conveyor chain from an enemy harvester into our network takes **half**
that harvester's lifetime output, and all of it if the owner's own belt is
missing or cut.

Two conditions matter. The thief chain must actually **reach our core**: with a
dangling chain the stolen items jam on the first tile and the owner keeps 2410
of 2470, so denial without delivery is worth almost nothing. And the theft is
per-harvester, not per-tile — the split is between *outlets*, so a second thief
conveyor on the same harvester is not obviously additive (untested).

Consequence: the cheapest next harvester is the one needing the least *new*
belt, which makes trunk layout a Steiner-tree problem. Greedy nearest-attachment
to the existing tree is the standard heuristic and is what `submission` uses.

**A barrier can be built on an ore tile, and it denies that deposit.**
`probe_plan.py` places a barrier on `eider` (11,8) (`ok=True`); every later
`can_build_harvester` on the same tile returns False. The tile still reports a
building at rounds 20 and 60. Since a barrier is 3 titanium base and a
*building* (no unit-cost tax) while clearing it costs about fifteen builder
actions (30 HP at 2 damage a shot), walling a contested deposit is a very
favourable trade.

## The core is a 2x2 building with a 12-tile spawn ring

`get_position()` on the core returns the **north-west corner**; the footprint is
that tile plus (+1,0), (0,+1), (+1,+1) (`probe_mechanics.py` ring dump).
`can_spawn` is true exactly on the 12 tiles wrapping that block. Builders can
never step onto the core, so the belt tile that feeds it must be built from the
side — this is the single easiest bug to introduce and it silently zeroes the
whole economy.

## Turret attack patterns are straight lines, and sentinels cannot rotate

From `probe_turret.py` (`get_attackable_tiles_from`) and `probe_sentinel.py`:

| Turret | Pattern | Damage | Cooldown | Ammo/shot | HP |
| --- | --- | --- | --- | --- | --- |
| Gunner | 3 tiles along facing (2 diagonal) | 7 | 1 | 4 | 25 |
| Sentinel | 5 tiles along facing (4 diagonal) | 18 | 2 | 10 | 40 |
| Launcher | radius-5 disc, 88 tiles, facing ignored | — throws builders, not a weapon | | | 30 |

**A gunner can rotate (10 titanium, cooldown 1) and has `get_gunner_target()`;
a sentinel can do neither** — `can_rotate` is false in every direction and
`get_gunner_target()` raises. A sentinel's facing is fixed when it is built, so
it must be aimed correctly at build time. That is why strong opponents walk a
builder up to the core and plant sentinels adjacent to it, pointed inward.

**A gunner's ray is blocked by any building or builder; a sentinel's ray
pierces them** (`probe_block.py`: with two occupied tiles in the lane,
`can_fire_from` stays true for `SENTINEL` and turns false for `GUNNER`). So a
barrier screens gunner fire but is useless against a sentinel -- the only
answers to a sentinel are killing it or out-repairing it. Walls block but
cannot be targeted. The 12-tile ring around the core therefore intersects every straight
line into it, so a complete ring of barriers denies both adjacent turret sites
and firing lanes — but see the caveat in `cleanroom_v2/README.md`: fortification
alone measured worse than no defence at all, because an attacker only has to
punch one hole.

**Builder attacks damage buildings only** ("only damage the building on it"),
so builders cannot kill an enemy gunner or sentinel. Removing enemy turrets
requires turrets of our own.

## Win conditions

Games end on core destruction, or at turn 1000 on stored titanium. An idle-vs-idle
match ended `titanium_stored` on the **current balance**, not lifetime collected,
so titanium hoarded at the buzzer counts. In practice 59 of 60 local games
against the submitted baseline ended by core destruction, median turn 177.
