# v26 against the top of the ladder — what is wrong and what to change

Evidence base: **250 official games** against ranked opponents.

| Cohort | Games | Result |
| --- | --- | --- |
| Fresh v26 benchmark vs ranks 1–9 (`analysis_data/bench_v26_p1`, `_p2`) | 50 | **2W–48L (4%)** |
| Historical cohorts, v21–v26 vs ranks 1–10 (`analysis_data/top_ten*`) | 200 | 21W–179L (10.5%) |

Produced with `automation/bench_analysis.py`, which re-parses every replay and
reports our side against theirs *in the same game*, so map and seat cancel.
Engine mechanics referenced here were measured directly — see
`test_support/ENGINE_FACTS.md`.

---

## 1. The single clearest fact: we stop growing at turn 75, they never do

Median entity count (all buildings and units) per side:

| Turn | 25 | 50 | 75 | 100 | 150 | 200 | 300 | 500 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **us** | 22 | 30 | 33 | 35 | 34 | 37 | 34 | 36 |
| **them** | 20 | 29 | 38 | 43 | 49 | 67 | 87 | 99 |

We are *ahead* at turn 25 and level at 50. From turn 75 our base is flat for the
rest of the game while theirs triples.

**This is not an internal cap.** In v26-vs-v26 mirror matches the same bot
reaches 54 entities on eider and 130 on snowflake. The flatline only happens
against ranked opponents, so it is imposed on us — we are being ground down
exactly as fast as we rebuild.

Titanium follows the same shape: level to turn 50 (210 vs 230), then 440 vs 640
at turn 100 and 880 vs 1895 at turn 200.

## 2. The mechanism: we lose our economy and they keep theirs

Per game, placed → removed → final, with the fraction kept:

| | ours placed | removed | final | **keep** | theirs placed | removed | final | **keep** |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| builder | 7.3 | 3.8 | 3.5 | **48%** | 8.7 | 1.1 | 7.6 | **87%** |
| harvester | 6.9 | 4.1 | 2.8 | **40%** | 8.5 | 1.1 | 7.4 | **87%** |
| conveyor | 29.4 | 12.2 | 17.2 | **58%** | 40.7 | 4.7 | 36.0 | **89%** |
| gunner | 8.4 | 6.1 | 2.3 | **27%** | 11.0 | 6.0 | 5.0 | **46%** |
| barrier | 0.3 | 0.2 | 0.1 | 20% | 8.6 | 3.1 | 5.5 | 63% |

We build a comparable number of harvesters and keep **40%** of them; they keep
**87%**. Our median harvester dies on turn 137 after 73 turns of life.

We are not out-produced. We are out-*retained*. Every improvement that raises
production without protecting it will be spent on replacing losses.

## 3. What the top teams do differently

### 3.1 They fight forward; we turtle

Median distance from a side's **own** core at the moment a structure is placed:

| | ours | theirs |
| --- | --- | --- |
| gunner | **5** | **14** |
| sentinel | 6 | 15 |
| barrier | 2 | 17 |
| conveyor | 6 | 8 |
| harvester | 8 | 10 |

Their turrets and barriers go up in *our* half of the map. Ours sit on our own
doorstep. Because a gunner's range is only 3 tiles and a sentinel's 5, a gun
parked at distance 5 from home never has anything to shoot — which is exactly
what the fire counts show.

### 3.2 They actually shoot

**Median turret fires per game: ours 13, theirs 171.** Our gunners live 11 turns
and mostly die without firing. Note this is *not* an ammunition-policy cap: in
mirror matches v26 fires ~200 times per game. Against ranked teams we are simply
too poor and our guns are in the wrong place.

### 3.3 They open the fight earlier

Median turn of first placement:

| | ours | theirs |
| --- | --- | --- |
| harvester | 5 | 4 |
| conveyor | 7 | 6 |
| **gunner** | **31** | **16** |
| **barrier** | **61** | **32** |

Economy openings are identical. Their first gunner is 15 turns earlier and their
first barrier 29 turns earlier.

### 3.4 They use barriers; we do not

We place **0.3 barriers per game**; they place **8.6**, first at turn 32, at
distance 17 from their core, and keep 63% of them. Barriers cost 3 base, have 30 HP, and are
**buildings, so they do not raise the team cost scale**. They are the cheapest
durable object in the game and v26 essentially never builds one.

One caveat, measured with `probe_block.py`: **a barrier blocks a gunner's ray
but not a sentinel's, which pierces buildings.** v26's comment to that effect is
correct. Barriers are therefore an answer to gunners (which opponents place 11
of per game) and to physically denying ground — not to sentinels.

v26's `_try_defensive_screen` is the only barrier path and it requires a visible
enemy *plus* a proven gunner ray *plus* a defence lock *plus* spare titanium.
That gate almost never opens.

### 3.5 Opponent styles vary a lot

| Rank | Team | Games | Our rate | Their military / economy / barriers per game |
| --- | --- | --- | --- | --- |
| 1 | sporks | 10 | 10% | 13.8 / 102.6 / 22.1 |
| 2 | not adgato | 5 | 0% | 9.4 / 58.2 / 7.8 |
| 3 | Jython | 5 | 0% | 7.8 / 23.2 / 17.2 |
| 4 | Pivot | 5 | 0% | 22.4 / 58.8 / 2.0 |
| 5 | Pantheon | 5 | 0% | 6.2 / 39.0 / 9.6 |
| 6 | team lazy | 5 | 0% | 5.6 / 23.4 / 0.0 |
| 7 | HTTP 418 | 5 | 20% | 21.6 / 21.4 / 4.6 |
| 8 | The Flotte Experience | 5 | 0% | 9.2 / 15.6 / 0.6 |
| 9 | Erebus | 5 | 0% | 24.8 / 47.4 / 0.0 |

There is no single meta. sporks is an economic monster (102 economy
placements/game plus 22 barriers); Pivot and Erebus are turret rushers
(22–25 military); Jython is barrier-heavy. Over the wider 200-game history our
best results are against the *low-build* opponents — The Flotte Experience (40%
over 15 games, 9.3 economy placements) and HTTP 418 (27%). **We beat bots that
do not build and lose to every bot that does.**

### 3.6 Close maps are worse for us

Win rate by map over 200 historical games, against core separation:

| Losing maps | sep | | Better maps | sep |
| --- | --- | --- | --- | --- |
| fjordgate 0/17 | 8 | | archipelago 4/14 (29%) | 28 |
| meander 0/7 | 7 | | lighthouse 4/17 (24%) | 16 |
| nordkap 0/15 | 12 | | snowflake 2/13 (15%) | 28 |
| heart 0/13 | 12 | | saga 2/13 (15%) | 28 |

The pattern is loose but consistent with everything above: the less time we get
before contact, the worse we do. A passive bot needs distance to survive.

---

## 3.7 Do we counter the gunner rush? No.

Measured over the 50 fresh benchmark games:

| | |
| --- | --- |
| Enemy first gunner | turn **16** |
| Our first gunner | turn 31 |
| Enemy turret planted within 6 tiles of **our** core | **48 of 50 games**, median turn **41** |
| Our first barrier | turn 61, and only in **11 of 50 games** |

Every one of those games ends `core_destroyed`. A barrier blocks a gunner ray
(verified, `probe_block.py`), so v26's `_try_defensive_screen` is the right
counter — but it fires 0.3 times per game because it needs the enemy gunner to
*already* hold a clear ray to a core tile, one barrier locks the whole team out
of screening for 48 rounds, and before turn 32 it also needs a special role.

**Anti-rush changes cannot be measured against v26, which does not rush** — a
perfect counter scores 50% in that mirror. `test_support/probes/rusher.py`
reproduces the observed creep (turrets planted within six tiles of the victim
core from turn 12–37) and is the correct A/B opponent for any defence work.

Measured against it over 90 paired games:

| Bot | vs rusher |
| --- | --- |
| v26 stock | 57–33 (63%) |
| **v27, ammunition depth** | **76–14 (84%)** |
| v27 + barrier screen cooldown 48→8 | 76–14 (84%) — byte-identical, screen still never fires |

**Ammunition depth is itself the rush counter**, worth +21 points of rush
survival. The reason is direct: a defensive gunner that has not run dry kills
the builder walking up to plant the turret. The barrier-screen relaxations
change nothing because the binding gate is not the cooldown — it is the
requirement that the enemy gunner *already holds a clear ray*, by which point
the shot lands first.

## 4. What to change, in priority order

Each item names the measurement that motivates it. Everything must be A/B'd
alone with `automation/local_ab.py` before it is kept — several plausible
changes in this repo measured *worse*.

### P0 — Heal the core. It bleeds to death at a rate one builder can cancel.

This is now the highest-value known change, and it was invisible until a parser
bug was fixed (`UpdateHp` sign-extends across a ten-byte varint, so all core
damage read as a huge positive number and every report said `first_core_damage:
None`).

With core HP visible, across 45 v27 benchmark games:

| | |
| --- | --- |
| Our core first takes damage | median turn **75** |
| First damage → death | median **104 turns** |
| Damage rate under fire | **4.8 HP/turn** |

A builder heals **4 HP for 1 titanium**. v26/v27 elect exactly **one** core
medic (`_is_core_medic` returns `min(candidates)`), which nets −0.8 HP/turn —
precisely the slow grind that kills us.

The five-game ladder set against **Kings College Munich** (rank 23) makes the
point brutally: we *out-collected* them 8540–5620 and 8800–6190 and lost both,
our core bleeding at **1.1–1.3 HP/turn** for four hundred turns. One builder
healing once every three turns cancels that entirely.

Measured against the rush opponent, electing more medics is monotonic:

| medics | vs rusher |
| --- | --- |
| 1 (v27) | 76–14 (84.4%) |
| 2 | 79–11 (87.8%) |
| 3 | 82–8 (**91.1%**) |

Their build also shows two habits worth copying: turrets planted near our core
from **turn 3**, and exactly **one launcher per game** — the launcher throws a
friendly builder up to five tiles, which is how a turret arrives deep that early.

### P1 — Protect the economy (targets §2: 40% harvester retention)

1. **Escort or garrison the harvest field.** Our harvesters die at turn 137
   after 73 turns. A gunner covering a cluster of harvesters is worth more than
   one covering the core, because that is where the losses happen.
2. **Rebuild severed lines faster.** v26 has route watches but keeps only 58% of
   conveyors. Cutting one conveyor idles a whole trunk, so repair latency is
   multiplied by the number of harvesters upstream.
3. **Barrier the harvest field, not the core.** Barriers are buildings — free of
   the 20%-per-unit cost scale — and block *gunner* lanes (not sentinel rays,
   which pierce). Opponents field 11 gunners per game, so this is still the
   cheapest retention lever available, and we currently do not use it.

### P2 — Build barriers at all (targets §3.4: 0.3 vs 8.6 per game)

Loosen `_try_defensive_screen` from "visible enemy with a proven gunner ray" to
something that fires ~8 times a game. Note the caveat: in the clean-room bot a
naive core-ring barrier apron measured *worse*
(`analysis_data/cleanroom_v2/README.md`) because the attacker only has to punch
one hole. Barriers must go where they protect *income*, not where they look tidy.

### P3 — Bring turrets forward (targets §3.1/§3.2: fires 13 vs 171)

Gunner range is 3 and sentinel range 5. A turret at distance 5 from our own core
is decorative. v26's `_try_offensive_platform` is gated behind
`_offence_release_round()` (turn 36–68), a confirmed enemy core, PHASE_PRESSURE,
the Vanguard role, and a siege lock — five conditions that rarely coincide.
Relax the gating so pressure actually happens, and place turrets to cover
contested ore rather than our own doorstep.

### P4 — Open the fight earlier (targets §3.3)

Their first gunner lands on turn 16, ours on turn 31. On short-separation maps
(fjordgate, meander) we are dead before our schedule allows a response.
`_offence_release_round()` should be much earlier when core separation is small.

### P4b — Steal from enemy harvesters (verified mechanic, high value, untried)

**A harvester splits its output between every adjacent conveyor, whichever team
owns them.** Measured with fully scripted two-team plans on `eider`:

| Setup | Owner collected | Thief collected |
| --- | --- | --- |
| Owner belt only | 2470 | — |
| Owner belt cut + thief chain | **0** | **2460** |
| Owner belt intact + thief chain | **1240** | **1230** |

A chain from an enemy harvester into our network takes **half** its lifetime
output, and **all** of it if we cut the owner's belt first. That is a swing of
2x on a single deposit.

Why this is the most promising line left:

* A conveyor is 3 titanium base and a **building**, so it escapes the
  20%-per-unit cost scale that made every turret experiment fail (harvest-field
  gunners measured 37%, p=0.015).
* It attacks the exact axis we lose on. §2 shows we are out-*retained*; this
  reverses the polarity by taxing their retained economy instead of trying to
  protect ours.
* v26 already walks builders into enemy territory for `_try_adjacent_raid`, so
  the delivery mechanism and the target-finding both exist.

**The one hard condition: the chain must reach our core.** A dangling thief
conveyor jams on its first item and the owner keeps 2410 of 2470 — denial
without delivery is worth almost nothing. So target enemy harvesters that are
near our own trunk network, not the deepest ones, and measure chain length
before committing. Prefer cutting the owner's belt first where cheap: that
turns a 50% tax into a 100% one.

Untested and worth knowing before building on this: whether a second thief
conveyor on the same harvester takes a larger share, and how the split behaves
when the owner repairs.

### P4c — Wall contested deposits (verified mechanic, untried)

**A barrier can be built directly on an ore tile and permanently denies it.**
Verified with `probe_plan.py`: the barrier goes down (`ok=True`) and every
subsequent `can_build_harvester` on that tile fails.

The trade is excellent and needs no supporting infrastructure, unlike P4b:

* a barrier is 3 titanium base and a **building**, so no unit-cost tax;
* clearing it costs the opponent roughly **fifteen builder actions**
  (30 HP at 2 damage per shot) — and a builder may move *or* act, never both,
  so that is fifteen turns of one worker;
* it is a single action with no chain to maintain.

Target ore nearer *their* base than ours, which is exactly what ranked
opponents do to us. Unlike the defensive barrier work in §5 — which was
repeatedly rejected — this spends barriers on denying income rather than on
screening, and screening is what measured badly.

### P4d — Search speed is *not* our problem (measured, do not pursue)

We are faster to every early harvester than ranked opponents. Median turn of
the Nth harvester over 75 games:

| Nth | ours | theirs |
| --- | --- | --- |
| 3rd | 12 | 17 |
| 5th | 19 | 52 |
| 7th | 30 | 82 |
| 10th | 72 | 139 |

But we reach a tenth harvester in only **18 of 75 games** against their **27**.
We out-search them early and then stop. Any work on faster ore-finding or
smarter exploration is optimising the one phase we already win; the deficit is
sustain, which is §1 and §2.

### P5 — Keep the builder crew lean (already measured)

Every living unit raises the cost of *everything* by 20% of base. Measured
against v26 over 90–150 paired games:

| Builder schedule | vs v26 | p |
| --- | --- | --- |
| 7 → 10 → 13 (`w_faster`) | 30–60 (33%) | 0.002 |
| 8 → 10 → 12 (`w_fast`) | 36–54 (40%) | 0.073 |
| v26 stock (5 → 7 → 9 → 11) | — | — |
| 5 → 6 → 8 (`w_slow`) | 49–41 (54%) | 0.46 |

More builders is reliably worse. Do **not** copy the opponents' builder counts;
they can afford them because they keep their economy, and we cannot.

### P6 — Merge supply trunks instead of avoiding them (highest remaining value, not yet attempted properly)

**What was tested and what was not.** `merge_short`/`merge_cheap` only deleted
the *avoidance* pass and measured neutral (47–48%). Neither let a route actually
attach to an existing trunk, so the real change is untested.

The real change is in `_plan_route_to_core_ingress`: its BFS `goals` are only
core ingress tiles, so every harvester pays for its own full-length line. Adding
friendly conveyor tiles to `goals` turns route planning into the greedy
nearest-attachment Steiner heuristic and should sharply cut belt cost per
harvester — the clean-room bot using that rule reached 23 harvesters by turn 100
where v26 reaches 14.

It is a **multi-site** change, which is why it was deferred rather than rushed:

1. `_run_connector` derives the final tile's facing from
   `_ingress_direction(final_pos)`, which assumes the route ends beside the
   core. A route ending on a conveyor must instead face *into* that conveyor.
2. `_try_watch_route` validates the last tile the same way, so repair would
   reject every merged route as broken.
3. The anchor conveyor already exists and must not be rebuilt or counted as a
   break.

Do it in one deliberate pass with a large A/B, and check harvester count and
titanium at turn 100 in the replays, not just win rate.

`_plan_route_to_core_ingress` deliberately routes each harvester to a *separate*
core ingress, avoiding conveyors within 5 tiles of the core, to stop one gunner
taking the whole economy. But merging is **lossless** — a conveyor accepts input
from any side and only outputs along its facing; two harvesters on one trunk
measured exactly 7.5 titanium/round together. The avoidance costs real belt for
a robustness benefit that §2 shows we are not getting anyway.

---

## 5. Things already ruled out by measurement

Do not spend time re-testing these.

| Change | Result |
| --- | --- |
| More builders, any schedule | worse, monotonically (§P5) |
| Ammunition target 36 → 72 | 40–50 (44%) |
| Ammunition target 36 → 140 | 45–45 (50%) |
| Core-ring barrier apron (clean-room bot) | worse than no defence |
| Rotating gunner battery on the core ring (clean-room bot) | much worse |
| Permanent home garrison builder (clean-room bot) | much worse |

---

## 6. What was changed, and what it measured

### Kept: ammunition depth (now in `submission/main.py`)

A gunner shot costs 4 titanium and a sentinel shot 10, so v26's 36-round buffer
was about nine shots for the whole team. Sweeping the target against v26 over
150 paired games each gives a clean single peak:

| target | 72 | 140 | **240** | 400 | 700 |
| --- | --- | --- | --- | --- | --- |
| win rate | 44% | 50% | **58%** | 54% | 49% |

240 reproduced on an independent seed set (83–67), so combined it is
**170–130 over 300 paired games, two-sided p = 0.024**.

The mechanism is retention rather than damage — over five maps against v26,
turret fires rise 202 → 262, **gunner retention 35% → 56%**, harvester retention
48% → 53%, and we place 85 gunners instead of 110. A turret that can shoot back
survives, so fewer are needed and the economy behind it lives. That is precisely
the failure in §2.

### The 25-game gate cannot see an improvement this size

The ammunition candidate was put through `automation/version_gate.py` against
the submitted v26 archive and **failed: 12–13, one-sided p = 1.0**.

That is not evidence against the change. The gate requires **17 wins of 25
(68%)** to reach one-sided p < 0.10. A bot that is genuinely 56.7% better — the
measured effect — passes that gate only **17.4% of the time**. The gate can
only confirm very large jumps, so it will reject essentially every realistic
incremental improvement, and a failure carries almost no information.

Practical consequence for anyone using this repo: treat the 25-game gate as a
*safety check* (no resignations, no both-seat sweeps, no catastrophic
regression) rather than as the promotion criterion. To confirm a ~57% edge
remotely you need on the order of 100–200 games; the local harness gets there
in minutes, so the sound protocol is a large local A/B for the effect size plus
the gate for safety.

### Everything else tried, and rejected

Each A/B'd alone against v26 over 90–150 paired games:

| Change | Result |
| --- | --- |
| Builder schedule 7 → 13 | 30–60 (33%), p=0.002 |
| Builder schedule 8 → 12 | 36–54 (40%), p=0.073 |
| Builder schedule 4 → 9 | 50–100 (33%), p=0.0001 |
| Builder schedule 5 → 8 | 77–73 (51%), p=0.81 — noise |
| Allow trunk merging (shortest route always) | 42–48 (47%), p=0.60 |
| Trunk merging unless a detour costs ≤1 tile | 43–47 (48%), p=0.75 |
| Offence release ~turn 18–34 instead of 36–68 | 78–72 (52%), p=0.68 |
| Offence release ~turn 26–48 | 70–80 (47%), p=0.46 |
| Ammunition depth + earlier offence | 85–65 (57%) — same as ammunition alone, so offence adds nothing |
| Ammunition depth + looser sentinel reserve | 87–63 (58%) — byte-identical outcomes; the reserve never binds |
| Repair patrol cadence 17→8, miners included | 40–50 (44%), p=0.34 |
| Repair patrol cadence 17→6, every role | 42–48 (47%), p=0.60 |
| Harvest-field gunner, 2 per builder | 38–52 (42%), p=0.17 |
| Harvest-field gunner, 3 per builder | 33–57 (**37%**), p=0.015 |
| Ore blacklist after a raid 40–84 → 12–30 rounds | 45–45 (50%) |
| Ore blacklist removed entirely | 45–45 (50%) |
| Anti-gunner screen cooldown 48 → 8 rounds | 45–45 (50%) |
| Pre-emptive barrier screen (fires on proximity, not on a live ray) | 44–46 (49%); and **81% vs the rusher against v27's 84%** |
| Ore denial — barrier on deposits nearer their core, 2 per builder | 39–51 (43%), p=0.25 |
| Launcher delivery, one per Vanguard from turn 20 | 46–44 (51%), p=0.92 |

Ore denial and the launcher were both tried because ranked opponents use them
(§3.7, and the Kings College Munich set). Neither transfers. The mechanics are
real — a barrier does permanently deny an ore tile, and a launcher does throw a
builder five tiles — but denial costs builder-turns walking into their half, and
a launcher is a *unit* and so taxes every later structure. This is the same
pattern as everything else in this table: **only changes that add no unit and
consume no builder turn have ever measured positive.**

The pre-emptive screen is the strongest test of the barrier idea — it genuinely
fires (first barrier turn 39 instead of 61) — and it still does not help. It is
slightly *worse* under an actual rush. Barriers only block gunners, opponents
also field sentinels which pierce, and the builder-turns spent placing them are
worth more elsewhere. **Treat barriers as a dead end for this bot** and put
defensive titanium into ammunition instead.

The harvest-field gunner result is the sharpest lesson available: **adding
turrets is significantly bad** (37%, p=0.015) while making existing turrets
effective is significantly good (the ammunition change, 57%). Every turret is a
unit and so raises the price of every future conveyor and harvester by 20% of
base. Levers that do not create units — ammunition, barriers, positioning — are
the only ones with headroom.

The patrol results retire **P1.2** above: a builder only repairs a break it can
*see*, so faster patrolling was the obvious fix, but walking costs more
builder-turns than the repairs return. Coverage has to come from something that
does not consume a builder's turn — which is why the harvest-field gunner is the
remaining candidate for P1.

The builder results are worth keeping in mind: every schedule that adds workers
is worse, and the extreme is worse at p=0.0001. This is the cost-scale law in
§`ENGINE_FACTS.md` — do not import the opponents' builder counts.

---

# 7. The local A/B harness is retired (2026-08-08)

Everything above §6 was measured with `automation/local_ab.py`, playing a
candidate against our own previous version. **That signal does not transfer to
the ladder, and the ranked benchmarks now prove it.**

## 7.1 The three versions are indistinguishable against the top five

Same cohort, unrated matches, active submission:

| version | vs top-5 | vs ranks 6-16 | local A/B claim |
|---|---|---|---|
| v26 | 1-29 (3.3%) | 1-19 | baseline |
| v27 (ammo depth) | 1-49 (2.0%) | 14-61 (19%) | +7%, p=0.024 |
| v32 (ammo + medics) | **0-25 (0.0%)** | not sampled | +7% and 91% vs rusher |

v27's headline "12%" was entirely ranks 6-16. Against the top five, every
version this session produced sits at or below three percent. The live rating
moved 1559 -> 1574 -> 1542 across the same changes, which is noise around a
flat true strength.

## 7.2 Why the harness lied

The mirror cannot reproduce the failure mode. Income per turn, measured from
replays:

| turns | v32 vs top-5 | *their* income | v32 vs v32 (mirror) |
|---|---|---|---|
| 0-50 | 4.29 | 5.10 | 4.90 |
| 50-100 | 4.69 | 9.80 | 9.90 |
| 100-150 | 2.33 | 11.00 | 10.10 |
| 150-200 | 1.84 | 12.11 | 7.45 |
| 200-250 | **0.00** | 14.90 | 4.95 |

Against the top five our economy collapses to nothing by turn 200. Against
ourselves it never collapses at all. A harness whose games never exhibit the
symptom cannot measure a cure for it, so every §6 verdict — for and against —
should be read as *unproven*, not as evidence. In particular the "barriers are
a dead end" conclusion was reached this way and is not trustworthy.

**Rule going forward: only ranked games decide.** Local runs are still useful
for crash-freedom, TLE safety, and confirming that a new code path actually
fires. They are not evidence of strength.

## 7.3 What the ranked replays actually show

Placed versus survived, medians over 25 games against the top five:

| | ours placed | ours kept | theirs placed | theirs kept |
|---|---|---|---|---|
| conveyor | 22 | 9 (41%) | 41 | 32 (78%) |
| harvester | 4 | 2 (50%) | 6 | 6 (100%) |
| gunner | 8 | 1 (12%) | 8 | 5 (62%) |
| barrier | 0 | 0 | 10 | 6 |
| turret shots | 34 | | 177 | |

Across those games we lose **589 conveyors and 175 harvesters** — 24 and 7 per
game, with median death turns 176 and 118. Survival is flat at 52-57% at every
distance from our own core, including tiles directly beside it, so this is not
overextension. Their 177 shots at 7 damage is 1239 damage a game, enough on its
own to destroy 62 conveyors. **They grind our economy down with sustained
gunner fire, everywhere on the board, all game.**

## 7.4 Two root causes fixed in v33

* `visible_ores` was rebuilt from current vision on every scan, so a worker in
  a mined-out pocket concluded the map held no ore and fell through to
  scouting. `known_ores` now persists deposits. This is why our conveyor count
  sat flat near fifteen while theirs grew to forty-eight.
* The repair path only inspected tiles already in vision, so a link cut behind
  a worker's back stayed cut permanently — visible as income *below* the
  2.5/turn passive trickle while harvesters stood alive but disconnected.
  `_stale_route_goal` now walks lanes unseen for 45 rounds.

## 7.5 Leading candidate for v34

Barriers block gunner rays and cost 3 titanium as buildings, exempt from the
cost-scaling law (`ENGINE_FACTS.md`). They fielded a median 10 per game; we
field 0. Given §7.3 identifies sustained gunner fire as the mechanism that
destroys our economy, **screening exposed lane segments with barriers is the
best-evidenced next change** — but note §6 rejected this on mirror data, so it
must be re-tested on ranked games, not locally.

---

# 8. The binding constraint is harvester connection, not aggression (2026-08-08)

## 8.1 The measurement that makes this readable

`titanium_collected` counts **only harvested titanium**. Passive income does not
appear in it: an idle bot playing against an idle bot collects exactly 0 over
400 turns while its held titanium rises 500 -> 1500, confirming passive income
at 2.5/turn and confirming it is excluded from the collected figure.

That makes the statistic exact. A connected harvester yields 2.5/turn, so

    connected harvesters = collected per turn / 2.5

is a direct measurement, not an estimate. Applied to the 25 v34 ranked games
against the top five:

| turns | our harvesters alive | connected | their alive | connected |
|---|---|---|---|---|
| 0-50 | 3.0 | 1.8 (60%) | 4.0 | 2.3 (57%) |
| 50-100 | 4.0 | 2.1 (53%) | 5.0 | 4.8 (96%) |
| 100-150 | 3.0 | 1.1 (35%) | 7.0 | 6.0 (86%) |
| 150-200 | 3.5 | 1.1 (33%) | 7.5 | 6.0 (81%) |
| 200-300 | 2.0 | 0.1 (5%) | 12.0 | 7.5 (62%) |

**We are level with the best teams in the world for the first fifty turns.**
Then they connect almost everything they build and we connect almost nothing.
By the endgame we hold two harvesters and deliver from none of them.

## 8.2 Why this outranks every offensive idea

At turns 100-150 we own three harvesters and deliver from 1.1. Reaching their
86% connection rate on the *same three harvesters* would add 3.75 titanium a
turn -- roughly doubling our income -- without building anything, without
adding a unit, and without paying the cost-scaling law. No offensive change
tested this session comes close to that, and a dead economy is precisely why
the offensive changes cannot be funded.

## 8.3 The attack package is complete, verified, and did not help

Every offensive item was implemented and confirmed to execute at runtime by
`automation/fire_audit.py`. The ranked results, on identical opponents:

| version | vs top-5 | vs ranks 6-10 | offensive mechanism |
|---|---|---|---|
| v32 | 0-25 (0%) | 5-20 (**20%**) | none |
| v34 | 1-24 (4%) | 3-22 (12%) | 30.0 enemy conveyors killed a game |
| v35 | pending | 3-22 (12%) | + barriers, denial, siphon, sentinel siege |

v34 destroys 3.7x more enemy economy than v33 and damages their core in 14 of
16 local games, and none of it converts. The differences between v32, v34 and
v35 are not statistically separable at 25 games each, which is itself the
finding: **offence is not the lever.**

## 8.4 What v36 should do

Stop building harvesters that never deliver, and treat a completed chain as the
unit of work rather than a placed harvester. Specifically worth testing, in
order:

1. Do not build a harvester unless its route home can be completed; a stranded
   harvester is 20 titanium and a cost-scale increase bought for zero income.
2. Finish the current chain before starting any other task. Our connection rate
   is already 60% at turn 50, before the opponent has meaningfully attacked us,
   which points at abandonment rather than destruction as the first cause.
3. Only then repair faster.

The 0-50 turn number is the important one. At that point almost nothing has
been destroyed, so a 40% failure rate is self-inflicted.
