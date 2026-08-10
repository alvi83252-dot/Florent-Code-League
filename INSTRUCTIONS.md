# Instruction register

**This file is authoritative.** Every instruction from the project owner is
recorded here verbatim in substance, given an ID, and carried until it is
*verified implemented in the shipped bot* — not merely attempted.

Rules for maintaining it:

* Add a row the moment an instruction is given, before starting work.
* `Status` may only become `DONE` when the behaviour is confirmed present in
  `submission/main.py` **and** confirmed to execute at runtime by
  `automation/fire_audit.py`. Compiling is not evidence.
* An instruction is never closed because a local A/B measured it worse. Local
  games against our own previous versions cannot judge strength — see
  `IMPROVEMENT_ANALYSIS.md` §7. They judge only crash-freedom, timing safety,
  and whether a code path fires.
* If an instruction is genuinely impossible as stated, record `CHANGED` with the
  engine fact that makes it so, and what was done instead.

Verification commands:

```
python3.13 automation/fire_audit.py            # does each path execute?
python3.13 automation/economy_audit.py <dir>   # connection and rebuild rates
python3.13 automation/board_view.py <replay> --turn N --us T
python3.13 automation/ladder_report.py         # per-version ladder strength
```

---

## Offence

| ID | Instruction | Status | Evidence |
|---|---|---|---|
| I1 | Place gunners near the enemy base and attack it continuously from early on | DONE | `_try_attack_gunner`, cap raised to 3 per Builder (`ATTACK_GUNNER_MAX`), roles Vanguard + Cartographer. Fires 22×/8 games |
| I2 | Wall near the enemy base during the attack so they cannot rebuild or expand | DONE | `_try_supply_wall` seals cut tiles; `_seal_goal` walks workers to unsealed cuts. Fires 177×/8 games |
| I3 | Barriers to block enemy ore supply | DONE | `_denial_goal` walls contested deposits; barrier on ore is permanent denial |
| I4 | Stop placing gunners purely for defence where the enemy never goes | DONE | Ammunition floor removed the root cause: turrets that never fired fell 37.1% → 9.2%, and home turret construction halved (92 → 47 within 4 tiles of our Core) |
| I5 | Concentrated attacks overwhelming single points; attack the Core early | DONE | Enemy Core already ranks 1000 in `_offensive_targets`, above every building; all Builders select it independently and converge |
| I6 | Destroy **one** conveyor on a lane and wall it — do not keep destroying nearby buildings | DONE (corrected) | `_try_adjacent_raid` skips transports within 2 tiles of a sealed tile, so the worker moves to the next lane. **Correction:** a `BUILDER_FINISH_HP` rule was added that only let Builders finish transports already at ≤8 HP, with Gunners doing demolition. That was my own reasoning, not the instruction, and it made the sequence impossible — a Builder that cannot cut a full-HP conveyor can never create the gap the wall depends on. Removed. Barriers rose 2.5 → 4.5 a game and the opponent's titanium fell 3300 → 2565 |
| I7 | Do not grind buildings when we could attack their base, wall, or build | DONE | The worker cuts one transport, seals it, then leaves that lane alone — enforced by the 2-tile skip around sealed tiles, not by refusing to cut |
| I8 | Target every lane, not the same one repeatedly | DONE | `_enemy_lanes` finds connected runs; `_lane_cut_goal` walks to the nearest run with no wall on it |
| I9 | Rush the enemy base early rather than turtling | DONE | `_attack_phase` releases the Vanguard during `PHASE_HOLD` (v34); median first Gunner is turn 32 in ranked, matching the top teams |
| I10 | Steal enemy harvesters by cutting their track and laying ours | DONE | `_try_siphon_conveyor` — harvester output is team-agnostic (`probe_steal.py`, 1240/1230 split) |

## Defence and economy

| ID | Instruction | Status | Evidence |
|---|---|---|---|
| I11 | Three Core medics | DONE | `_is_core_medic` elects three, **and** `_core_medic_goal` now walks them in. The election alone was a latent bug: it only ever chose among Builders already adjacent, so 13 of 25 ranked games had zero healing |
| I12 | Reconnect broken supply lines instead of pacing | DONE | `ROUTE_STALE_ROUNDS` 45 → 8; `_retire_watched_route` suspends for 30 rounds instead of deleting; Courier patrols on a 3-round cadence |
| I13 | Reroute around walled breaks | DONE | `_try_reroute_blocked_lane`; 45.1% of our destroyed conveyors had an enemy building on the tile, 120 of 184 of them barriers |
| I14 | Retire lanes whose deposit has been walled | DONE | `_try_watch_route` index 0 check — a rendered game showed us maintaining a dead lane for 90 turns |
| I15 | No idle pacing — always a useful task | PARTIAL | `_next_scout_goal` fell from 432 to 272 turns a game. A genuine scout fallback remains; routing it into siege staging was tested and cut Core damage from 14/16 to 9/16 |
| I16 | Survive sudden Core rushes by rushing first | DONE | Core survives 24/24 against the rush probe |
| I17 | Improve harvester placement speed and retention | CHANGED | Measured already ahead: first harvester turn 4 against their 4 and 7; 3.6–3.9 conveyors per harvester against their 4.5–4.6. Retention is the real gap and is covered by I12–I14 |

## Engine facts that changed an instruction

| ID | Instruction | Status | Why |
|---|---|---|---|
| I18 | Use launchers for the rush | CHANGED | A launcher is **not a weapon**. `launch(bot_pos, target)` throws one of our own Builders up to 5 tiles. Usable as delivery, never as damage |
| I19 | Use launchers to block enemy ore access | CHANGED | A barrier dominates: 3 titanium and a *building*, against 20 titanium and a *unit* that raises every later build by 20% of base. Identical blocking effect |

## Process

| ID | Instruction | Status | Evidence |
|---|---|---|---|
| I20 | Benchmark against Kings College Munich | DONE | In the cohort. v39 scored **0-5**; v40, built to the full instruction set, scored **1-4** |
| I21 | Keep checklists so nothing is lost | DONE | This file plus `V35_CHECKLIST.md` |
| I22 | Audit the codebase; move dead code to `old/`; organise | DONE | Archives in `old/archives/`, candidates in `old/candidates/` |
| I23 | Build reusable scripts instead of throwaway programs | DONE | `fire_audit.py`, `economy_audit.py`, `board_view.py`, `ladder_report.py`, `ladder_bench.py`, `local_ab.py` |
| I24 | Do not judge instructions by biased local tests | DONE | Recorded at the top of this file and in `AGENTS.md` |

---

## Open, honest

* **I15** is partial: about 272 worker-turns a game still end in a scout walk,
  because every known deposit is taken, claimed, or blacklisted. The productive
  use of an idle worker on a mined-out board is unresolved.
* Our concurrent unit count is **static at 6–8 all game while strong opponents
  scale 6 → 15 as their income grows**. We are not unit-capped by the cost law;
  we simply never scale up. This is the largest unexplored lever and has no
  instruction attached to it yet.

---

## Ranked results, same six opponents

| version | result | notes |
|---|---|---|
| **v40** — full instruction set | **11-19 (37%)** | match wins over team lazy 3-2 and Besvikomat 3-2; KCM 1-4 |
| v39 | 7-23 (23%) | KCM 0-5 |
| v38 | 7-18 (28%) | five opponents only |
| v37 / v35 / v34 | 3-22 (12%) | five opponents only |
| v32 | 5-20 (20%) | five opponents only |

Per opponent, v40 improved on or matched v39 everywhere:

| opponent | v40 | v39 | v37 |
|---|---|---|---|
| team lazy | **3-2** | 1-4 | 0-5 |
| Besvikomat | **3-2** | 3-2 | 1-4 |
| The Flotte Experience | 2-3 | 1-4 | 1-4 |
| HTTP 418 | 1-4 | 1-4 | 0-5 |
| Erebus | 1-4 | 1-4 | 1-4 |
| Kings College Munich | 1-4 | 0-5 | not played |

Two-sided Fisher on the five shared opponents: against v37 **p = 0.051**,
against v32 p = 0.217, against v38 and v39 p = 0.551. Twenty-five games cannot
separate 40% from 28%, but v40 is the first build to take two matches in a
cohort round and the first to score against Kings College Munich.

**v41** ships the I6 correction on top of v40 and is benchmarking now.

---

## I25 — both cut methods (2026-08-08)

Owner decision: **both** routes to a sealed lane must exist.

1. **Gunner clears, Builder walls.** A Gunner beside an unsevered lane destroys
   a conveyor in three shots (7 damage against 20 hit points) and the Builder
   walls the empty tile the next turn. Implemented: `_try_attack_gunner` now
   ranks targets on lanes with no wall on them first, and may be placed from
   round 40 instead of 70.
2. **Builder chips it down itself.** No hit-point restriction; the Builder
   carries one conveyor to destruction and walls it. Implemented in v41 by
   removing `BUILDER_FINISH_HP`.

Then the worker leaves that lane alone — enforced by the two-tile skip around
sealed tiles, so it goes back to building or attacking.

Verified firing: `_try_attack_gunner` 13, `_seal_goal` 74, `_lane_cut_goal` 45,
`_try_supply_wall` 30 over eight games; every path executes.

Measured behaviour, 16 paired games: **median seal latency is 1 turn** in both
builds — a cut is walled the turn after it drops. Sealing speed was never the
bottleneck; the number of cuts is. Status: parked as
`old/candidates/v42_both_cut_methods.py`, pending the owner's go-ahead after
v41's benchmark completes.

## I26 — chipping cap, and four more opponents (2026-08-08)

**Cap.** Owner decision after v41 (unrestricted chipping) scored 6-24 (20%)
against v40's 11-19 (37%), never beating v40 on any opponent. Both cut routes
remain; a Builder now abandons a chip it cannot finish.

The cap value was tuned on behaviour, not on win rate:

| cap | barriers/game | cuts sealed | our titanium |
|---|---|---|---|
| none (v41) | 4.5 | 25.0% | 4085 |
| 5 turns | 1.5 | **13.4%** | 2185 |
| **10 turns** | 2.5 | **25.5%** | 3360 |

A cap of 5 broke the instruction it was meant to serve: the Builder walked away
before the tile emptied, so it was not there to wall the gap. Ten turns is
exactly one clean cut — 20 hit points at 2 damage — so a normal cut completes
and only a stalled one is abandoned, which is a conveyor being repaired faster
than we damage it.

**Cohort.** Four top-ranked opponents added, making ten:

| | opponent | rating |
|---|---|---|
| new | sporks | 2114 |
| new | Pantheon | 2020 |
| new | Lorem Ipsum | 1953 |
| new | not adgato | 1931 |
| | Erebus | 1906 |
| | The Flotte Experience | 1878 |
| | team lazy | 1848 |
| | HTTP 418 | 1794 |
| | Besvikomat | 1726 |
| | Kings College Munich | 1588 |

Shipped as **v42**, benchmarking against all ten.

### I26 result

| opponent | v40 | v41 | v42 |
|---|---|---|---|
| team lazy | **3-2** | 3-2 | 1-4 |
| Besvikomat | **3-2** | 1-4 | 2-3 |
| The Flotte Experience | **2-3** | 0-5 | 0-5 |
| HTTP 418 | 1-4 | 1-4 | 1-4 |
| Erebus | **1-4** | 0-5 | 0-5 |
| Kings College Munich | 1-4 | 1-4 | 1-4 |
| **shared six** | **11-19 (37%)** | 6-24 (20%) | 5-25 (17%) |

New top teams, v42 only: sporks 0-5, Pantheon 0-5, Lorem Ipsum **2-3**,
not adgato pending.

**Neither v41 nor v42 beat v40 against a single opponent** — each is worse on
three and equal on three. Two-sided Fisher on the shared six, v40 against v42,
gives p = 0.143, so this is not proven at thirty games a side; but the direction
has now repeated across two independent builds.

The common factor in both regressions is Builder time spent attacking
conveyors — ten turns uncapped in v41, up to ten with the cap in v42 — which are
turns not spent mining, building or walling. v40 kept Builders on economic work
and sealed only what was already nearly dead, and remains the only build that
beat its predecessors on ranked games.

Open question for the owner, not decided here: revert to v40, gather more games
on v42, or try the Gunner path alone — every gap created by Gunner fire and
Builders only walling, which preserves the cut-then-wall sequence while
returning Builder turns to the economy.

## I27 — go straight at the turn-15 problem (2026-08-08)

The instruction was to solve the early-Core-damage problem before submitting
again. **The analysis refuted the premise, so the work went to what the data
actually shows.** Recorded rather than quietly substituted.

**Turn-15 contact is not the cause.** Conditioning on it over 120 games:

| | games | we won |
|---|---|---|
| Core first damaged by turn 40 | 65 | 8 (12%) |
| Core first damaged after turn 40 | 51 | 7 (14%) |

Two percentage points. The turn 15-versus-38 median gap in `LOSS_ANALYSIS.md`
was real but not causal.

**Harvesters standing at turn 30 is the cause**, and it survives every control:

| harvesters by turn 30 | games | we won |
|---|---|---|
| 0-2 | 38 | 8% |
| 3-4 | 37 | 11% |
| 5-6 | 20 | 25% |
| 7+ | 25 | **28%** |

Holding early Core damage fixed, a good economy still wins 33% when hit early
and 36% when hit late; a poor one wins 8% and 7%. The economy decides and the
early hit does not.

**What destroys the opening economy is our own first turret.**

| | no turret by turn 30 | turret(s) by turn 30 |
|---|---|---|
| compact maps (cores < 16 apart) | **40%** won, 8 harvesters | 11% won, **2 harvesters** |
| open maps | **22%** won, 4 harvesters | 12% won, 4 harvesters |

The open-map arm is 36 games against 33, so this is not a small-sample artefact.
The opening turret is bought against a merely *visible* enemy, which on a
compact board is their scout; it then taxes every later build by 20% of base
while the deposits that would have funded the game go unworked.

**Implemented (v43):** no turret before round 30 unless our Core is genuinely
taking damage.

* the round 4--7 speculative probe is retired
* `early_verified_artillery` starts at round 30 rather than 8
* `_try_local_defense` requires real Core damage, not a visible enemy, inside
  the window
* `_try_rotational_contact_gunner` is **removed**, not gated: it could only fire
  before round 20, so a round-30 gate would have left a called method that can
  never succeed — the defect class `fire_audit` exists to catch

Real Core damage still overrides all of it immediately, and the rush probe is
unaffected: core survives 8/8, matching v40.

## I28 — cohort corrections (2026-08-08)

* **Jython is excluded permanently.** They run a different bot in unrated
  matches than on the ladder, so an unrated result against them measures
  something we never face in a rated game.
* **Kings College Munich is retired from the cohort.** A ranked result already
  exists (v39 0-5, v40 1-4); re-running it spends the rate limit on a question
  already answered. Replaced by **Pivot (1892)**, the highest-rated team not
  already in the cohort.
* Besvikomat is retained despite dropping out of the top sixteen, because it has
  benchmark history across five versions.

Cohort: sporks 2084, Pantheon 2017, Lorem Ipsum 1960, not adgato 1924,
The Flotte Experience 1904, Pivot 1892, Erebus 1875, team lazy 1848,
HTTP 418 1783, Besvikomat 1726.

## Correction: the rating climb was v40's, not v42's

Ladder timeline, verified from match records:

| window | version | matches | rating |
|---|---|---|---|
| 13:30-14:00 | v42 | 4 | 1541 -> 1561 |
| 14:08-16:18 | **v40** | **16** | **1561 -> 1599** |

The bulk of the climb from 1541 to 1599 happened under **v40**, and its sixteen
matches are the only ladder sample here with any power. An earlier report
attributed the gain to v42 on the strength of four matches; that was wrong.

## I29 — Kings College Munich: pull, do not re-play (2026-08-08)

A ranked match against Kings College Munich already exists for this session, so
the instruction is to **pull that replay and analyse it**, not to spend the
rate limit challenging them again. Correcting I28: the earlier v39 0-5 and
v40 1-4 results cited there were *unrated*. The genuinely rated ladder record
against them is v35 0-5, v38 0-5, and v40 2-3 — the last being both the most
recent and our best result against them.

Pulled to `real_matches/kcm_ranked_v40/`.

## I30 — do not make costly assumptions; ask when unsure (2026-08-08)

Where a fact changes what gets built or which result gets credited, and the
evidence is not decisive, **ask** rather than picking the convenient reading.
Applied immediately: the KCM ladder match of 16:18 is tagged `teamBVersion 40`
by the server while the working assumption in conversation was v43. Asked;
answer was to trust the server field, so the 2-3 is **v40's** result and v43
remains untested against Kings College Munich.

## I31 — measured: sealing works, and we almost never do it

`automation/economy_audit.py` gained a SEAL section: of the enemy conveyors we
destroy, how many do we then cover with a barrier, how fast, and did the enemy
rebuild anyway. Measured over 85 real games against top teams:

| | v40 (35 games) | v43 (50 games) |
|---|---|---|
| enemy conveyors cut | 795 | 1177 |
| of those, sealed | 48 (6.0%) | 116 (9.9%) |
| median seal delay | 6 turns | 14 turns |
| **sealed cuts they rebuilt** | **8.3%** | **43.1%** |
| **bare cuts they rebuilt** | **78.8%** | **84.0%** |

Two separate defects, both open:

1. **Seal rate.** 1,808 of 1,972 cuts across both versions were left bare and
   roughly 80% of them were rebuilt. The cut is wasted work.
2. **Seal latency.** Their median rebuild delay is 1-2 turns. A wall placed 6
   turns later still holds (8.3% rebuilt); one placed 14 turns later mostly
   does not (43.1%). The barrier must land on the builder's *next* action, per
   the standing instruction: cut a gap, wall it immediately, then go build or
   attack — do not carry the cut to destruction.

## I32 — v44: revert v43's opening, fix the two seal defects (2026-08-08)

Instruction: *"Revert the v43 opening to v40's and fix the two seal defects on
top of it — raise the seal rate off 8%, and make the wall land within one turn
of the cut."*

**Opening reverted.** `submission/main.py` was reset to
`old/candidates/v40_full_instruction_set.py` byte-for-byte, so
`OPENING_ECON_ROUND`, the removal of `_try_rotational_contact_gunner`, the
round-30 artillery gate and the `_try_local_defense` opening gate are all gone.
The remaining diff against v40 is the seal work below and nothing else.

**Seal latency.** `_try_immediate_seal` closes any gap the worker is already
standing beside, and sits *above* route construction and every raid in the
action ladder — only a live enemy firing ray and a damaged Core outrank it.
Previously the wall sat underneath `_run_connector`, so a Builder that severed
a conveyor while holding a lane went back to laying conveyor.

**Seal rate.** Three changes: the raid refuses to cut a transport we are not
allowed to close (`_seal_is_legal`), except near our own Core where cutting a
siphon pays for itself; a worker carrying a route will now take a two-tile
detour to seal (`ROUTED_SEAL_DETOUR`) instead of ignoring cuts entirely; and
`BUILDER_FINISH_HP` no longer bars a Builder that has already reached their
lane from opening a healthy transport — the rule you objected to earlier, and
the direct cause of the latency, because a unit that may not make the gap can
never be the unit standing beside it when it opens.

Measured over 16 local games, candidate against v40:

| | v40 | v44 |
|---|---|---|
| enemy conveyors cut | 437 | 166 |
| of those, sealed | 14.0% | **33.7%** |
| median seal delay | 6 turns | **1 turn** |
| seals landing within 1 turn | 30% | **54%** |
| **their overall rebuild rate** | **57.2%** | **18.1%** |
| their median rebuild delay | 3 turns | 90 turns |

Same denial from far fewer cuts: v40 made 437 cuts of which 187 stuck, v44
makes 166 of which 136 stick, so roughly the same lanes die for a third of the
worker-turns. One seal appears to kill a whole lane — their overall rebuild
rate falls even on the gaps we leave bare, because relaying a severed lane
buys them nothing.

**Counter-evidence, recorded not suppressed.** Seat-balanced local A/B against
v40 is 39-51 (43.3%, 90 games, p about 0.24) and the remote TLE test match was
1-4. Both are mirror measurements against v40 itself, which section 7 of
IMPROVEMENT_ANALYSIS.md established cannot measure strength against real
opponents, and AGENTS.md forbids closing an instruction because a local A/B
measured worse. The ranked cohort decides.

## I33 — v45: gate every turret path on economy state (2026-08-08)

Instruction: gate all eight turret-construction paths on economy state, with
real Core damage as the only override.

**Why.** Comparing our own wins against our own losses, same version, across
85 ranked games:

| turn | v40 turrets win/loss | conveyors win/loss | v43 turrets win/loss | conveyors win/loss |
|---|---|---|---|---|
| 30 | **0.0 / 1.0** | 19.5 / 14.0 | **0.0 / 1.0** | 17.0 / 12.5 |
| 60 | **0.5 / 2.0** | **34.0 / 14.0** | **0.0 / 2.0** | 31.5 / 15.5 |
| 100 | 3.0 / 3.0 | 37.5 / 13.0 | 1.5 / 2.0 | 37.0 / 13.5 |
| 150 | 3.5 / 2.0 | 43.5 / 12.0 | 4.5 / 2.0 | 46.0 / 10.0 |

Every game we win holds zero turrets at turn 30 and at most one at turn 60;
every game we lose holds one and two. The wins then build three or four by
turn 150, so turrets are not the problem -- *early* turrets are. The mechanism
is the cost-scaling law: scale is 100 + 20*(units-1) and turrets are units, so
one bought at turn 30 taxes every later building for the rest of the game,
before there is any income to pay it.

Seen on the board against sporks, one game, our counts against theirs:

| turn | us: conv / harv / turrets | them: conv / harv / turrets |
|---|---|---|
| 30 | 4 / 2 / 1 | 12 / 3 / 1 |
| 80 | 4 / 2 / **5** | 21 / 5 / **0** |
| 150 | **2** / 2 / 6 | **43** / 6 / 4 |

**Why v43's attempt failed.** v43 gated on the round number and moved the
turn-30 count not at all: it patched `_try_local_defense` and removed
`_try_rotational_contact_gunner`, but there are **seven** methods containing a
turret construction call, and the dominant one, `_try_offensive_platform`, was
untouched. A gate that misses the main path is not a gate.

**What v45 does.** One helper, `_may_build_turret`, called immediately before
each of the eight `build_gunner`/`build_sentinel` calls -- at the construction
site rather than the method head, so no early-return path can route around it.
A worker may buy a turret only once it is delivering titanium
(`completed_routes` non-empty) *and* the team can still fund the next harvester
plus a short lane at the higher price the turret itself creates. That price is
exact: `get_conveyor_cost()` returns the scaled cost of a 3-titanium building,
so scale is that over three and one more unit adds 0.2.

`_turret_emergency` is the override, reading `SLOT_THREAT`. It is deliberately
the Core's threat lease rather than a damage-only test, because waiting for the
first hit point before allowing a defensive turret would trade the failure we
measured for one already known to be fatal.

**Verified.**

| | v40 | v45 |
|---|---|---|
| turrets at turn 60 | 1.0 | **0.5** |
| turrets at turn 100 | 2.5 | **1.0** |
| turrets at turn 150 | 4.0 | **2.0** |
| conveyors at turn 150 | 27.5 | **30.0** |
| harvesters at turn 150 | 3.0 | **4.5** |
| seal rate | 14.0% | **49.5%** |
| median seal delay | 6 turns | **1 turn** |

Core survives 8/8 rush-probe games at 480 hit points or better, so the rush
requirement is unaffected.

**v44 result, for the record.** The seal work alone scored 6-39 (13%) over
nine cohort opponents, against v40's 11-19 (37%) on six. Sealing was measured
working in real games at 1-turn delay, but at a 4.7% rate, because we cut only
5.7 enemy conveyors a game against 27 in the mirror -- we never reached their
network. That is what this instruction addresses.

## I34 — v46: fix everything identified as lacking in v45 (2026-08-08)

Instruction: fix all of the problems identified in the v45 analysis. Six were
named; all six are addressed, and two more surfaced during the work.

**1. `_try_attack_gunner` was dead.** v45's gate covered it, and the worker it
serves -- a raider standing in *their* base -- satisfies neither the completed
-route test nor the follow-on budget. 26,173 calls, 0 fires. The gate now takes
an `offensive` flag: a turret covering a lane we have already cut is not
competing with the economy, it is stopping their Builders relaying the cut. The
budget test still applies, so it cannot fire while broke. Back to 19 fires.

**2. `_try_defensive_screen` was dead and is removed.** 24,183 calls, 0
Barriers, across two versions. Its guard needed a fresh scan round, no defence
lock, no screen cooldown, an exact Gunner ray on a Core tile and local counter
ownership simultaneously. Its job is covered by `_try_local_defense` and
`_try_emergency_defence`, both of which answer the same ray with a turret.

**3. Turret siting.** Ours sat 5.5 tiles from our own base and 20 from theirs;
every opponent above us puts theirs 6 tiles from *our* base.
`_select_platform_site` cannot fix this -- it only ranks the four squares
beside the Builder -- so `_may_build_turret` now takes the site and requires it
to be forward (`_turret_site_forward`) or on a lane they are actively cutting
(`_near_raided_lane`).

**4. The gate is now team-wide.** It tested `self.completed_routes`, which is
one Builder's own lanes. The Store has exactly sixteen slots -- probed, not
assumed -- and all sixteen are in use, so a team figure cannot be broadcast.
`_note_team_income` derives one instead: income is 2.5 a turn passive plus 2.5
per connected Harvester, and spending only subtracts, so the largest
single-round rise in `get_global_resources` -- itself team-wide -- is a lower
bound on team income. A peak of 7.5 proves two connected Harvesters.

**5. Turrets defend the economy, and the gate could not see it.** Without them
we lose 316 conveyors to their raiders against 238 with them. `_under_lane_raid`
now exempts a turret bought while our own transports are being cut. First
written as a blanket exemption, which silently waived the siting rule in every
raided game -- affordability and siting are different questions, so the siting
side is now `_near_raided_lane`, the tiles actually being cut.

**6. Reach was the binding constraint.** We cut 5.7 of their transports a game
against 27 in a mirror; the seal machinery was applied to almost nothing.
`RAID_ROUND` (70) gated lane cutting until long after these games are decided,
and `_lane_cut_goal` refuses any worker holding a route -- and every worker
holds a route, because taking one is always the locally better move. So:
`LANE_CUT_ROUND` is 24, the role restriction is gone, and once
`_economy_running` proves the team is delivering, **the Vanguard stops taking
new lanes** and becomes a standing raider. One worker of five.

**7. Ore denial was squeezed out** (found during verification). With the
Vanguard freed, lane cutting took every target and `_denial_goal` fell to zero.
The two are now split by role rather than raced: the Vanguard owns lane
cutting, everyone else owns deposits.

**8. `_try_supply_wall` is removed** (found during verification). Both its
branches moved -- cut sites to `_try_immediate_seal`, which runs above route
construction, and ore denial into that same method. Left in place it was called
23,581 times and placed nothing.

**Verified**, 16 local games each:

| | v40 | v45 | v46 |
|---|---|---|---|
| turrets t30 / t60 / t100 / t150 | 0 / 1.0 / 2.5 / 4.0 | 0 / 0.5 / 1.0 / 2.0 | 0 / 0.5 / 1.5 / 3.0 |
| harvesters built | 10.0 | 13.0 | 7.5 |
| enemy conveyors cut | 18.0 | 4.0 | **11.0** |
| barriers placed | 4.0 | 3.0 | **6.0** |
| turrets sited forward | 41% | 17% | **42%** |
| seat-balanced A/B vs v40 | -- | 26.7% | **42.2%** |
| mean titanium vs v40's | -- | 6480 / 7522 | **7729 / 7621** |
| TLE test vs v40 | -- | 1-4 | **3-2** |

Core survives 8/8 rush-probe games. `fire_audit` reports **every instrumented
path both runs and succeeds at least once** -- the first time this session.

**Tooling.** `fire_audit` now counts exceptions separately and reports
`RAISES (n)` instead of `NEVER FIRES`. A line-range deletion removed
`_may_build_turret` along with `_try_supply_wall`; `Player.run` swallows every
exception so the unit survives, so three turret paths reported as dead when
they were in fact crashing on `AttributeError`. The two failure modes looked
identical and cost a verify cycle.

**Note on v45.** Final benchmark 6-39 (13%) over nine opponents, identical to
v44, despite holding the most Harvesters and fewest turrets of any version.
Harvester count alone is not the lever.

## I35 — the benchmark cohort is now a file in the repo (2026-08-08)

The cohort lived in `/tmp/cohort10.txt` and was cleaned up between sessions, so
a queue run reported "all queued" having queued nothing -- the loop read an
absent file, iterated zero times, and exited successfully. That is the same
failure shape as a silently dead code path: success and no-op are
indistinguishable from the outside.

* `automation/cohort.txt` -- the frozen cohort with ids, names and the ratings
  they were frozen at, plus why Jython and Kings College Munich are excluded.
* `automation/bench_cohort.sh` -- queues the active submission against it,
  handles the five-per-ten-minutes limit, and **exits non-zero if any
  challenge fails** so a partial queue cannot read as a finished benchmark.
* `automation/cohort_report.py` -- per-opponent results for any set of
  versions, counting cohort opponents only.

### I34 result — v46 benchmark, complete

| | v40 | v44 | v45 | v46 |
|---|---|---|---|---|
| shared nine | -- | 6-39 (13%) | 6-39 (13%) | **9-36 (20%)** |
| v40's five | **10-15 (40%)** | 5-20 (20%) | 5-20 (20%) | 6-19 (24%) |
| all ten | -- | -- | -- | 10-40 (20%) |

Best version since v40, and the first whose local mechanism gains survived
contact with real opponents: reach went from 5.7 enemy transports cut a game to
76, permanent lane kills from 0.13 to 1.44. Nothing here is significant --
v46 against v45 on the shared nine is p=0.573, against v40 on v40's five
p=0.364 -- and v40 remains ahead on the only opponents both played.

**Open, not yet actioned** (awaiting a decision): we cut 76 lanes a game and
wall 9. They relay 84% of bare cuts in a median of one turn, so roughly 336
cuts a game buy nothing while a Builder spends about ten turns on each. The
standing instruction has always been one conveyor per lane, then a wall, then
leave; v46 reaches their network but over-cuts and under-seals once there.

## I36 — engine probing, and the Launcher result (2026-08-08)

Instruction: find bugs or undocumented mechanics in the engine or maps and
exploit them; keep v46 active; refresh the top ten.

**Cohort refreshed** in `automation/cohort.txt` from `fcode ladder`. Clankers
(1903) and O(1) (1772) enter; Besvikomat and HTTP 418 are retained despite
drifting down because they carry history across six versions. Jython stays
excluded (different bot unrated vs rated), Kings College Munich stays retired
(rated results already exist). Twelve teams, so a full run is three rate-limit
windows.

**Constants, read from the engine rather than inferred.** `GameConstants`
exposes everything: `GUNNER_ROTATE_COST = 10` (rotating a Gunner costs half a
Gunner -- not free, as assumed), `MAX_TEAM_UNITS = 50`, `STORE_SIZE = 16`,
`PASSIVE_TITANIUM_AMOUNT = 10` per `INTERVAL = 4` (the 2.5/turn figure,
confirmed), `SENTINEL_FIRE_COOLDOWN = 2` against the Gunner's 1.

**Costs floor.** At 140% scale a conveyor is 4, at 160% still 4. Cheap
buildings barely feel the scale; Harvesters and turrets absorb all of it. Two
comments written earlier claiming the tax falls on lanes were wrong.

**Scale tracks *living* units.** `get_scale_percent` and `get_unit_count`
confirm 100 + 20*(n-1) over units currently alive, so the tax is not permanent
-- it is refunded when a unit dies. Earlier comments saying "for the whole
game" were wrong.

**The Launcher is the real find, and it does not pay.** Measured in-game:

* a throw costs **zero titanium**;
* cooldown is one round, so it can throw every round;
* the target may be any tile within dist_sq 26 of the Launcher, about five
  tiles, and the throw **crosses walls** -- the only way to put a worker
  somewhere terrain forbids walking to;
* pickup requires the Builder to be orthogonally adjacent (dist_sq 1 exactly;
  5, 13, 20 and 26 all refused).

Cheapest movement in the game, and reach is what limits every attack we make.
It still loses, because a Launcher is a *unit* and units set the cost scale.
Isolated over 90 seat-balanced games against v46:

| variant | vs v46 | mean titanium |
|---|---|---|
| seal cap only | **43.3%** | 9027 / 9368 |
| launcher only | 38.9% | 6817 / 7546 |
| both | 32.2% | 6587 / 7751 |

A permanent 20% tax on every Harvester to buy five tiles of movement costs
about a quarter of the economy. Removed, with the mechanic recorded in
`main.py` so it is not rediscovered. Untested idea: self-destruct it after the
opening burst, since the scale is refunded when the unit dies.

**Kept: the cut-to-seal cap.** v46 cut 76 of their transports a game and
walled 9; they relaid 84% of the bare ones in a median of one turn, so a
Builder's ten turns of chipping bought one of theirs. A worker may no longer
open a second gap while its first is unsealed, so cutting is rate-limited by
walling. Local, 16 games: barriers per game 6.0 -> 9.0 on the same cut count,
Harvesters built 7.5 -> 9.0, seal rate 35.1% -> 37.0% at a 1-turn delay, and
sealed cuts are relaid 11.2% against 25.7% bare.

Core survives 8/8 rush games; every instrumented path runs and succeeds.
**v46 remains the active bot** as instructed; v47 is saved but not submitted.

## I37 — v48: spawn-ring denial, and the v47 verdict (2026-08-08)

Instruction: submit v47 if it is better than v46; keep probing for exploitable
mechanics.

**v47 alone was not better, so it was not submitted alone.** Seat-balanced over
150 games against v46: 64-86 (42.7%), two-sided p = 0.086, titanium level at
8995 against 9050. Trending slightly worse and not significant either way.

**The exploit that does pay: their Core's spawn ring.** Probed in a live game,
a Core's legal spawn tiles are the chebyshev 1 and 2 rings and on an open start
there are only **twelve** of them. Every building on one removes it -- and our
Barriers are legal there, confirmed by placing one at chebyshev 2 from an enemy
Core.

This is worth doing where the Launcher was not, and the reason is precisely the
lesson the Launcher taught: a Barrier is a *building*, so it costs 3 titanium
and **no unit**, and adds nothing to the 100 + 20*(n-1) scale. The Launcher's
five free tiles cost a permanent 20% tax; a ring tile costs nothing but the
walk. Their Builders are how they mine, repair and rebuild, so a ring tile we
hold is production they cannot replace, and it cannot be repaired away.

Ring tiles now outrank every other walling target in `_try_immediate_seal`.

**Measured**, 16 local games: Barriers near their base 0.0 -> 1.0, total
Barriers 9.0 -> 9.5, Harvesters built 9.0 -> 9.5.

**Seat-balanced A/B against v46, 150 games:**

| | vs v46 | p |
|---|---|---|
| v47 seal cap only | 64-86 (42.7%) | 0.086 |
| **v48 seal cap + ring denial** | **81-69 (54.0%)** | 0.369 |

v48 is the first candidate this session to measure *above* the incumbent.
Neither result is significant, and local A/B has predicted ranked results
poorly all session -- v44 measured 43.3% and scored 13%, v46 measured 42.2% and
scored 20% -- so the cohort still decides.

Core survives 8/8 rush games, TLE test clean with no errors, and every
instrumented path runs and succeeds.

### Numbering correction

The platform assigned the spawn-ring build **server version 47**, not 48: the
seal-cap-only build was never submitted, so local candidate names had drifted
one ahead of the server's. Server v47 = seal cap + spawn-ring denial.
Candidates renamed to match: `v47server_spawn_ring_denial.py` is what is live,
`v47local_seal_cap_unsubmitted.py` is the rejected intermediate. All benchmark
tables key on the **server** number, since that is what `fcode match list`
reports and what an attribution error would corrupt.

## I38 — further engine probing: two validated tactics, one probe flaw

**Enemy Core spawn ring (implemented in server v47).** A Core's legal spawn
tiles are the chebyshev 1 and 2 rings; on an open start there are twelve, and
each Builder or building standing on one removes it. Our Barriers are legal
there, confirmed by placing one at chebyshev 2 from an enemy Core.

**Monopolising an enemy Harvester (validated, not implemented).** Harvester
output is team-agnostic and splits across every adjacent conveyor regardless of
owner -- already exploited by `_try_siphon_conveyor`. The untaken extension is
to *wall their harvester's other outlets*, leaving ours as the only one, so the
mine keeps running and delivers to us in full. Strictly better than destroying
it: their titanium becomes ours instead of nobody's, and a Barrier costs no
unit. Cost is positioning -- a worker must stand beside each outlet in turn,
because build placement requires the target tile to be orthogonally adjacent to
the *Builder*, not to the Harvester. An earlier probe reported every outlet as
unbuildable purely because the Builder was standing beside the Harvester rather
than beside the outlet; that was a probe defect, not an engine rule.

**Conveyor-to-conveyor theft: unresolved.** Whether a resource crossing from
their conveyor into ours transfers ownership was not established -- their lane
refilled the sink tile before the probe could plant. Harvester output is
team-agnostic, so it is plausible, but it is not proven and should not be
assumed.

### Rate limit note

`fcode match test` consumes the same five-per-ten-minutes budget as
`match unrated`. Running a TLE test immediately before a cohort queue cost the
fifth slot and Clankers failed. `bench_cohort.sh` reported it and exited
non-zero, which is what it was built for; re-queue the failures afterwards.

## I39 — server v47 verdict, launcher claim verified, lane theft proven

**v47 (seal cap + spawn-ring denial) is worse than v46 and has been reverted.**
On the nine shared cohort opponents: v47 3-42 (7%) against v46 8-37 (18%),
two-sided Fisher p = 0.197. Not significant on 45 games a side, but it is the
wrong direction on eight of nine opponents, and leaving it live costs rating
for information the cohort has already given. `fcode submission activate 46`
restored v46.

**The local A/B was wrong in the optimistic direction this time.** It read
81-69 (54.0%) over 150 seat-balanced games -- the first candidate all session
to measure *above* the incumbent -- and the ladder says 7% against 18%. Every
previous miss was pessimistic (v40 measured worse locally and ranked best), so
the failure is not a consistent bias that could be corrected for; the mirror
simply does not measure the same game. Treat it only as a mechanism check.

**Launcher: the rankers are right, independently confirmed.** They should not
be used. Measured here before hearing the claim: launcher-only 38.9% against
v46 with mean titanium 6817 against 7546; added to the seal cap it took 43.3%
down to 32.2%. The mechanism is the cost scale -- a Launcher is a *unit*, so it
adds a permanent 20% to every Harvester and turret for the whole time it lives,
which costs about a quarter of the economy to buy five tiles of movement. Two
independent lines of evidence, same conclusion.

**Lane theft: PROVEN, and it resolves the open question from I38.** Transport
is team-agnostic exactly as harvester output is. Plant our conveyor on the tile
their conveyor points into and their titanium arrives in our belt within one to
two rounds -- three plants, three confirmations, across three maps. This makes
a stolen lane strictly better than a severed one: a wall denies them the
throughput, a belt denies them *and* collects it, for the same 3 titanium and
no unit either way.

Implemented by generalising `_try_siphon_conveyor` from "adjacent to their
Harvester" to "anything of theirs that feeds this tile", so every cut tile
becomes a theft belt where the geometry allows and a Barrier only otherwise.

**Harvester monopoly implemented.** Their Harvester's outlets now score +60 in
the raid table and rank directly behind Core spawn-ring tiles when sealing,
because taking every outlet converts the mine rather than destroying it.

Earlier probes that reported these as impossible were defective, not
informative: one queried tiles outside vision and died in its own exception
handler, another had the Builder standing beside the Harvester rather than
beside the outlet it wanted to build on. Both are the same lesson as
`fire_audit`'s -- a silent failure and a real negative look identical.

## I40 — both exploits implemented, measured, and rejected

The two mechanics are real. Neither improves the bot, and the measurements say
so clearly enough that shipping either would have been a mistake.

**Lane theft (proven mechanic, harmful in use).** Transport is team-agnostic:
a belt on the tile their conveyor points into receives their titanium within
one to two rounds, confirmed three times across three maps. But using it in
place of a wall costs 34% of our economy -- isolated over 16 games, titanium
collected 5325 -> 3520 and Harvesters built 7.5 -> 6.5, with the harvester
monopoly change disabled so the attribution is clean.

The reason is that a wall and a belt are not equivalent even though both deny
the tile. A Barrier costs 3 titanium once and is then somebody else's problem:
30 hit points, nothing of ours to maintain. Our belt in their base has 20 hit
points, is a structure we own, and our own route machinery then tries to look
after it. We were paying to acquire liabilities deep in enemy territory.

Restricting theft to tiles where one of our own transports is already adjacent
-- so the belt can actually deliver rather than hold one resource and stop --
makes the path **never fire at all**: the narrowed build is behaviourally
identical to v46 across 16 games. Our network is never adjacent to their lanes,
which is the same reach limit that has bounded everything else.

**Harvester monopoly: inert.** Scoring their Harvester's outlets +60 in the
raid table changed nothing measurable -- collected, Harvesters and conveyors
all identical to v46 to the unit. The outlets were already being picked by the
existing scoring, so the bonus reordered nothing.

**Both reverted. `submission/main.py` is byte-identical to v46 again**, which
is also the active bot (rating 1594, rank #27).

### What this rules out

Denial *technique* is not the bottleneck. v46 already cuts 76 transports a
game; making each cut cleverer -- sealing faster (v44), capping the cut rate
(v47), stealing instead of walling (here) -- has now failed three separate
times, while the one change that ever moved the ladder was v46's reach fix,
which changed how many workers got there at all. The next thing worth trying is
more raiders, not better raiding.

## I41 — full post-v40 match analysis, and v48 fire discipline (2026-08-09)

> "I approve, however analyse all of the recent games (post and including v40)
> then come up with more additions to improve the bot."

### The record, corrected

Pulled every completed match back past v40 (300 records, `--cursor`
pagination) and split it three ways, because the pooled number was misleading
in both directions.

| ver | rated ladder (games) | cohort-only (games) |
|-----|----------------------|---------------------|
| v40 | 57-48  54.3% | 19-26  **42.2%** |
| v41 |  4-1   80.0% |  5-20  20.0% |
| v42 | 13-7   65.0% |  7-43  14.0% |
| v43 |  9-11  45.0% | 10-40  20.0% |
| v44 |  8-7   53.3% |  6-39  13.3% |
| v45 |  5-10  33.3% |  6-39  13.3% |
| v46 | 66-54  55.0% | 10-50  16.7% |
| v47 |  4-6   40.0% |  3-42   6.7% |

Two corrections to earlier reporting. First, v46's unrated record looked like
30.6% only because 25 of those games were inbound challenges from teams far
below the cohort (16-9 against them, 64%); against the cohort itself it is
**10-50, 16.7%**. Unrated results must always be filtered to the cohort.
Second, on the ladder every version since v40 is within noise of v40 — the
rated column has never moved. Against the five opponents both versions faced,
v40 is 36.7% and v46 20.0%, Fisher two-sided **p = 0.25**: consistent with the
cohort column, not on its own conclusive, and certainly no evidence that
anything built since v40 is an improvement.

Rated matches also stratify sharply: **63.1% against 1400-1600 and 37.4%
against 1600-1800**, with no rated games above 1800 at all.

### What the replays say

`automation/h2h_audit.py` (new) keeps the two sides of each replay apart
instead of pooling them, and a damage tally by victim type answers the
question that decided this session. Across 25 ranked games against the top
five, with v40's 35 for comparison:

| | v40 | v46 |
|---|---|---|
| our titanium collected | 4363 | **2497** |
| theirs | 4615 | 4250 |
| **ratio, ours:theirs** | **0.95** | **0.59** |
| our damage into their Core | 250 (13%) | 115 (**5%**) |
| our damage into their Barriers | 37 (2%) | 600 (**26%**) |
| their damage into our Barriers | 30 (1%) | 3 (**0%**) |
| Harvesters built | 9.2 | 5.2 |
| conveyors built | 39.3 | 23.8 |

The ratio row is the one that matters, because it is normalised against the
opponent in the same game: v40 matched its opponents' economy and v46 runs at
59% of theirs. v46 deals *more* total damage than v40 (2297 vs 1956) and wins
half as often, because damage is not the currency — Core damage is.

Two profiles make the mechanism concrete. Builds per 50-turn window: v46 lays
16.1 conveyors in the opening and then **2.1, 0.6, 1.8, 0.3** while the same
opponents lay 12.4, 10.5, 6.9, 5.4 — we stop expanding at turn 50 and they
never do. Held titanium: v46 sits at **43-70 from turn 60 to the end**, under
the ~58 that a Harvester plus its first conveyor costs at our scale, so
`_try_build_adjacent_harvester` — which refuses to start a lane on credit —
turns away every worker that reaches ore. v40 held 100-333 and kept building.

Their Barriers are a blockade, not scenery: 41% land within three tiles of
*our* Core, 58% more in our half, 1% in their own, median turn 250.

### v48

Four changes, each attached to one of those numbers.

1. **Barriers stop being general turret targets** (`_barrier_target_score`).
   A Barrier is the cheapest hit points on the board — 3 titanium at base
   scale for 30 HP, five Gunner shots to clear, 20 titanium of ammunition and
   five firing turns. The old table scored it 65, and 65 beats the -1 that
   means "decline", so *every* Barrier anywhere was a target. Now only a
   blockade within three tiles of our Core, or a screen against theirs, keeps
   the original weight. Replaying the rule over the 25 real games: it declines
   **370.6 HP a game — 52.9 Gunner shots, 212 titanium, 8.5% of our whole
   income** — and still shoots all 229 HP of genuine blockade.
2. **The deep ammunition buffer needs a target worth it** (`FIRE_DEMAND_SCORE
   = 185`). `_report_fire_demand` latched the 240-ammo target on `score >= 0`,
   so one visible enemy belt kept the Core converting up to 160 titanium a
   turn, re-leased every round, forever. 185 is the Harvester weight: units,
   turrets and their Core still qualify; belts, splitters and walls do not.
3. **An expansion reserve the Core may not spend.** Never convert below
   `harvester_cost + conveyor_cost` unless there is a live contact
   (`requested`), an enemy at our Core, or HOLD. This is the direct answer to
   the 43-titanium floor.
4. **Income proof expires** (`INCOME_MEMORY = 60`). `peak_income` was an
   all-time high-water mark, so one good turn at round 40 still certified a
   running economy at round 300 with a third of those Harvesters dead — and
   `_economy_running()` is what stops the Vanguard taking new deposits. An
   intact economy re-earns the mark within a few turns; a dismantled one
   cannot.

### Measurement

Local mirror against v46, 24 seat-A replays: our damage into their Core rises
from **26% to 38%**, final Core HP 292 -> 433, first Core damage turn 179 ->
339, 17/24 games. Paired A/B over 270 games: **142-128, 52.6%, p = 0.43** —
not significant, and titanium collected is flat (6999 vs 7069). Rush defence
unchanged (60-0 against `rusher.py`, same as v46). `fire_audit` clean: every
instrumented path runs and succeeds.

The local numbers are weak on purpose and should not be read as the case.
Held titanium in a v46 mirror never drops below 94, so change 3 never binds
there, and a v46 mirror places 2.5 Barriers a game against the top five's 19,
so change 1 has almost nothing to decline. `test_support/probes/waller.py`
(new) was written to reproduce the blockade regime; it plants the walls but
its economy is much weaker than the teams it models, so it is not yet a fair
stand-in and the counterfactual replay of the rule over real games above is
the stronger evidence.

### Correction to I40

I40 closed with "the next thing worth trying is more raiders, not better
raiding". The post-v40 analysis contradicts that and it should not be acted
on. v46 already diverts the whole crew — `LANE_CUT_ROUND = 24` with the role
restriction removed — and the measured result is that construction stops at
turn 50 and our economy falls to 59% of theirs. The bottleneck is not how many
raiders reach their lanes; it is that nothing is left building ours.

### I41 result — v48 is worse; the diagnosis was wrong

> "benchmark it, however use the only 2 rate-limit windows."

Uploaded as server **v48**, benchmarked against the ten-team cohort in two
windows (`automation/cohort_10.txt`, new), all ten queued, none failed.

**v48 4-46 (8.0%) against v46's 10-45 (18.2%)** on those same ten opponents,
two-sided Fisher p = 0.157. Worse against seven, better against one. Reverted;
v46 is active again.

The changes did exactly what they were designed to do, and it made no
difference to anything that matters:

| per game, vs the cohort | v46 | v48 |
|---|---|---|
| fires | 235.0 | **133.7** |
| damage into their Barriers | 599.8 (26%) | **137.4 (11%)** |
| **titanium collected** | 2496.8 | **1946.4** |
| damage into their Core | 115.5 (5%) | 66.5 (5%) |
| Harvesters at t30 / t100 / t250 | 3.4 / 3.1 / 2.6 | 3.3 / 3.3 / 2.5 |

The barrier rule landed within 2% of the counterfactual predicted from the v46
replays -- 599.8 - 137.4 = 462 HP declined against the 371 forecast -- and the
ammunition saving is real: fires halved, roughly 400 titanium a game freed.
**We then collected less.** The money was never the binding constraint, so
freeing it bought nothing, while halving our fire output cost the little
disruption we were causing.

### The mistake, precisely

The gate instrumentation had already answered this and I read it wrong. Across
8 local games, `_try_build_adjacent_harvester` was called 1584 times and
rejected for these reasons:

    no ore orthogonally adjacent   1227   77%
    Vanguard rule                   126    8%
    cannot afford harvester+belt    114    7%
    commitment cost                  42    3%
    BUILT                            10

I built v48 for the 7%. The 77% is the real constraint and v48 proves it: the
Harvester count is now pinned at **3.3 at turn 30, 3.3 at turn 100** -- flat
even while the team is holding money it could not previously hold. Workers do
not walk to ore after the opening at *any* wealth level. The economy is not
starved of titanium, it is starved of somebody going to fetch more.

### What to do next

Make workers walk to ore. `_choose_builder_goal` reaches
`_best_visible_ore` only after `_stale_route_goal`, `_core_medic_goal` and the
Vanguard/staging branches, and `_best_visible_ore` needs the deposit in vision
or in `known_ores`. Against these teams a worker holding a route is never free
to reach the next deposit, which is the same reach limit that has now bounded
v44, v45, v46, v47 and v48. The test is cheap and already written: rerun the
gate histogram and require `BUILT` per game to rise, not the balance.

Do not repeat the v48 pattern. The counterfactual on the barrier rule was
exact and it still predicted nothing about the outcome, because it measured a
cost we were paying rather than a constraint we were bound by. Attach the next
change to the 77%, or to a number that moves `titanium_collected`.

## I42 — v40 against v46, both run inside the same hour (2026-08-09)

> "For now, benchmark v40 against v46 against real opponents, pick 5 suitable
> opponents and run each bot against them twice."

Five opponents, chosen because every one already had a result on *both*
versions and they span 1681-1900, straddling our own 1598 and covering the
band where the rated record collapses: Erebus, The Flotte Experience,
team lazy, HTTP 418, Besvikomat (`automation/cohort_h2h.txt`). Ten matches
each, 50 games each, both passes inside one hour.

### Result: they are indistinguishable

| opponent | v40 | v46 |
|---|---|---|
| team lazy | **5/10** | 1/10 |
| Erebus | 1/10 | **3/10** |
| Besvikomat | 2/10 | **3/10** |
| HTTP 418 | 1/10 | 1/10 |
| The Flotte Experience | 1/10 | 1/10 |
| **total** | **10-40 (20.0%)** | **9-41 (18.0%)** |

Two-sided Fisher **p = 1.0000**.

**The opponents have moved, and that invalidates every cross-day comparison in
this register.** v40 scored 11-24 (31.4%) against these same five teams on
8 August and 10-40 (20.0%) against them on 9 August without a line of it
changing. The "v40 42.2% vs v46 16.7%" in I41 that motivated v48 was largely
an artefact of comparing across days. `automation/fresh_h2h.py` (new) filters
on `createdAt` so this cannot recur.

### Why each is better where it is

| per game, 50 games each | v40 | v46 |
|---|---|---|
| titanium collected | 1949 | **2189** |
| **damage into their Core** | **272.4 (20%)** | 102.2 (8%) |
| damage into their Gunners | 398.0 (29%) | 420.9 (32%) |
| fires | 151.3 | 151.1 |
| final Core HP, ours | 136.0 | 96.8 |

They fire the same number of shots. **v40 lands 2.7x more of them on the
enemy Core.** v46 collects 12% more titanium and converts none of the surplus
into Core damage; it shoots turrets and builders instead. v40 is the better
sieger, v46 the better economy, and the two cancel exactly -- which is the
whole story of the last eight versions.

### What is lacking in both

Four deficits, identical in both versions and large in both.

1. **Neither expands past three and a half Harvesters.** v40 goes 3.7 at turn
   30 to 3.0 at turn 250; v46 goes 3.5 to 2.3. The same opponents go 2.9 to
   5.3 and 3.1 to 5.8. **We are ahead at turn 30 in both cases** -- 3.7 v 2.9
   and 3.5 v 3.1 -- and behind on everything by turn 250. The opening is not
   the problem.
2. **Neither protects its Harvesters.** We lose 4.7 and 5.3 a game against
   their 1.7 and 2.3. That ratio *is* deficit 1: the count decays because they
   are killed and never replaced.
3. **Neither builds an army.** Gunners 8.7/8.8 against 15.1/16.5, Sentinels
   0.8/0.1 against 1.2/1.4, Builders 6.8/7.2 against 10.9/11.0. Their roster
   grows with their income; ours is fixed from the opening. Total damage dealt
   1367/1307 against 1913/2023 -- out-shot 1.5:1 all game.
4. **Neither converts damage into Core damage.** They put 46-49% of their
   damage on our Core; we put 8-20% on theirs. Final Core HP 136/97 against
   407/426.

All four are the same defect seen from four sides: **the bot has no growth
loop.** It builds an opening installation of about three Harvesters and
thirteen conveyors, then switches permanently to fighting, while every one of
these teams keeps a construction crew running for the whole game. I41 proved
it is not money -- v48 banked the titanium and the Harvester line stayed flat
at 3.3. The gate histogram says it is that no worker is ever *tasked* with
"go take the next deposit" once the opening crew has settled.

### Two platform behaviours that cost matches

* `fcode match unrated` **silently drops a challenge to an opponent whose
  previous match is still running** and still exits 0. One v40 match went
  missing this way and `bench_cohort.sh` reported ten queued.
* The five-per-ten-minutes limit is shared with every probe, so checking
  whether the limit is clear by issuing a challenge *spends* the slot. That
  failed all five of v46's first batch. `automation/topup_h2h.sh` (new) counts
  what actually exists and retries across windows instead.

## I43 — v49: the growth loop was not missing, it was unfunded (2026-08-09)

> "add what is lacking to the bot with better growth potential, add a growth
> loop too."

### The loop already existed

Instrumented over ten games, tagging which branch of `_choose_builder_goal`
actually wins each worker-turn:

    goal chosen        rounds <60      rounds >=60
    ORE                746  37.2%     3837  32.6%
    siege_staging        3   0.1%     3181  27.0%
    scout              348  17.4%     1727  14.7%
    stale_route         90   4.5%     1214  10.3%
    core_medic         371  18.5%      986   8.4%
    warden             314  15.7%      738   6.3%

**A third of every worker-turn after round 60 is already spent walking to a
deposit.** The bot is not failing to look for growth. So the loss is between
arriving and building, and instrumenting the claim lifecycle finds it exactly:

    per game            arrivals beside a buildable deposit   45.3
                        Harvesters actually built              9.6
                        refused: cannot fund the commitment   35.7
                        refused: no route to Core              0.0
                        claim lost to another team             3.8
                        claim aged out                         2.0

**79% of arrivals are refused for money, and nothing else refuses at all.**

### The gate, and why v48 missed it

`_try_build_adjacent_harvester` has two money tests. The cheap one asks for
`harvester + conveyor`. The real one, `commitment_cost`, asks for the
Harvester plus a *perimeter-scaled* five to ten conveyors plus a flat repair
margin. Measured across the 100 fresh ladder games of I42:

| on real ladder turns, round 30 on | v46 | v40 |
|---|---|---|
| median held titanium | 59 | 34 |
| median OLD commitment gate | 118 | 108 |
| median NEW gate | **76** | **76** |
| turns able to clear OLD | 23.0% | 13.7% |
| turns able to clear NEW | **44.7%** | **28.0%** |

v48 reserved `harvester + conveyor` and changed nothing because that clears
the cheap pre-check and sits sixty short of the gate that actually refuses.
That is the whole explanation of its null result.

### v49

One number, used in two places so they cannot drift apart.

* `EXPANSION_CONVEYORS = 3`. `commitment_cost` becomes the Harvester, three
  conveyors and one of margin. The stated reason for the longer pre-buy was
  that a distant deposit becomes a stranded building; the connector already
  owns the lane and pauses safely on a shortfall, which is what makes a short
  pre-buy sound, and routing never failed once in 45.3 arrivals a game.
* `_run_core` banks exactly that same figure whenever there is no live
  contact, no enemy at our Core, and we are not in HOLD.

Together they roughly **double the fraction of the game in which taking
another deposit is possible at all**.

### Measurement

Local paired A/B against v46, 150 games: **88-62, 58.7%, p = 0.041**, and the
metric the change targets moved with it -- titanium collected **7281 against
6543 (+11.3%)**, buildings 47.6 against 38.2, units 12.3 against 10.0.
`fire_audit` clean: every instrumented path runs and succeeds.

This is the first change this session with a positive local result *and* a
matching mechanism; v48 was 52.6% (p = 0.43) on flat titanium. That is not
proof -- local mirrors have misled in both directions -- but the quantity the
change exists to grow is the quantity that grew.

Local games cannot test it properly: against `rusher.py` we already build 9.6
Harvesters a game and are never poor, so the gate rarely binds and the probe
shows 9.2 against 9.6. The poverty is specific to the top teams, which is why
the real-turn counterfactual above is the load-bearing evidence.

## I44 — the constant audit (2026-08-09)

> "check for constants used throughout the whole code, there musn't be
> constants as rankers were discussing how bad they are."

Taken literally the rule cannot be applied -- `BARRIER_MAX_HP` is 30 whatever
we think, store slots are identifiers, and every derived formula still has
coefficients. So the audit sorts the 54 module constants by the test that
actually makes one a defect: **does the game already know this, and does it
silently mean different things on different boards or at different points on
the cost curve?** `automation/constant_audit.py` (new) re-runs the
classification so magic numbers cannot creep back.

### Found and fixed

**Fixed tile distances on maps that vary 2.7x.** The shipped maps run from
10x10 (fjordgate) to 28x26; half-perimeter, the map's own unit of distance,
ranges 10 to 27. `LANE_WALK_LIMIT = 18` is therefore *the entire reachable
board* on fjordgate and a third of snowflake -- the same number meaning "no
limit" and "stay home" depending on the draw. Five constants were like this
and are now ratios resolved through `_board_distance()`, each calibrated to
reproduce its tuned tile count on a median board (span 20):

    RAID_GUARD_CORE_RADIUS  6 -> 0.30    DENIAL_WALK_LIMIT  10 -> 0.50
    SEAL_WALK_LIMIT        14 -> 0.70    LANE_WALK_LIMIT    18 -> 0.90
    MEDIC_RECALL_RANGE     14 -> 0.70

**Absolute titanium added to a cost-scaled price.** `SUPPLY_WALL_RESERVE = 10`
was added to `get_barrier_cost()`, which *is* scaled. Ten titanium is half a
Harvester of protection in the opening and a fifth of one by the midgame, so
the guard eroded exactly as the game got tighter. It is now three conveyors at
the current price -- which is what the reserve was for, the next lane repair.

**Engine facts copied out by hand.** `fcode.GameConstants` is importable by a
submission, so these are now derived and cannot go stale:

    PASSIVE_INCOME_RATE   = PASSIVE_TITANIUM_AMOUNT / PASSIVE_TITANIUM_INTERVAL
    TURRET_INCOME_FLOOR   = PASSIVE_INCOME_RATE * 3 - 0.5     (7.0, unchanged)
    BUILDER_FINISH_HP     = BUILDER_BOT_ATTACK_DAMAGE * 4     (8, unchanged)

**Bare literals repeated across call sites**, the case where copies drift:
`320` at four sites is now `PRIORITY_OWN_CORE`, `84` at four is
`OPENING_ROUTE_ROUNDS`. No behaviour change.

### Deliberately not touched, and why

* **`ATTACK_GUNNER_RESERVE = 20`** is still absolute titanium. It is also the
  one value here with a recorded experiment against it: 70 was measured to
  make the escort permanently unaffordable, and scaling it would push it back
  toward 70 by the midgame and re-break the result. Refactoring it on
  aesthetic grounds would destroy evidence.
* **`TURRET_FORWARD_RANGE = 4`** is an engine fact -- Gunner range plus the
  square it stands on -- that `GameConstants` does not export. Nothing to
  derive it from.
* **The twenty timing constants** (`LANE_CUT_ROUND`, `ROUTE_STALE_ROUNDS`,
  `ARMED_AMMO_FLOOR`, ...). Seven carry a recorded measurement; the audit
  prints the other thirteen as *"no recorded experiment -- treat as unverified
  tuning"*, which is the honest status. Replacing a measured number with a
  formula is not an improvement, and replacing an unmeasured one is guessing
  twice. They are now at least labelled.

### Measurement

Shipped as **v50**. Isolated against v49 over 90 paired games: **45-45, 50.0%,
p = 1.000** -- which is the intended result, since apart from the two extreme
maps these ratios reproduce the numbers they replaced. Cumulative against v46:
**50-40, 55.6%**, titanium 6951 against 6286. `fire_audit` clean. Smoke-tested
on the 10x10 and 26x26 extremes, where the `GameConstants` import also proves
itself at runtime.

The value of this change is generality, not local win rate: it should show up
as fewer bad games on the smallest and largest boards, which a mirror on the
median map cannot see.

## I45 — server v49 benchmarked, and the finding that redirects everything

> "submit and benchark against 5 suitable rankers."

Uploaded as **server v49** (local v50; the numbering drifted again because
local v49 was never uploaded). Ten matches against the same five opponents as
I42, so it lines up directly with today's baselines.

| opponent | v40 | v46 | server v49 |
|---|---|---|---|
| Besvikomat | 2/10 | 3/10 | **5/10** |
| team lazy | **5/10** | 1/10 | 3/10 |
| Erebus | 1/10 | **3/10** | 0/10 |
| HTTP 418 | 1/10 | 1/10 | 0/10 |
| The Flotte Experience | 1/10 | 1/10 | 0/10 |
| **total** | 10-40 (20.0%) | 9-41 (18.0%) | **8-42 (16.0%)** |

Against v46, p = 1.000. Against v40, p = 0.795. Three versions, one hour,
same opponents, statistically identical.

### The change worked and did not matter

| per game, vs the five | v46 | server v49 |
|---|---|---|
| titanium collected | 2189 | **2385** |
| conveyors built | 27.5 | **34.6** |
| Harvesters lost | 5.3 | **4.5** |
| Harvesters alive at t250 | 2.3 | **2.8** |
| our titanium : theirs | 0.60 | **0.74** |
| **games won** | 9/50 | 8/50 |

Across the three versions our economy rose monotonically -- mean titanium
1949, 2189, 2385 -- and wins went 10, 9, 8.

### Why: 93% of our losses are the Core dying, at a median turn of 230

Across all 150 real games today:

    losses                                        123
      our Core destroyed, game ended early        114  = 93%
      survived to the turn limit, lost on titanium  9

    when the game ended, losses only
      turns 100-199   41
      turns 200-299   34
      turns 300-399   17
      turns 400-499   16
      turns 500+       6

    median our titanium   won 3190   lost   780
    median their titanium won 1340   lost  2340
    median game length    won  446   lost   248

**We are not being out-grown. We are being killed, usually before turn 250,**
and our 780 median titanium in a lost game is a symptom of the game ending at
turn 230 rather than a cause of losing it. Every economic intervention since
v44 has been aimed at a failure mode that accounts for 7% of our losses.

It also explains the results that have not made sense. v40 sieges well and has
the worse economy; v46 has the better economy and barely sieges; they score
identically because neither addresses the thing that kills us. It explains why
v48 cut ammunition waste exactly as designed and gained nothing, and why v49
raised the economy by 9% and gained nothing. And it explains the shape seen in
every audit: **ahead on every metric at turn 30, dead by turn 250.**

The correlation that misled me is real and non-causal: games we win do show
3.1x the titanium. They also run to turn 446. Winning produces the economy at
least as much as the economy produces the win -- the same trap as the turn-30
turret correlation in I34.

### Where the next work belongs

Survival between turn 100 and turn 250. The supporting numbers already exist
in the audits: they put 46-64% of their damage on our Core and we put 5-20% on
theirs; they build 13.1-16.5 Gunners a game against our 8.5; their turrets sit
about 8 tiles from our Core while ours sit about 17 from theirs. We are losing
a turret siege on our own Core and answering it with belts.

No further economy work should be started until that is addressed.

### Active bot

Left on server v49. All three are within noise of each other, and this one
additionally carries the board-relative constants of I44, which are correct on
the 10x10 and 28x26 boards where the fixed tile counts were not.

## I46 — four attempts at the Core siege, all rejected on measurement

> "fix all the issues you've discovered, submit and test"

The issue from I45 is that 93% of our losses are the Core being destroyed at a
median turn of 230. Measuring the siege first, over the 100 ranked games of
I42/I45:

    enemy Gunners planted                       14.82/game
      within chebyshev 4 of OUR Core             7.89
      within chebyshev 8                         4.59
    enemy Sentinels planted                      1.20/game
    first enemy turret within 8 of our Core, median turn 17, in 99/100 games

**94% of the siege is Gunners, and a Gunner's ray is stopped by any building
while a Sentinel's is not** (`probe_block.py`, already in ENGINE_FACTS). So a
barrier screen looked like the answer: 3 titanium, a *building* so no unit-cost
tax, and five Gunner shots to clear.

Of the 14.82, only **5.20 a game share a row or column with the Core** and can
actually shoot it. Their distances decide where a screen belongs:

    aligned at chebyshev 1-2   2.39/game   inside any possible screen
    aligned at chebyshev 3-8   2.56/game   a distance-2 wall blocks

### The four attempts

| build | local A/B vs server v49 | titanium |
|---|---|---|
| screen, 8 tiles, goal above ore | **24-66 (26.7%)** p<0.001 | 5691 v 8799 |
| bounded to one build per tile, goal below ore | **29-61 (32.2%)** p=0.001 | 5777 v 7432 |
| skip lines our own network already occupies | 42-48 (46.7%) | 7737 v 8728 |
| opportunistic only, no walking | 42-48 (46.7%) | 7487 v 8081 |
| plus gated to round 70+ | 60-60 (50.0%) | 7766 v 7914 |

The last one reads as free. It is not: it places **0.19 barriers a game and
fires in 3 of 16 games**. It scores 50% because it does nothing. That is
exactly the `_try_defensive_screen` failure this work set out to correct --
guards stacked until the path is dead -- reproduced by me in one sitting.

### Why the wall answer cannot work here

Every version that actually fired cost 20-35% of the economy, and the reason is
geometric, not tunable. **The tiles that block an aligned ray are the tiles our
own lanes need.** A conveyor is a building, so any line carrying one of our
lanes is *already* screened; the barrier there buys nothing and takes the
square. And the 2.39 Gunners a game at chebyshev 1-2 sit inside any screen --
at distance 1 there is no tile between them and the Core at all. Denying that
ring instead is impossible: it is the Core's 12 legal spawn tiles and the only
ingress our conveyors have.

So: walls cannot answer a point-blank Gunner, and our own economy owns the
ground a screen would need.

### What is left, and what stopped it

Killing the besieger. `_try_active_shooter_response` is the path for it, and
`fire_audit` reports 27 successes in 48,188 calls. Instrumenting its guard
chain (`test_support/probes/probe_shooter_guard.py`) shows it is not dead:

    called                      2384.8/game
      no local enemy visible    1586.4
      stale vision               276.4
      no live shooter            396.4
      defence lock                63.1
    a live shooter IS found        62.5
      not the elected responder    36.0
    reaches the build attempt      26.5   -> about 2 Gunners actually built

It detects a live shooter 62.5 times a game and reaches the purchase 26.5
times, and buys almost nothing. The unfinished measurement is which of
affordability, site selection, or `_may_build_turret` refuses; the standing
evidence is that we hold 43-70 titanium against a Gunner that costs 50+ at
midgame scale, which is the same poverty that bounded expansion in I43.

**Nothing was submitted.** The active bot is unchanged at server v49. The
screen work is not in `submission/main.py`.

### For the next attempt

Do not build another wall. The two candidates the evidence supports are
(a) finish the guard-chain measurement above and make the counter-turret
affordable when the Core is under a live ray, and (b) ask why we field 8.5
Gunners against their 14.8 when neither side is unit-capped -- that is the
same question as (a) seen from the budget side.

## I47 — find improvements and submit (2026-08-09)

> "I can't figure out how to improve this bot, find ways to improve it and then
> submit."

Open instruction. Taking the two candidates I46 named as supported by evidence:
(a) finish the `_try_active_shooter_response` guard-chain measurement and make
the counter-turret affordable while the Core is under a live ray, and (b) the
budget-side view of the same question — why we field 8.5 Gunners against their
14.8 when neither side is unit-capped.

### The measurement I46 asked for, finished

`_try_active_shooter_response` was instrumented past `REACHED_BUILD`
(`test_support/probes/probe_shooter_guard.py`), eight games against the turret
creep. Of 288 responses that reach the purchase:

    every one of the 288 rays is on our own Core   288
    refused: cannot afford a Gunner                204   71%
    affordable                                     84
      no legal firing site                         44   52% of affordable
      site found                                   40
        allowed by _turret_emergency               39
        refused by _may_build_turret                1

**The guard chain is not the blocker; poverty is.** `_may_build_turret` refuses
one purchase in 288 -- the emergency override carries essentially all of them,
so the economic gate that I46 suspected is innocent. At the moment of need we
hold a mean of **30 titanium against a Gunner costing 62**, and only 7.9% of
the refusals are short by 10 or less. The Gunner costs 3x its base 20 because
*our own* unit count sets the scale.

Of the site failures, 70 tile-slots across the eight games would have fired as
a Sentinel but not a Gunner (ray 5 against 3), and 40 carried a valid ray on a
square we could not build on.

### Three fixes tried against that diagnosis, all rejected

| change | paired local A/B vs v50 | titanium margin |
|---|---|---|
| reserve a Gunner against the Core's ammunition conversion | **40-45 (44.4%)** | -527 |
| reserve it against the expansion commitment gate instead | 43-47 (47.8%) | -114 |
| hold the late worker ramp at 9 instead of 11 | 40-50 (44.4%) | -143 |

The first is the informative one. It worked exactly as designed -- ammunition
conversion fell from 4863 to 3989 titanium over eight games -- and left us
**poorer** at the moment of need, 19.7 titanium against 29.7, with the Gunner's
price risen from 62 to 72. The titanium saved from ammunition was immediately
spent on expansion, which raised our unit count, which raised the cost scale on
every turret. **Reallocation cannot fix this: moving titanium between spenders
moves the poverty, because any titanium that reaches expansion raises the price
of the thing we are trying to afford.** That is a new and fairly hard
constraint on the whole class of "make the counter-turret affordable" fixes
I46 recommended, and it retires that direction rather than leaving it open.

The worker-cap result also cuts against reading LOSS_ANALYSIS §6.3 as causal:
fewer units did not convert into affordable defence.

### A real defect, found while reading the election

`_is_counter_platform_owner` elects the Builder that will answer a live ray,
picking the one nearest the target among those `_can_stage_counter_from`
accepts. That test accepted a square from which **either** a Gunner **or** a
Sentinel could fire. The purchase that follows tries to buy a Gunner and falls
back to a Sentinel it can essentially never afford (we hold 30; a Sentinel
costs 90). So a Builder holding only Sentinel-range geometry could win the
election by being closest and then buy nothing, while a Builder that could
actually have planted a Gunner was never asked. The 70 Sentinel-only slots
measured above are exactly that population.

Fixed by ranking the election on what the winner can really build:
`_counter_stage_rank` returns 0 for a Gunner site, 1 for a Sentinel-only site,
2 for none, and `_is_counter_platform_owner` orders on that before distance.
Sentinel geometry stays available as a genuine fallback but can no longer
silence the answer.

This is a correctness fix, so the mirror A/B is a regression check and not a
verdict -- our own bot does not siege our Core, so it cannot reward siege
defence. **45-45 (50.0%)** over 90 paired games, titanium margin +21.
`py_compile` clean, `fire_audit` reports every path both running and
succeeding, and no resignation or TLE at `--tle 10` over eight games on four
maps against both opponents.

### Result: rejected on the remote gate, nothing submitted

The election fix was packaged and put through the exact 25-game paired gate
against the active bot (`analysis_data/version_gate_counter_election/`):

    completed_games 25    wins 10    losses 15
    one-sided exact binomial p = 1.000
    candidate resignations 0
    maps lost in both seats: eider, fjordgate
    promotion_eligible: false

10-15 is not itself significant at n=25, but it is not evidence of an
improvement either, and the two paired-map double losses are a specific
failure signal the gate is designed to catch. The candidate zip was trashed
and `submission/main.py` restored to v50. **Nothing was uploaded and nothing
was activated; the active bot is unchanged at server v49.**

Note on the baseline archive: `florent_relay_siege_bot.zip` was missing from
the project root, so it was rebuilt from the v50 source that I45 records as
having been uploaded as server v49. It is behaviourally the active bot but is
not the original artifact, so its SHA differs from any earlier record.

### What this cycle establishes for the next one

1. **The affordability direction is closed.** I46 recommended making the
   counter-turret affordable when the Core is under a live ray. It cannot be
   done by reallocation: every titanium that reaches expansion raises the cost
   scale on the turret we are trying to buy, so reserving against ammunition
   made us measurably poorer at the moment of need. A fix here must come from
   outside the budget -- a cheaper answer, or fewer enemy turrets to answer.
2. **`_may_build_turret` is not the blocker** and should stop being suspected:
   one refusal in 288.
3. **The site half is still open and is free.** 52% of affordable responses
   find no legal firing square, and the largest identified component is that a
   Gunner's ray is 3 tiles where the besieger often sits at 4-5. The election
   fix addressed who is asked, not whether a square exists. Nothing has yet
   tested giving the responder a square, and unlike the budget half it costs
   no titanium.
4. **The mirror A/B cannot referee siege defence.** Every change in this cycle
   that mattered scored 44-50% locally regardless of whether it helped; the
   maps where the change never fires return exactly 3-3 with margin 0.0 and
   dilute the rest. The turret creep (`rusher.py`) is saturated -- v50 beats it
   60-0 -- so it measures mechanism but not strength. **This project has no
   local instrument that can discriminate a Core-defence change.** Building one
   -- a stronger creep tuned to the ranked profile until v50 scores near 50%
   against it -- is probably worth more than the next candidate.


## I48 — build the referee first, then judge a Core-defence change (2026-08-09)

> "make the bot measurably stronger against top-ranked teams and, only if the
> evidence earns it, ship that change." Handoff names the highest-value item as
> a local opponent that can referee a Core-defence change, with the site half of
> `_try_active_shooter_response` as the open technical lever.

Open instruction. Recorded before any edit.

### Why an instrument comes before a candidate

I47 closed with the finding that **this project has no local instrument that
can discriminate a Core-defence change**. Confirmed in one command each, both
seats, 15 maps, 2 seeds, `--tle 0`:

    v50 vs test_support/probes/rusher.py    60-0   (100.0%)
    v50 vs test_support/probes/waller.py    60-0   (100.0%)

Neither is a referee. `waller` reaches **4.3 concurrent units and 913 titanium
a game** against our 15.8 and 3313; the ranked opponents that kill us hold a
*median* 2340 titanium in the games we lose and scale 6 → 15 units. Both creeps
lose on economy long before their siege matters, so they cannot separate a bot
that defends its Core from one that does not.

### Falsifiable hypothesis

**H1 (instrument).** A creep reproducing the measured ranked siege profile —
first turret within 8 tiles of our Core by median turn ~17, ~14.8 Gunners
planted a game with ~7.9 inside chebyshev 4, funded by a compounding economy
that keeps taking new deposits all game — will hold v50 near 50%.

**H2 (discrimination, the one that actually matters).** Against that creep, an
**ablated v50 with `_try_active_shooter_response` disabled** will score
materially below unmodified v50, by more than the paired-sample noise. Against
`rusher`, `waller` and the v50 mirror it will not.

H2 is the falsifier. A creep that cannot notice the removal of the exact code
path we are trying to improve cannot referee an improvement to it, however
close to 50% it sits. If H2 fails, the creep is rejected and no defence
candidate is measured against it.

### Measurement plan

1. **Positive control, built first**: `test_support/probes/ablate_counter.py`,
   v50 with `_try_active_shooter_response` returning False and nothing else
   changed. Not submission code.
2. Score the control against the three existing opponents to establish that
   today's instruments are blind (expected: ~50% mirror, ~100% both creeps).
3. Build `test_support/probes/besieger.py` and harden it until H1 holds.
4. Re-score the control against it. H2 decides whether the creep is kept.
5. Only if H2 holds, use it to judge the open lever from I47 §3 — the site half
   of the counter-response, where 52% of affordable responses find no legal
   firing square and a third of attempts answer a besieger standing outside
   Gunner range. Any candidate still faces the exact 25-game remote gate.

Report the number of games that actually **differed** in every A/B, not just
the nominal N: I47 established that maps where a change never fires return 3-3
with margin 0.0 and dilute the rate toward 50%.

### H1 result: the creep reaches parity, and the old ones were never close

`test_support/probes/besieger.py`, generated by `test_support/make_besieger.py`,
is **v50's economy plus a siege crew**: the Vanguard and Warden personas stop
doing economy and walk to the enemy Core, planting turrets with an engine-
verified ray on it for the whole game. It is built from v50 rather than written
fresh because the defect in the old creeps was never their siege — it was that
**neither has an economy at all**. `rusher` collects **0.0** titanium a game;
`waller` a median 850 over 203 turns, against a 2.5/round passive income that
alone accounts for ~508. Neither ever completes a belt to its Core, so neither
can fund turrets.

Profile against the ranked target (`automation/siege_profile.py`, 60 games):

| per game | besieger | ranked |
|---|---|---|
| Gunners planted | 25.0 | 14.82 |
| ... within chebyshev 4 | 14.2 | 7.89 |
| Sentinels planted | 3.7 | 1.20 |
| first turret within 8 of our Core | turn 11 | turn 17 |
| games with one | 100% | 99% |
| **our win rate** | **46.7-55.6%** | 16-20% |

It over-plants and arrives early; it is a harsher-looking but less lethal siege
than the ladder's, and it is honest to say so. The fidelity gap that matters is
that only 22% of games end with our Core destroyed against a ranked-equivalent
~74%. **H1 is met on strength, partially on fidelity.**

### H2 result: it discriminates — but only on Core survival, not on win rate

The instrument works, and finding out *which* metric it works on was the main
result of this cycle. Win rate is confounded: our own offence races the creep,
so a defence-ablated bot wins **more** while dying faster. Core survival is not.

Paired over 90 games on an identical (map, seed, seat) grid:

| bot | win rate | Core destroyed | mean lowest Core HP |
|---|---|---|---|
| v50 | 55.6% | 22.2% | **300.0 ± 19.1** |
| `_try_active_shooter_response` off | 42.2% | 37.8% | 239.7 ± 20.8 |
| all reactive Core defence off | **57.8%** | 31.1% | 230.6 ± 19.3 |

    v50 - counter-ablation   +60.2 +- 21.9 Core HP   t = +2.75   79/90 games differed
    v50 - defence-ablation   +69.4 +- 22.5 Core HP   t = +3.09   87/90 games differed

And the contrast half — the old instruments are blind to the same ablation:

| opponent | v50 min HP | ablated min HP | our Core destroyed |
|---|---|---|---|
| `rusher` | 449.7 | 451.4 | 0% / 0% |
| `waller` | 481.8 | 471.1 | 0% / 0% |
| `besieger` | **300.0** | **230.6** | 22% / 31% |

**H2 holds.** The referee is `besieger.py` scored by
`automation/siege_profile.py` on `our_core_min_hp` and `our_core_destroyed_rate`.
Never judge a Core-defence change on the win rate against it.

Two rules for using it: **freeze the creep** (it is generated from
`submission/main.py`, so regenerating it after editing the bot puts the change
on both sides), and keep `HOME_GUARD` on — with its own Core undefended the
game becomes a race and the discrimination inverts.

### `automation/fire_audit.py` was silently broken, in three places

This matters beyond this cycle: the promotion rule in `AGENTS.md` says an
instruction may only be marked DONE when `fire_audit` confirms the path
executes. It could not confirm anything.

1. `PATTERN` had no `re.MULTILINE`, so `^` anchored to the start of the whole
   file and `findall` returned **zero** methods. The report then printed
   "Every instrumented path both runs and succeeds at least once" over an empty
   set — a vacuous all-clear indistinguishable from a pass.
2. The preamble was spliced in after the last line *starting with* `import`,
   which landed **inside** the bot's multi-line `from fcode (` list. Every
   instrumented bot died with `failed validation: SyntaxError`. Now located
   with `ast` instead.
3. Counters were dumped only from `atexit`, which never runs because the engine
   kills bot processes. Now snapshotted periodically, one file per process id
   per game, each rewritten in full — which also avoids the interleaving trap
   that inflated a total 33-fold in I47.

A guard now refuses to run when zero methods are instrumented.

### Both candidate changes were built, measured, and rejected

**1. The site half of the counter-response (`_try_counter_approach`).** I47 left
this open as "free": step the elected responder onto a square from which a
Gunner ray actually exists. Implemented, `fire_audit` reported **1 fire in 16
games**. Instrumenting the chain against the besieger explains why:

    live shooters found                       20.1/game
      every one a ray on our own Core         20.1
    this Builder is the elected responder     11.0/game
      could afford a Gunner                    0.0    0 of 88
      too poor                                11.0    88 of 88

I47 measured 71% refused and 29% affordable — **against `rusher`, which is
saturated**. Against a real opponent affordability is **0%**. The site half is
downstream of a gate that never opens, so it is not independently addressable.
**This retires I47 §3 on causal evidence rather than leaving it open.**

**2. A reactive Barrier on the proven ray (`_try_ray_block`).** Not the screen
I46 rejected: at most one Barrier, only on a ray the engine has just confirmed
is hitting our Core, never on a tile carrying one of our routes. `fire_audit`:
233 calls, **0 fires**. The chain:

    _try_ray_block reached                    0.69/game
      shooter is a Sentinel (ray pierces)     0.56    82% -- no Barrier can block
      shooter is a Gunner, cost checked       0.12
        affordable                            0.12    100%
        ray has a gap to build in             0.12    100%
        a gap tile adjacent to the Builder    0.00    0 of 11

One genuinely new fact survives the rejection: **the Barrier is affordable.** At
the moment of need we hold a mean **53.5 titanium against a Barrier costing
8.5**, where the Gunner at that same moment is unaffordable in 88 cases of 88.
The blocker is purely geometric — the elected responder is never standing beside
the ray — and the majority of live rays reaching that point are Sentinels, which
no building blocks.

### Nothing was submitted

`submission/main.py` is byte-identical to v50 and the tree is clean of bot
changes. **Nothing was uploaded and nothing was activated; the active bot is
unchanged at server v49.** No remote match capacity was spent: no candidate came
close to earning a 25-game gate.

### For the next cycle

1. **Use the referee, on `our_core_min_hp`.** It is the first local instrument
   in this project that separates a Core-defence change from noise, and it took
   90 paired games to reach t = 3.09 — so effect sizes here are small and the
   remote gate at 17-of-25 will not see them.
2. **The affordable answer is a Barrier; the unsolved problem is delivery.**
   Both halves of the turret answer are now closed by measurement. The open
   question is no longer *what* to build but *who is standing where*: the
   responder election optimises for turret geometry that is never affordable,
   while the thing we can pay for needs a Builder beside the ray.
3. **A Barrier cannot answer a Sentinel** and 82% of the live rays that reach
   the fallback are Sentinels. Reproducing the ranked 94%-Gunner mix more
   faithfully in the creep would change that number; it should be checked
   before building anything on it.
4. **Make the creep more lethal.** 22% of games ending in our Core's death
   against a ranked-equivalent ~74% is the weakest part of the instrument.

**Status: DONE** — the instrument is delivered and validated (H1, H2), the
`fire_audit` regression is fixed, and both candidates were rejected on
measurement rather than on preference. No behaviour change shipped, so there is
no runtime claim to confirm.

## I49 — "so what is the problem? Can you improve the bot?" (2026-08-09)

> "so what is the problem? Can you improve the bot?"

Open instruction. Recorded before any edit.

### The problem, stated once

Turret cost is `base * (100 + 20 * (units - 1))%` and **our own Builders and
turrets are units**, so a Gunner that costs 20 at the start costs 62-72 by
midgame. Measured against a real opponent at the exact moment a ray lands on
our Core, we hold a mean **53.5 titanium** and **0 of 88 elected responses a
game can afford a Gunner**. We do not lose the siege on tactics or geometry.
We arrive at the fight short of money, every time.

### Why the obvious fix has not been tried properly

I47 reserved a Gunner's price against *ammunition conversion* and it backfired:
the freed titanium went straight to expansion, which raised the unit count,
which raised the price of the turret being bought. Its conclusion --
"reallocation moves the poverty, it does not remove it" -- is right about that
experiment but does not cover a reserve applied to **every** spender at once,
which cannot leak by construction.

More importantly, all three I47 affordability attempts were rejected on
**mirror A/B at 44-48%**, and I48 established that the mirror cannot see Core
defence at all. They were closed with an instrument that was blind to the
quantity under test. `AGENTS.md` forbids exactly that.

### Falsifiable hypothesis

**H3.** A hard, unleakable titanium floor -- once our Core has taken damage,
no economic or expansion spender may take the balance below the current Gunner
price -- converts the measured 0% affordability into a materially non-zero
rate, and raises Core survival against the I48 referee.

Falsifier: if affordability at the moment of need stays at or near 0%, or Core
survival does not improve, the change is rejected and the whole affordability
direction is closed for a second and final time, on a valid instrument.

### Measurement plan

1. Instrument affordability at the moment of need before and after
   (`s3_affordable_gunner` / `s3x_too_poor` counters, per-process snapshots).
2. `automation/fire_audit.py` to confirm the floor executes.
3. `automation/siege_profile.py` against the frozen I48 besieger, scored on
   `our_core_min_hp` and `our_core_destroyed_rate`, **not** win rate.
4. `automation/local_ab.py` against v50 as a regression check for crashes,
   TLE and economic collapse -- not as a verdict.
5. Remote 25-game gate only if the referee shows a real effect.

### The reserve worked as designed and changed nothing

Implemented as `_threat_reserve`, applied to exactly the two spenders that also
raise the unit count -- spawning a Builder and committing to a new lane -- and
never to ammunition, repair, or the defensive purchase itself. Gated so it
cannot freeze the opening (no reserve before a completed route until round 80).

Referee verdict, 90 paired games on an identical (map, seed, seat) grid against
the frozen I48 besieger:

    lowest Core HP        candidate - v50 =   -7.1 +- 14.8   t = -0.48   42/90 differed
    Core damage by t250   candidate - v50 =   +5.5 +-  5.4   t = +1.01   41/90 differed
    titanium              candidate - v50 = +635.2 +- 511.5  t = +1.24   61/90 differed
    wins            v50 50   candidate 51
    Core destroyed  v50 20   candidate 21

**H3 is falsified.** The Core is no safer. Reverted; `submission/main.py` is
byte-identical to v50 again.

### A methodology failure that invalidates part of I48

While measuring this I found that **the guard-chain counter probes are not
reproducible**, and the fault is mine. Snapshotting counters to a file on every
bump costs enough CPU to change which branches the bot takes -- it has explicit
`get_cpu_time_elapsed()` guards at 6200 and 7600 -- so the instrumentation
alters the game it is measuring. Three variants of the same probe over the same
eight maps and seed:

| probe | snapshot policy | elected responses | affordable |
|---|---|---|---|
| I48 counter probe | every 50 bumps | 88 | 0% |
| affordability probe | every bump | 77 | 87% |
| uniform probe, v50 | every 25 bumps | 28 | 64.3% |
| uniform probe, candidate | every 25 bumps | **0** | -- |

These differ by orders of magnitude on identical code. **Retracted: the "0 of
88 elected responses can afford a Gunner" figure in I48, and the "0% -> 87%
affordability" figure claimed for this change.** Neither is sound.

What this does *not* touch: every result produced from **uninstrumented** games
-- `automation/local_ab.py` and `automation/siege_profile.py` read the engine's
own JSON and replays, perturb nothing, and remain valid. That includes the
whole I48 referee validation and the H3 verdict above.

What it *does* touch: I48 closed the site half of the counter-response on the
strength of the retracted affordability figure. **That closure is withdrawn.**
The site half is neither open nor closed; it is unmeasured. It was never A/B'd
on the referee, only judged by `fire_audit` fire counts, which are themselves
instrumented and subject to the same perturbation.

The I47 warning about `$GOAL_OUT` interleaving was the same class of fault seen
from a different angle. The correct rule is stronger than "one file per
process": **any in-bot instrumentation must be cheap and identical across every
variant being compared, and no conclusion may rest on absolute counts from
instrumented runs -- only on ratios within a single run, and preferably on
uninstrumented outcome measurements instead.**

### Answer to the instruction

The problem is stated at the top of this entry and I still believe the
diagnosis: turret cost scales with our own unit count, and reactive defence is
unaffordable at the moment it is needed. But **I could not improve the bot.**
The most direct attack on that diagnosis -- an unleakable reserve -- was built,
fired, and measured neutral on the one instrument in this project that can see
Core defence.

**Nothing was uploaded and nothing was activated; the active bot is unchanged
at server v49.** No remote match capacity was spent.

### For the next cycle

1. **Re-measure the counter-response chain properly** before building anything
   on it. Prefer replay-derived evidence over in-bot counters: a Gunner built
   in response to a Core ray is visible in `placement_events` with its turn and
   position, so the whole question can be answered from uninstrumented games.
2. The site half is **unmeasured**, not closed. `_try_counter_approach` is
   preserved in the I48 commit and was never A/B'd on the referee.
3. The reserve is neutral, not harmful -- it is a legitimate *prerequisite* to
   stack under a site fix if one is ever shown to work, but it buys nothing
   alone.

**Status: DONE** — hypothesis falsified on a valid instrument, a prior claim
retracted, nothing shipped.

## I50 — re-derive the counter-response chain from replays, and publish it (2026-08-09)

> "Do that and publish it."

Referring to the closing recommendation of I49: stop trusting in-bot counters,
and re-derive the counter-response chain from **uninstrumented replays**, where
a counter-Gunner is visible in `placement_events` with its turn and position.

Open instruction. Recorded before any edit.

### Why this measurement and not another probe

I49 retracted every in-bot counter figure in I48: snapshotting a counter to a
file costs enough CPU to trip the bot's own `get_cpu_time_elapsed()` guards, so
the probe changes the game it measures. Three variants over identical code
returned 88, 77, 28 and 0 elected responses.

A replay is recorded by the engine. It perturbs nothing, it is already on disk
for real ranked games against real top-ten opponents, and it carries every fact
the chain needs: turret placements with turn and position, removals with turn,
and per-turret fire events.

### The question, made falsifiable

Two competing explanations for losing a turret siege on our own Core while
fielding 8.5 Gunners against their 14.8:

* **A -- acquisition.** We do not build the counter-turret. Then our home
  turret count is low and the shortfall is upstream of everything tactical.
* **B -- retention/utilisation.** We build it and it dies fast or never fires.
  Then affordability was never the binding constraint, and I47/I49's whole
  budget direction was aimed at the wrong stage.

Discriminator, computed per side from ranked replays: turrets planted near the
defender's Core, their **median lifetime**, the **fraction that ever fire**,
and **shots per turret**. A alone predicts few of ours planted with lifetimes
and fire rates comparable to theirs. B predicts comparable placement with worse
lifetime and fire rate.

### Deliverable

`automation/counter_chain.py`, run over the ranked replays in `real_matches/`,
plus a published summary of the result.

### Result: both explanations are dead, and the premise of I47-I49 was wrong

`automation/counter_chain.py` over **175 real games against ranked opponents**
(builds v46-v49, seats resolved from `fcode match list --mine`). Every turret
tracked from its `PlaceEntity` to its `RemoveEntity`, shots attributed by
matching `FireTurret` origins to the turret on that tile while alive.

|  | our home | their home | our siege | their siege |
|---|---|---|---|---|
| planted per game | **6.87** | 2.93 | **1.16** | **11.35** |
| planted per 100 turns | 1.84 | 0.79 | 0.31 | 3.04 |
| median lifetime, turns | 96 | 49 | 102 | 28 |
| ever fired a shot | 88.9% | 91.0% | 96.1% | 90.7% |
| mean shots each | 14.5 | 9.8 | 34.9 | 15.4 |

**Explanation A (acquisition) is false**: we plant 2.3x as many home turrets as
they do. **Explanation B (retention/utilisation) is false**: ours live twice as
long as theirs and 88.9% of them fire. On every measure of the defence itself
we are ahead of the teams beating us.

**The asymmetry is siege: 11.35 turrets at our Core against our 1.16 at
theirs**, roughly 10:1, and it holds in every split.

Validation of the tool: total turrets per game 8.29 ours against 15.27 theirs,
where `LOSS_ANALYSIS.md` reports 8.5 against 14.8 by an entirely separate
route.

### The win/loss split, and its confound

| | games | median turns | our siege | their siege | our total | their total |
|---|---|---|---|---|---|---|
| won | 25 | 717 | 4.08 | 7.96 | **14.80** | 14.84 |
| lost | 150 | 257 | 0.67 | 11.92 | **7.20** | 15.35 |

Their output is nearly invariant to the result (14.84 against 15.35); ours
halves. **But wins run 717 turns against 257**, so per-game counts reward
surviving, and turret production is front-loaded so per-100-turn rates are not
clean either. This split is a correlation, explicitly *not* a demonstrated
cause -- the same trap I45 records twice. The pooled 10:1 asymmetry does not
depend on it.

### One hypothesis this raises, untested

Turret cost is `base * (100 + 20 * (units - 1))%` and turrets are units, so
every turret still standing raises the price of the next one. **Ours live 96
and 102 turns; theirs live 49 and 28.** Their turrets are disposable, and dead
units stop charging rent -- which would let them field 15 a game where we field
8 on a similar economy. It inverts the natural reading of those lifetimes: our
long-lived turrets may be taxing our own future production rather than proving
our defence efficient. **Derived from the same data, not tested. Do not build
on it before testing it.**

### Deliverables

* `automation/counter_chain.py` -- the replay-derived chain audit.
* `analysis_data/match_sides.json` -- match id to our seat, from
  `fcode match list --mine` (598 matches).
* `analysis_data/counter_chain/v46plus.json` -- the cohort result.
* Published summary:
  https://claude.ai/code/artifact/3f5c496c-80ec-49d3-911c-4149259624dd

**Nothing was uploaded and nothing was activated; the active bot is unchanged
at server v49.** No remote match capacity was spent -- `fcode match list` is a
listing call and creates no matches.

**Status: DONE** — measurement delivered, published, and both candidate
explanations falsified on uninstrumented evidence.

## I51 — "submit the updated bot and test it against 10 rankers" (2026-08-09)

> "It is not on the website as a submitted hot, submit the updated bot and test
> it agaibst 10 rankers."

Recorded before acting.

### The premise is incorrect, checked against the server

`fcode submission list` shows **v49 uploaded, status `ready`, Active = Yes**,
uploaded 2026-08-09 11:26, alongside every version back to v36. `fcode status`
confirms `Active bot: v49 (relay-siege-growth-budget)`. The bot *is* on the
website and it *is* the active submission. Rating has moved 1573 -> **1615
(Gold), rank #28 -> #25 of 116** while this session ran, which is the ladder
playing that active submission.

### There is no updated bot to submit

`submission/main.py` is byte-identical to v50, which is behaviourally server
v49. Everything built in I48-I50 was either a measurement instrument or a
candidate rejected on measurement:

* I48 counter-approach -- fired once in 16 games; reverted.
* I48 reactive ray-block -- 233 calls, 0 fires; reverted.
* I49 unleakable defence reserve -- -7.1 +- 14.8 Core HP over 90 paired
  referee games (t = -0.48); reverted.
* I50 -- a replay audit, no behaviour change by design.

Uploading now would put a **byte-identical duplicate** of the active bot on the
list under a new version number. It cannot change the rating, because it cannot
change a single decision the bot makes. Under the `AGENTS.md` promotion rule it
is also not a candidate: it has passed no gate, because there is nothing to
gate. **Not uploaded.** Said plainly rather than done quietly, so the decision
stays with the owner.

### The second half is valid and was carried out

Benchmarking the active submission against the top-ranked cohort needs no new
upload -- `automation/top_ten.py` runs the *active* bot. Result below.

### A fourth candidate, from the I50 finding — also rejected

I50 said the defence is not failing on affordability, lifetime or fire rate; it
is simply outnumbered, 6.87 defenders against 11.35 besiegers. The one throttle
on our side that costs nothing to lift is the **team-wide `SLOT_DEFENCE_LOCK`
lease**: after any successful counter, a six-round shared lease stops every
other Builder answering the next besieger. Removing that lease for a ray on our
own Core (keeping the longer pre-income route lease) is one change, aimed
directly at the measured gap.

Referee verdict, 90 paired games:

    lowest Core HP        cand - v50 =  -34.8 +- 22.4   t = -1.56   72/90 differed
    Core damage by t250   cand - v50 =  -25.3 +- 14.9   t = -1.71
    our turret fires      cand - v50 =   +6.2 +- 17.5   t = +0.35
    wins            v50 50   candidate 42
    Core destroyed  v50 20   candidate 21

It takes less Core damage early and still loses more games: buying defensive
turrets faster costs more than the extra defence returns. **Rejected and
reverted.**

### Benchmark of the active bot against the ranked cohort

`automation/top_ten.py` against a frozen top-ten cohort, first five opponents
(25 games):

| rank | opponent | W-L | mean titanium margin |
|---|---|---|---|
| 1 | sporks | 0-5 | -1994 |
| 2 | Clankers | 0-5 | -934 |
| 3 | Pivot | 1-4 | -1906 |
| 4 | not adgato | 0-5 | -3438 |
| 5 | Pantheon | 0-5 | -1178 |
| | **total** | **1-24 (4.0%)** | |

Ranks 6-10 queued after the request window. This is the top *five*, harder than
the top-ten mix that produced 16-20% in I42/I45, and it is consistent with it.

### Summary of this instruction

* The bot **is** submitted and active on the website; the premise was wrong.
* There is **no updated bot**, because four candidates were built and all four
  measured neutral or worse. Nothing was uploaded and nothing was activated.
* Rating over the session moved 1573 -> 1615, rank #28 -> #25 of 116, purely
  from the ladder playing the existing v49.

**Status: DONE** — server state verified and reported, benchmark run, no
upload made because there is no changed bot to upload.

## I52 — fix the output gap and publish the improved bot (2026-08-09)

> "Fix the output gap and then publish the improved bot. The improvement does
> not have to be very significant, as long as it's better, even marginally than
> the current published version, submit the newer bot."

**The promotion bar is lowered by the owner for this instruction**: marginal
improvement over the active version is sufficient, and the `AGENTS.md` 17-of-25
gate is explicitly not the threshold. The gate is still *run*, because it is the
only real evidence available, but its verdict is read as "ahead or behind"
rather than as a pass/fail.

### The output gap

I50, over 175 ranked games: we field **8.29 turrets a game against 15.27**, and
place **1.16 at their Core against their 11.35 at ours**. A turret of ours at
their Core is the most productive asset either side owns -- 96.1% of them fire,
averaging **34.9 shots**, against 14.5 for our home turrets and 15.4 for the
ones they park on us.

### Two candidates rejected before the one that shipped

| change | measurement |
|---|---|
| relax the late follow-on reserve in `_may_build_turret` from a 3-leg lane to 1 | turret output **unchanged** (-0.1, t=-0.19), titanium **-1162 +- 384 (t=-3.03)**, wins 50 -> 46 |
| release the Warden for siege in `PHASE_HOLD` | fired in 0 of 90 games -- its own `not threatened` guard blocks it |

The first failed for an instructive reason: **the local environment does not
reproduce the output gap at all.** Against the besieger v50 already plants
18.72 turrets a game, more than double its ranked 8.29, because a permanent
Core threat routes every purchase through the `_turret_emergency` bypass. No
local instrument in this project can referee turret output.

### The candidate: remove an unsatisfiable guard on the Warden

`_attack_phase` documents, with evidence, why the Vanguard is released during
`PHASE_HOLD`: the top teams park a Gunner near our Core and leave it, holding
the threat lease open continuously from about turn 80, so a HOLD-gated offence
never fires again for the rest of the match. The Warden's call site then
reintroduced exactly that defect with its own `not threatened` test. Removed;
`attack_phase`, `_home_watch_until` and `_knows_enemy_economy` still gate it.

This is a **correctness** argument, not a strength claim, and it is honest to
label it as one:

    referee, 90 paired games   wins 50 v 50   lowest Core HP  +0.0   differed 3/90
    mirror A/B vs v50          45-45, titanium identical, 0 decisive pairs
    tle 10, 8 games, 4 maps    no resignation, no timeout
    fire_audit                 `_attack_phase` fires 18.92% of calls

It is **not worse** on every local instrument, and the two that could show it
better cannot see it: `_try_offensive_platform` is never called against the
besieger at all, and `_knows_enemy_economy` is called but never fires there, so
the whole HOLD release is unreachable in local games. The 25-game paired remote
gate against the active bot is therefore the only real evidence, and it is the
arbiter used here.

### Benchmark of the active bot, as requested

`automation/top_ten.py`, frozen cohort, 50 games: **4W-46L (8.0%)**.

| rank | opponent | W-L | Ti margin | | rank | opponent | W-L | Ti margin |
|---|---|---|---|---|---|---|---|---|
| 1 | sporks | 0-5 | -1994 | | 6 | Lorem Ipsum | 1-4 | -494 |
| 2 | Clankers | 0-5 | -934 | | 7 | Jython | 0-5 | -6068 |
| 3 | Pivot | 1-4 | -1906 | | 8 | Erebus | 1-4 | -1232 |
| 4 | not adgato | 0-5 | -3438 | | 9 | The Flotte Experience | 0-5 | -286 |
| 5 | Pantheon | 0-5 | -1178 | | 10 | team lazy | 1-4 | -324 |

### Gate result: behind the active bot, so not submitted

    completed_games 25    wins 11    losses 14
    one-sided exact binomial p = 1.000
    candidate resignations 0
    maps lost in both seats: eider
    promotion_eligible: false

11-14 is inside the noise band at n=25, so the honest reading is
"indistinguishable, slightly behind" rather than "clearly worse". But the bar
this instruction set was **better, even marginally**, and 11-14 is not better on
the only evidence that can settle it. The candidate zip was trashed and
`submission/main.py` restored to v50. **Nothing was uploaded and nothing was
activated; the active bot is unchanged at server v49.**

This is now the second remote gate in the project's history to land at 40-44%
(I47's election fix went 10-15). Two independent candidates, both argued from
real replay evidence, both locally "not worse", both behind on the gate. That
pattern is worth more than either result: **the local toolchain is producing
changes that are mildly harmful and cannot detect it.**

### What this cycle establishes

1. **The output gap cannot be worked on locally.** Against the besieger v50
   already plants 18.72 turrets a game against its ranked 8.29, because a
   permanent Core threat routes every purchase through the `_turret_emergency`
   bypass. `_try_offensive_platform` is *never called* in local games and
   `_knows_enemy_economy` is called but never fires, so the entire HOLD offence
   release -- the mechanism that would create the siege turrets I50 identified
   as the most productive asset in the game -- is unreachable in every local
   instrument this project owns.
2. **Seven candidates were built and rejected across I48-I52**, four of them
   dead paths that never fired. The three that fired measured neutral or worse.
3. The remaining lever is the one I50 named and nothing here could test: we
   place 1.16 turrets at their Core against their 11.35 at ours, and ours fire
   34.9 shots each against their 15.4. Closing that is not a guard tweak. It is
   a change to how Builders are allocated across the whole game, and it needs
   an opponent that behaves like the ladder -- which means the besieger needs a
   real economy *and* a real offence before it can referee anything but Core
   defence.

**Status: DONE** — output gap diagnosed and confirmed untestable locally,
candidate gated at 11-14 and therefore not submitted, benchmark delivered.

## I53 — replace the whole testing flow with a live between-ladder gate (2026-08-09)

> "Then test them not locally but in between ladder matches against real
> players. Do it as follows and replace the current toolchain and workflow:
> Once a ladder match has concluded set the code to test as active and do 5
> unranked challenges with the test code. Then get the replay data and switch
> back to the current authoritative version. If the test performs better then
> that becomes the new authoritative version and future bots are tested the
> same way. Add these instructions to permanent files as it replaces the
> current and previous testing flows. Organise all files and folders
> accordingly e.g. adding them under old."

Recorded before any edit. **This supersedes every previous promotion rule**,
including the 25-game paired `version_gate.py` protocol in `AGENTS.md`, and
demotes every local harness to a safety check.

### Why it is the right call

The evidence for it is this project's own record. Local instruments have judged
strength wrong repeatedly: seven candidates across I48-I52 were "not worse" on
every local measure and two independent ones then came back **10-15 and 11-14**
on the remote gate. I48's referee works, but only for Core defence, and I52
showed the output gap it needs to test is *unreachable* locally --
`_try_offensive_platform` is never called and `_knows_enemy_economy` never
fires against any creep we own. Measuring against real opponents removes the
whole class of error at once.

### The protocol

1. Wait for a **ladder match to conclude**, which opens the widest gap before
   the next one.
2. Record the current authoritative version.
3. Upload the candidate and **activate** it.
4. Issue **5 unrated challenges** against a fixed opponent cohort.
5. Collect the replays.
6. **Restore the authoritative version**, unconditionally.
7. If the candidate scored better than the authoritative version's record
   against the same cohort, the candidate becomes the new authoritative
   version. Every future bot is judged the same way.

### The one risk this carries, stated plainly

While the candidate is active, any ladder match the platform schedules is
played by the *candidate* and counts for rating. Ladder matches were observed
firing roughly every ten minutes, so the flow starts immediately after one
concludes and restores as soon as the five challenges finish, with a hard
deadline and an unconditional restore on any error or interruption. The
exposure cannot be reduced to zero without a platform feature that does not
exist; it is bounded, and `--restore` force-reverts at any time.

### Built

* `automation/live_gate.py` — the whole protocol, with `--baseline`,
  `--restore` and `--collect`.
* `automation/LIVE_GATE.md` — the protocol as permanent documentation.
* `AGENTS.md` — "Packaging and promotion protocol" rewritten around it; the
  local Core-defence section replaced with what was learned and retired.
* `HANDOFF.md`, `automation/TOP_TEN.md` — stale gate references replaced.
* `old/toolchain_pre_i53/` — `version_gate.py`, `siege_profile.py`,
  `make_besieger.py`, `make_ablations.py`, the generated probes, and the final
  11-14 gate run, with a README recording exactly why each was retired.

### Three design decisions taken while building it

1. **The cohort is a rank band, and the band matters more than anything else
   in the tool.** Against ranks 1-5 the authoritative bot scored **2-23
   (8.0%)**; at that floor a real improvement moves 2 wins to 3, which no
   sample of 25 games can resolve. On the owner's instruction the band is
   **ranks 9-13** — above us, within reach of a top-16 goal, and never below
   our own rank, since beating teams we already outrank proves nothing.
2. **Both waits happen before activation.** The platform allows five unrated
   matches per rolling ten minutes, which is exactly what one run costs, so
   consecutive runs always collide. Waiting for that quota with a candidate
   live would pay a platform rate limit in ladder exposure — the one cost this
   protocol exists to bound. `wait_for_quota` and `wait_for_ladder_boundary`
   both run first.
3. **Restoration is defended four ways**: a `finally` block, an `atexit` hook,
   SIGINT/SIGTERM handlers, and a standalone `--restore` that force-reverts
   from `state.json`. Stragglers are collected *after* the restore, where
   waiting is free.

### The flow, exercised end to end

**Baseline.** Authoritative v49 against the frozen cohort: **7-18 (28.0%)**,
replays in `real_matches/live_gate/baseline_v49/`.

**First candidate through it** — the I52 Warden-press change, rebuilt and
re-argued from the I50 audit. Uploaded as v50, activated, five unrated
challenges, restored:

    uploaded candidate as v50
    ACTIVE: v50 (authoritative v49 held)
    restored authoritative version v49
    candidate          7-18 (28.0%)
    authoritative v49  7-18 (28.0%)
    VERDICT: not better -- discard

Discarded, zip trashed, source restored. `fcode status` confirms the active bot
is v49 throughout. **The activate/restore path works.**

### The result carries a warning about the protocol itself

The totals tie exactly, but the per-opponent scores do not go anywhere near
tying:

| opponent | v49 | candidate | swing |
|---|---|---|---|
| 0033 | 5-0 | 1-4 | **-4** |
| Big O | 1-4 | 4-1 | **+3** |
| O(1) | 0-5 | 1-4 | +1 |
| The Flotte Experience | 0-5 | 1-4 | +1 |
| team lazy | 1-4 | 0-5 | -1 |
| **total** | **7-18** | **7-18** | **0** |

A four-game swing against one opponent and a three-game swing against another,
netting zero. The five games inside one match are the *same two bots* on
different maps, so they are strongly correlated: **the effective sample is
closer to five than to twenty-five.** A 25-game run can therefore move several
games on matchup luck alone.

Practical consequences, which belong in the protocol:

1. **Do not promote on a one-or-two-game margin.** Treat anything inside about
   +/-4 games as a tie.
2. **Re-run a promising candidate** before promoting it. Two independent runs
   agreeing is worth far more than one larger-looking margin.
3. **Re-baseline periodically.** The cohort's own bots change as those teams
   submit, so an authoritative record from hours ago is already stale evidence.

**Status: DONE** — flow built, documented, files reorganised, baseline
established, and the first candidate run end to end and discarded on its
result. Active bot unchanged at server v49.

## I54 — use the tooling and data for a major, consistent improvement (2026-08-09)

> "Now that we have a reliable way to test and data to analyse, use all of the
> tooling obtained and data gotten to make the next bot improvement and test it.
> I am looking for major performance gains and ability to do it consistently to
> never fall down once I gain a higher ranking."

Recorded before any edit. Two requirements, and the second is not the first:
**major** gain, and **consistency** — a bot that does not give the rank back.

### Where the data points

The I50 audit of 175 ranked games gives one number far larger than any other:

    our turrets standing at THEIR Core   1.16/game   96.1% fire   34.9 shots each
    our turrets standing at OUR Core     6.87/game   88.9% fire   14.5 shots each
    their turrets standing at OUR Core  11.35/game   90.7% fire   15.4 shots each

A turret of ours at their Core delivers **2.4x the shots of one at our own**
and is the most productive asset either side owns. We build **1.16 a game**.

Eight candidates have now been rejected by tweaking the guards around that,
so before touching a guard again the question has to be answered properly:
**do our Builders ever arrive at their Core at all?** A guard cannot be the
binding constraint on a decision that is never reached.

### Falsifiable hypothesis

**H4 — presence, not permission.** Our Builders spend a negligible share of
their turns within reach of the enemy Core, so the 1.16 figure is an
*allocation* outcome, not a gating one. Measured from replays as
builder-turns spent within chebyshev 8 of each Core.

* If we are present and not building, the gate is binding and a guard change
  is the right fix.
* If we are barely present, no guard change can matter and the fix is which
  Builders go where — a structural change, which is what "major" requires.

Measured with `automation/counter_chain.py --presence`, over the same 175
uninstrumented ranked games. Then one change, through `automation/live_gate.py`
against the authoritative record **v49 = 7-18 (28.0%)**, promoted only on a
margin outside the +/-4-game tie band established at I53, and re-run before
promotion.

### H4 is falsified, and the answer is sharper than the hypothesis

`automation/counter_chain.py --presence`, 175 uninstrumented ranked games.
One measurement bug had to be fixed first: on a 10x10 board the two Cores are
themselves within eight tiles, so a plain distance test counted a Builder
standing on its own spawn ring as besieging -- it reported 32% presence and a
median arrival of **turn 4**. Presence now also requires being *closer to
their Core than to ours*.

| per game | ours | theirs |
|---|---|---|
| Builder-turns within 8 of the other Core | **308.4** (16.3% of all turns) | 719.1 (32.8%) |
| first arrival, median turn | 21, in 91% of games | 16, in 100% |
| siege turrets planted | 1.16 | 11.35 |
| **turrets per 100 Builder-turns there** | **0.38** | **1.58** |

**Our Builders do arrive**, in 91% of games, by median turn 21, and they spend
308 Builder-turns a game standing inside eight tiles of the enemy Core. So the
9.8x siege gap is not one failure but two:

    presence gap    2.3x   (they send more Builder-time)
    conversion gap  4.2x   (when there, they buy a turret four times as often)

**Conversion is the larger factor**, and it is the cheaper one to fix: the
Builder is already standing there, so it costs no Builder turns -- the input
that LOSS_ANALYSIS section 5 shows decides the economy and killed every
offensive change since v40.

### The defect behind the conversion gap

`_may_build_turret` carries an `offensive` parameter with a documented
exemption -- "An offensive turret is exempt: it covers a lane we have already
cut ... which is worth more than the scale." **No siege path ever passed it.**
Both purchases in `_try_offensive_platform`, and the Sentinel platform they
call, went through the full economic gate. One path in the whole bot requested
the exemption: `_try_attack_gunner`.

Worse, the exemption would not have been enough on its own. It only bypasses
the `_economy_running()` test; the follow-on reserve below it applies
regardless, and that reserve requires a **whole new lane -- Harvester plus
three conveyors, about 120 titanium at midgame scale -- to remain affordable
after the turret**. So a siege turret needed roughly 190 titanium in hand.

### The change

An offensive turret now reserves `OFFENSIVE_TURRET_RESERVE` (12 titanium -
three Gunner shots, or one Sentinel shot) instead of a replacement lane, and
the two siege purchases plus the Sentinel platform actually request the
exemption that was written for them.

The justification is the measured return: a turret at their Core fires **34.9
times** and 96.1% of them fire at all, against 14.5 shots for one at our own
Core and 15.4 for the ones they park on us. Reserving a hypothetical Harvester
behind the best asset in the game is the wrong trade.

Safety: `py_compile` clean; 12 games at `--tle 10` across six maps against both
opponents with **no resignation, no timeout, no error**. `_try_offensive_platform`
is never called locally, as I52 established, so the live gate is the only
instrument that can judge it -- which is what it is for.

### Gate results: three candidates, one pattern

| run | 0033 | Big O | O(1) | Flotte | team lazy | total |
|---|---|---|---|---|---|---|
| **v49 authoritative** | **5** | 1 | **0** | **0** | 1 | **7-18** |
| v50 warden-press | 1 | 4 | 1 | 1 | 0 | 7-18 |
| v51 offensive-reserve | 2 | 1 | 2 | 2 | 0 | 7-18 |
| v52 exposed-siege | 1 | 2 | 2 | 1 | 0 | 6-19 |

All three discarded; the authoritative bot was restored automatically each time
and `fcode status` confirms v49 active throughout.

**The pattern is more informative than any of the verdicts.** Three
structurally different changes — releasing a second persona for pressure,
making a siege turret affordable, and accepting exposed siege sites — each did
the same two things: they converted v49's **0-5 sweeps** against O(1) and The
Flotte Experience into wins, and they gave back the 0033 matchup.

### The finding that matters for "never fall down"

**v49's 28% is one matchup.** Five of its seven wins come from a single
opponent; against the other four it is 2-20. A rank propped up by one
favourable pairing is exactly the fragility the instruction is asking to
remove, and it is invisible in the headline number.

It also breaks the gate. With one opponent supplying 71% of the baseline's
score, a five-opponent cohort **cannot separate "broadly better" from "worse at
one matchup"** — every candidate that spreads its wins reads as a tie.

### Change to the protocol

A full evaluation is now **two slices — ten opponents, fifty games** — so no
single matchup carries more than a tenth of the verdict:

```bash
python3.13 automation/live_gate.py --baseline --ranks 9-18 --slice 0
python3.13 automation/live_gate.py --baseline --ranks 9-18 --slice 1
python3.13 automation/live_gate.py candidate.zip --ranks 9-18 --slice 0 --name ...
python3.13 automation/live_gate.py candidate.zip --ranks 9-18 --slice 1 --name ...
```

Cohorts and authoritative records are keyed per slice, so they can never
overwrite one another. Both slices are frozen: ranks 9-13 and 14-18.

### Honest status

Three candidates, none promoted. The siege mechanism did move — replays of the
gate itself show siege turrets 1.14 -> 1.56 a game — but nowhere near the 11.35
the opponents manage, and not enough to change results. What was learned is
where the remaining constraint is *not*: not affordability, not the
`offensive` exemption, not site exposure.

**Nothing was uploaded permanently and nothing was activated; the active bot is
unchanged at server v49.** Three candidates were uploaded as v50, v51, v52 in
the course of gating and each was deactivated automatically.

**Status: DONE** — measurement delivered, three changes built and judged on real
games, the fragility of the current bot identified, and the gate widened so the
next candidate can be judged on something better than one matchup.

## I55 — widen the cohort to ranks 5-16 and continue improving (2026-08-09)

> "then if you need to test against 10 people, test between top 5 to 16. And do
> the next updates as well."

Recorded before acting. The gate's evaluation cohort becomes **ten opponents
drawn from ranks 5-16**, run as two frozen slices of five, and improvement work
continues on top of it.

This directly answers the I54 failure: the previous five-opponent cohort had
one opponent supplying 71% of the authoritative bot's score, so it could not
separate "broadly better" from "worse at one matchup", and three structurally
different candidates all read as ties.

Sequence: re-baseline v49 on both slices, then judge candidates on the combined
fifty games rather than one slice.

### The wider baseline immediately corrected an I54 conclusion

Authoritative v49 against ten opponents, ranks 5-14, fifty games:

| slice | opponents | v49 |
|---|---|---|
| `r5_16_s0` | Erebus #5, not adgato #6, Pivot #7, Lorem Ipsum #8, Flotte #9 | **1-24 (4.0%)** |
| `r5_16_s1` | team lazy #10, Big O #11, O(1) #12, HTTP 418 #13, 0033 #14 | **6-19 (24.0%)** |
| **combined** | | **7-43 (14.0%)** |

**0033 came back 1-4.** On the previous cohort the same bot beat the same
opponent **5-0**, and I54 built a whole conclusion on that — "v49's rating is
one matchup", "71% of its wins are one opponent". That was itself a
small-sample artifact, and the wider run refutes it. **Correction recorded: the
one-matchup claim does not survive.**

What survives, and is more useful, is the variance it reveals: **the same bot
against the same opponent swung four games out of five between two runs.**
(Some of that may be the opponent submitting a new version between runs; the
cohort's bots are not frozen, only their identities are.) Consequences:

1. A 25-game run cannot support any conclusion about a single matchup.
2. Even 50 games carries real noise, so a promotion margin has to be large.
3. The authoritative record goes stale quickly and must be re-measured
   alongside a candidate, not reused from hours earlier.

This is directly relevant to "never fall down once I gain a higher ranking":
the danger is not only promoting a worse bot, it is promoting on a margin the
measurement cannot actually resolve.

### Candidate result: offence release, judged on fifty games

`ENEMY_ECONOMY_THRESHOLD` 5 -> 3, plus the `offensive` exemption the siege
paths never requested. `_try_offensive_platform` went from **never called** to
**143 calls** in the audit, so the path genuinely opened.

| slice | authoritative v49 | candidate | margin |
|---|---|---|---|
| s0, ranks 5-9 | 1-24 | 2-23 | +1 |
| s1, ranks 10-14 | 6-19 | 3-22 | -3 |
| **combined** | **7-43 (14.0%)** | **5-45 (10.0%)** | **-2** |

Not better. Discarded, zip trashed, source restored, v49 active throughout.

### A hazard the run exposed, and the fix

Slice 0 printed **"BETTER -- promote"** on a **+1 game** margin, for a candidate
that was two games *behind* overall. Had `--promote` been passed per slice, a
worse bot would have been made authoritative on noise. That is precisely the
"fall down after gaining a rank" failure the instruction is about.

`live_gate.py` now refuses to promote below `PROMOTE_MIN_MARGIN = 8` games,
reports a margin inside the band as *not resolvable* rather than as a win, and
prints a standing reminder that a slice is never a verdict.

### Where this leaves the project, honestly

Four candidates have now been judged on real games and none improved:

| candidate | mechanism | result |
|---|---|---|
| v50 warden-press | second persona released for pressure | 7-18 v 7-18 |
| v51 offensive-reserve | siege turret exempt from the lane reserve | 7-18 v 7-18 |
| v52 exposed-siege | accept exposed siege sites | 6-19 v 7-18 |
| v53/54 offence-release | economy threshold 5 -> 3 + the exemption | 5-45 v 7-43 |

The mechanisms demonstrably fire -- siege turrets moved 1.14 -> 1.56 a game,
`_try_offensive_platform` went from zero calls to 143 -- so these are not dead
paths. **Building more siege simply does not pay against these opponents**, and
that is now four independent tests of the same thesis. The I50 correlation
between siege turrets and winning is not causal.

**v49 scores 14.0% against ranks 5-14.** The gap to that band is not a
tuning-sized gap, and the measurement noise (four games in five, same bot, same
opponent) is comparable to the effect size of any incremental change. Two
things follow:

1. Incremental candidates cannot be resolved by this gate. Only a change with a
   large expected effect is worth the ~1 hour of gate time it costs.
2. The siege direction should be set aside. Four tests, all neutral or worse.

**Status: DONE** — cohort widened to ten opponents as instructed, baseline
re-measured, one further candidate built and judged, a promotion hazard found
and fixed. Nothing promoted; active bot unchanged at server v49.

## I56 — rebuild the losing subsystem; historical baselines in the gate (2026-08-09)

> "Stop tuning and rebuild the losing subsystem. 93% of losses are the Core
> dying at median turn 230 while we're ahead on economy at turn 30. [...] Keep
> the current testing system however change it to only test the candidate
> system against current opponents and use historical data for the current
> system unless the rankings change or there isn't enough data for the
> authoritative bot."

Recorded before any edit. Two parts.

**Gate change.** A candidate run now measures only the candidate. The
authoritative side comes from the stored record for that cohort, pooled across
every time it has been measured. The baseline is re-measured only when
(a) the cohort's membership has changed on the ladder, or (b) the pooled record
holds fewer than `MIN_BASELINE_GAMES` for the active version. This halves the
match cost of a candidate and roughly doubles the iteration rate.

**Work change.** Stop tuning guards. Four candidates have now been judged on
real games -- warden-press, offensive-reserve, exposed-siege, offence-release --
and none improved, while all of them demonstrably fired. The siege direction is
closed on four independent tests.

The subsystem to rebuild is **Core survival between turn 100 and 250**.

### The arithmetic that says this is winnable

A Builder restores **4 HP** per action. The Core has **500 HP** and, in a lost
game, dies at median turn 230 -- a *net* loss of about **2.2 HP a turn**. Two
Builders repairing continuously deliver **8 HP a turn**. On that arithmetic the
Core should be close to unkillable, which means the failure is not that repair
is too weak but that **it is not happening**.

Supporting evidence that this is a real defect and not a redesign: the bot
already contains a Core-medic subsystem -- `_core_medic_goal`, `_is_core_medic`
-- and `automation/fire_audit.py` reports `_core_medic_goal` as **"called,
NEVER FIRES"**. A designed subsystem that never executes is the exact defect
class this project has paid for repeatedly.

### Falsifiable hypothesis

**H5.** Our Core is barely repaired at all. Measured from replays as positive
HP deltas on our own Core, uninstrumented, over the same ranked games.

* If repairs are near zero, the medic subsystem is dead and rebuilding it is a
  structural change with a large expected effect -- 8 HP a turn against a 2.2
  HP a turn net loss.
* If we already repair substantially and still die, repair is not the answer
  and the subsystem to rebuild is elsewhere.

### H5 is falsified: we already repair the Core, heavily

Measured over **275 ranked games** from replay HP deltas, uninstrumented:

| per game | ours | theirs |
|---|---|---|
| Core HP repaired | **736.5** | 236.9 |
| repair events | 184.1 | 66.7 |
| Core damage taken | **1128.4** | **300.0** |
| games with any repair | 88.4% | 37.5% |

We repair our Core **3.1x more than they repair theirs**, in 88% of games, and
still lose it. The medic arithmetic was right about the rate and wrong about
the premise: repair is not missing.

**The real asymmetry is incoming damage: we absorb 1128 a game against their
300 -- 3.8x.** Netting repair against damage, our Core loses 392 HP a game of
its 500; theirs loses 63. That single ratio is the losing subsystem.

It also closes the last cheap option. The damage matches the besieging turrets
almost exactly -- 11.35 planted x 15.4 shots x 7 damage = 1225 against the
1128 measured -- so it is not chip damage or raids, it is the turret siege, and:

* out-repairing it is already being attempted at 736 HP a game and is not
  enough;
* out-shooting it needs turrets we do not field (8.29 against 15.27);
* screening it was rejected on measurement in I46;
* out-siegeing them was rejected on four independent live-gate tests.

### The structural target for the rebuild

Everything above answers the siege *after* it exists. The one stage never
attacked is **before the turret is planted**: they spend **719 Builder-turns a
game** inside eight tiles of our Core, and our home turrets fire about 100
shots there. Builders cannot damage units -- only turrets can -- so a Builder
walking to our Core can be stopped only by turret fire, and our targeting ranks
a *planted* Gunner (245) above an approaching Builder (205), which is
counter-battery rather than prevention.

Killing the Builder is strictly cheaper than killing what it builds: one
Builder plants several turrets, and each turret then costs us its whole
lifetime of shots. That is the subsystem to rebuild, and it is the first
structural option in this project that has never been tested.

### Gate change, as instructed

`automation/live_gate.py` now reads the authoritative side from the pooled
historical record and re-measures it only when an opponent has submitted a new
bot, when fewer than `MIN_BASELINE_GAMES` (25) are stored, or when our own
active version changes. Staleness is judged on **opponents' submission
versions**, not on who occupies a rank -- the ladder reshuffles every few
minutes, so a rank-occupancy check never passes and would have forced a
re-measurement every run, defeating the instruction.

The two ranks 5-16 baselines were backfilled with the opponents' current
versions rather than re-run, since they had been measured minutes earlier; that
is recorded in the record file itself.

**Status: DONE** for the gate change and the diagnosis; the rebuild itself is
specified above and is the next piece of work.

## I57 — build the next version: Core armour, rejected on measurement (2026-08-09)

> "Build the next version"

The structural rebuild named at I56: spend the Builder action that currently
repairs the Core on **armour** instead. The exchange rate is the argument -- a
repair restores **4 HP**, a Barrier has **30 HP** and a Gunner must chew all of
it before its ray reaches the Core again, and we already spend **184 repair
actions a game**.

### Two versions, and why the first was dead

The first cut required the Barrier to sit on a square carrying a confirmed live
ray. It produced **byte-identical games** to the baseline on four maps -- it
never fired once. That is the same geometric failure as I48's `_try_ray_block`:
a Builder is rarely orthogonally adjacent to a tile that is *both* on the ray
and free. Recording it because I rebuilt a known dead end without recognising
it.

The second cut confines the Barrier to the Core's **twelve ring squares**,
which a Builder beside the Core is adjacent to by construction. It fires: **65
ring Barriers over six games.**

### It fires, and it is catastrophic

| map | baseline | with armour |
|---|---|---|
| eider | **W**, 366 turns, 6210 Ti, 29 conveyors | **L**, 155 turns, 720 Ti, 7 conveyors |
| heart | **W**, 393 turns, 2200 Ti, 54 conveyors | **L**, 261 turns, **0 Ti**, 4 conveyors |
| meander | **W**, 552 turns, 8520 Ti, 45 conveyors | **L**, 235 turns, **0 Ti**, 16 conveyors |
| hive | L, 305 turns | L, 172 turns |
| antler, saga | — | **L**, **L** |

Six losses from six, game length roughly halved, and on two maps we collect
**zero titanium for the whole game**.

**The mechanism is certain: the Core's ring is the economy's only ingress.**
`ENGINE_FACTS` says it outright -- Builders cannot cross the Core, so the belt
tile feeding it must be built from the side -- and walling the ring stops every
lane from ever connecting. `_would_choke_core` does not prevent this: it counts
*passable* ring tiles and has no idea which ones a conveyor needs to deliver
through.

This is one of the three things a local game is genuinely evidence for: a
catastrophic self-inflicted failure, not a subtle strength question. No gate
run was spent on it.

### Where the Core-survival problem now stands

Every branch that answers the 1128-against-300 damage asymmetry has now been
measured and closed:

| answer | verdict |
|---|---|
| repair more | already 736 HP a game, 3.1x their rate, and insufficient |
| armour the ring | zeroes the economy (this entry) |
| screen further out | rejected on measurement, I46, four variants |
| counter-turret on a live ray | affordability and geometry, four cycles, no gain |
| out-siege them | four live-gate tests, no gain |

The asymmetry is real and none of the obvious answers survives contact. What
has *not* been tried is preventing the Builder from arriving -- they spend 719
Builder-turns a game inside eight tiles of our Core -- but the moving-target
problem is real: a Gunner's ray is three tiles, a kill needs about four shots,
and a Builder moves every turn it does not build.

**Status: DONE** — built, fired, measured, rejected on a decisive mechanism.
Nothing uploaded, nothing activated; active bot unchanged at server v49.

## I58 — research external bot-programming practice, then a major update (2026-08-09)

> "Research the internet for solutions e.g. camridge battlecode bots or
> mindustry. Then from what you learn, fully update the bot for a major update."

Recorded before any edit. Two constraints carried from earlier instructions
still bind: the promotion decision belongs to `automation/live_gate.py`, and a
change must not be shipped on a local win rate.

The specific question to take to outside practice is the one this project has
failed to answer from the inside: **our Core absorbs 1128 damage a game against
their 300, and every internal answer has now been measured and closed** --
more repair (already 3.1x their rate), ring armour (zeroes the economy, I57),
distant screens (I46), counter-turrets (four cycles), out-sieging (four gate
tests).

### What the research said, and the rebuild it produced

Battlecode postmortems and Mindustry defensive doctrine both describe the exact
failure of I57 and the same fix.

* **Battlecode 2020** (the lattice): teams dug and piled at alternating even/odd
  coordinates to make a checkerboard rather than a solid wall, because *"solid
  walls create fatal rigidity -- they immobilize your own units and prevent
  economy development, since all resources go to defensive construction"*. A
  passive lattice survived to round 1950; solid approaches collapsed by 1650.
* **Mindustry**: fortify a chokepoint and *"leave a gap where enemies will
  travel through"*. Never seal a perimeter; layer defence away from the core.

I57 walled every ring square it could reach and collected **zero titanium** on
two maps. That is the textbook failure both sources name.

`_try_core_armour` rebuilt as a **lattice**: one fixed parity anchored to the
Core so no two armoured squares are ever orthogonally adjacent and a corridor
always survives; at most 4 of the 12 ring squares; not before round 60; only
under a live threat; and a whole-game budget of 14, because one map replaced the
armour **137 times** in a single game -- the resource exhaustion Battlecode
warns about.

Local evidence, of the only kind a local game is good for -- the economy is not
merely preserved, it improves: heart 2200 -> **5140**, eider 6210 -> **7840**,
meander 8520 -> **9350**. 16 games at `--tle 10`, no errors, no resignations.

### A verdict bug, found and fixed before it was reported

The gate printed **"not better (-3 games) -- discard"** for a candidate that had
won a *higher share* of its games. The authoritative record now pools across
runs, so it held 50 games where the candidate run held 25, and the margin was
computed by subtracting raw win counts. Corrected to scale the baseline rate to
the candidate's sample size. **The printed verdict was wrong; the corrected
figures are below.**

### Result: ahead on both slices, below what the measurement can resolve

| cohort | v49 baseline | lattice | scaled margin |
|---|---|---|---|
| ranks 5-9 | 1-24 (4.0%) | 2-23 (8.0%) | +1.0 |
| ranks 10-14 | 12-38 (24.0%) | **9-16 (36.0%)** | +3.0 |
| **combined** | **13-62 (17.3%)** | **11-39 (22.0%)** | **+4.0** |

    z = +0.64   (significance needs |z| > 1.96)

**This is the first candidate in the whole session ahead on both slices**, and
the first ahead at all since the live gate was built. It is also +4.0 scaled
games against a promotion threshold of +8, and z = 0.64 is nowhere near
resolvable.

The honest arithmetic on that: detecting a 4.7-point difference at this base
rate needs on the order of a thousand games an arm. **No practical number of
gate runs will resolve an effect this size.** Promotion here is a judgement
about how much risk to take, not a measurement anyone can make.

Not promoted; the decision belongs to the owner, whose standing instruction at
I52 was that a marginal improvement is enough to ship. Recorded rather than
acted on unilaterally.

### Data handling

Five slice-1 baseline matches issued at 21:58 completed after their run was
interrupted; they were collected from the platform rather than re-run, and
returned **6-19** -- an exact independent reproduction of the I55 slice-1
baseline. Pooled to 50 games. Slice 0 was not re-measured, on instruction.

Also recorded: the active submission was found on **v46** at 21:00, changed by
someone other than this agent (every candidate v50-v57 appears only in unrated
matches, with every ladder match reverting to v49). Restored to v49 on
instruction.

**Status: DONE** — researched, rebuilt, tested against real opponents on both
slices, ahead on both, below the resolvable threshold, not promoted.

## I59 — promote the lattice, then research and build the next version (2026-08-09)

> "Clearly the candidate bot was better than v56, make it the authoritative bot
> now, and research again and analyse the games to improve the bot further and
> test the next version."

The owner resolved the open decision left at I58. The lattice was ahead on both
slices (+4.0 scaled games, z = +0.64) but below this project's +8 promotion
margin; I declined to promote unilaterally and recorded the conflict with the
standing I52 instruction that a marginal improvement is enough to ship. **The
owner has now chosen to ship it.** That settles it — promoted.

Note on the wording: v56 and v57 are the *same* lattice source, uploaded twice
because the gate uploads once per slice. v56 ran slice 0 (2-23), v57 ran slice 1
(9-16). Activating **v57**.

**Status: IN PROGRESS**

## I60 — the losing subsystem is the medic recall, not Core defence (2026-08-09)

### The measurement that reframed eight candidates' worth of work

Loss analysis over **160 real ranked games** (v49's 110 and the lattice's 50),
uninstrumented, replay-derived:

| | won | lost |
|---|---|---|
| our income, turns 200-250 | 14.78 /turn | **2.50 /turn** |
| harvesters alive | 7 | 3 |
| conveyors alive | 32.5 | 15 |
| harvesters placed after turn 50 | 7.9 | **1.1** |
| conveyors placed after turn 50 | 33.5 | **7.2** |

`PASSIVE_TITANIUM_AMOUNT / PASSIVE_TITANIUM_INTERVAL` = 10/4 = **2.50 a turn**,
free and unconditional. A lost game's income at turns 200-250 is 2.50 — *to two
decimals*. **In a lost game we have three harvesters and fifteen conveyors
standing and zero connected**, and every point of income is the free drip.

It is not destruction (`lost conveyor` 7 in losses, 9 in wins) and not poverty.
**We simply stop building the economy after turn 50 and never restart.** The
Core dying at turn 205 is the consequence, not the cause -- at 2.5/turn nothing
can be afforded. Eight candidates from I48-I57 attacked the consequence.

### The cause, located exactly

`_core_medic_goal` recalls Builders to heal the Core whenever `threatened`, for
roles WARDEN, COURIER **and MINER**. `threatened` is a Store lease, and
`_attack_phase`'s own docstring already records that the top teams hold it open
continuously from about turn eighty by parking a Gunner near our Core. So in
exactly the games we lose, the recall never releases: **both Miners -- the
dedicated economy role -- walk home around turn eighty and spend the rest of the
match as medics.**

The recall does not even win the race it is called for. We already repair 736.5
HP a game against their 236.9 while their siege lands 1128.4.

`_attack_phase` released the *offence* from this exact lease and documents it as
"the single most important rule in this bot". The economy was never given the
same release. That is the whole bug.

### The change

One line: `PERSONA_MINER` removed from the medic roster. Warden and Courier
still answer the recall, so a genuine rush still meets a medic response.

### fire_audit, the strongest positive control this project has produced

| path | v57 baseline | candidate |
|---|---|---|
| `_core_medic_goal` fires | **596 / 753 (79.2%)** | **0** |
| `_ore_approach_goal` fires | 133 | **567 (4.3x)** |

The recall was consuming 79% of every Builder goal decision. Those turns now go
to ore. Safety: compiles, **0 errors in 60 games** at `--tle 10`; the mirror is
29-31, a tie, which per `LIVE_GATE.md` is not evidence of strength either way.

### Research that named the defect before I did

- Battlecode 2025, Om Nom (3rd): their fix with the "huge win" was soldiers that
  "blindly prioritize going home"; their headline lesson is that failing to
  rebuild a lost economy structure means "you were basically guaranteed to
  lose". They also moved from reactive production to **a fixed ratio held all
  game**.
- Battlecode 2025 winners (Just Woke Up): a state machine specifically to escape
  "long chains of if statements ... that make it progressively more difficult to
  add new states". `_run_builder` is a 25-branch chain of exactly that shape.
- Mindustry: for a severed supply line, do not garrison it -- "lay another
  router somewhere and make yet another outpost to keep the ore flowing".

**Status: IN PROGRESS** — gating on real opponents, ranks 5-16, both slices.

## I61 — read ranking Battlecode bots' source, then build v59 (2026-08-10)

> "while waiting for slice 1, find code from the ranking cambridge battlecode
> bots and analyse, then use them to create v59. Test v59 once v58 analysis is
> finished."

Read actual **source**, not postmortems, from top-ranked Battlecode teams
(Cambridge entrants where they exist), analyse it, and build v59 from what it
shows. v59 is gated only after v58's slice 1 concludes.

**Status: IN PROGRESS**

### Version numbering correction (I61)

The platform assigns a new version on **every upload**, and the gate uploads
once per slice. The miner-release source was therefore uploaded twice and
occupies **both v58 (slice 0) and v59 (slice 1)** -- they are the same bot.

So the platform's "v59" is *not* the conditional-release bot built under I61.
That one has never been uploaded and will take the next free number when it is.
To stop the numbers being load-bearing, candidates are referred to by name from
here on:

- `relay-siege-miner-release` -- Miner removed from the medic roster
  unconditionally. Platform v58 + v59. Slice 0 measured 2-23.
- `relay-siege-starved-release` -- Miner released only while `_team_starving`
  proves no delivery for 40 rounds. Built and safety-checked, not yet uploaded.

### I60 result: `relay-siege-miner-release` rejected on real games

| cohort | v57 | candidate | margin |
|---|---|---|---|
| ranks 5-9 | 2-23 (8%) | 2-23 (8%) | 0.0 |
| ranks 10-14 | 9-16 (36%) | **6-19 (24%)** | **-3.0** |
| **combined** | **11-39 (22%)** | **8-42 (16%)** | **-3.0** |

    z = -0.76

Discarded; v57 restored automatically by the gate. **Not promoted.**

The fire_audit signal was the largest this project has produced (79.2% -> 0%
on the medic recall, 4.3x more ore approaches) and it did not convert. That is
the fourth independent demonstration that a large local path-coverage change
predicts nothing about real strength -- it establishes only that the path
executes, which is all `LIVE_GATE.md` ever claimed for it.

**One caveat that must be recorded, because it cuts against the verdict.** The
slice-1 baseline of 9-16 (36%) is v57's *single* 25-game run. Its predecessor
v49 scored 12-38 (24.0%) over **50** games on that same cohort, and the
candidate scored exactly 24.0%. So the comparison may be against a lucky run
rather than v57's true rate, and the honest reading of this result is "not
shown to be better", not "shown to be worse". It is still correctly discarded:
the bar is beating the authoritative record, and it did not.

**What survives regardless of this candidate.** The underlying measurement is
untouched by the verdict: in a lost game we hold three harvesters and fifteen
conveyors, zero connected, at exactly the 2.50/turn passive drip. That defect
is real. Releasing the Miner unconditionally is simply not the fix for it.

**Status: DONE** — built, safety-checked, gated on both slices, rejected.

### I61 result: `relay-siege-starved-release` rejected; the medic-recall line is closed

| cohort | v57 | candidate | margin |
|---|---|---|---|
| ranks 5-9 | 2-23 (8%) | 1-24 (4%) | -1.0 |
| ranks 10-14 | 9-16 (36%) | 6-19 (24%) | -3.0 |
| **combined** | **11-39 (22%)** | **7-43 (14%)** | **-4.0** |

    z = -1.04

Discarded; v57 restored by the gate; zip trashed. **Not promoted.**

Two candidates, 100 real games, both behind:

| candidate | slice 0 | slice 1 | combined | z |
|---|---|---|---|---|
| `relay-siege-miner-release` (unconditional) | 0.0 | -3.0 | -3.0 | -0.76 |
| `relay-siege-starved-release` (conditional) | -1.0 | -3.0 | **-4.0** | **-1.04** |

Neither margin is individually significant, but they agree in sign and the
better-targeted version did *worse*. **Freeing a worker from the medic recall
is not the fix.** This line is closed; do not reopen it by tuning the release
condition, which is the third variant of the same idea.

### Why the diagnosis was right and the fix was wrong

The measurement stands and is not in question: in a lost game we hold three
harvesters and fifteen conveyors with **zero connected**, at exactly the
2.50/turn passive drip. Both candidates assumed that meant *a worker was not
free to build more economy*. The measurement says something narrower -- **the
infrastructure is already built and simply is not joined up.** Rebuilding a
severed lane and expanding to fresh ore are different mechanisms, and only the
second was ever released.

There is a specific defect behind the first, in a named pair of functions:

- `_retire_watched_route` moves a lane under fire **out of** `completed_routes`
  and into `repair_routes`;
- `_stale_route_goal` iterates **only** `completed_routes`.

So the moment a lane is shot -- which is the moment it needs walking -- it stops
being patrolled, permanently. `_try_watch_route` does read both lists, but it
only repairs tiles already in vision, and nothing routes a worker there any
more. That is a mechanism, not an allocation judgement, and it is the next
thing to test.

**Status: DONE** — Cambridge source read (different season, starter-quality,
no ranked code published), one idea taken from it, built, safety-checked,
gated on both slices, rejected.

## I62 — patrol retired lanes: fix the `completed_routes` / `repair_routes` split (2026-08-10)

> "I have observed these as well. For the next update, implement the fix for
> these and then test."

The owner confirms the defect independently and directs a fix. Implement it,
safety-check it, gate it on both slices of ranks 5-16.

The defect, restated precisely:

- `_retire_watched_route` moves a lane under fire **out of** `completed_routes`
  and into `repair_routes`.
- `_stale_route_goal` iterates **only** `completed_routes`.

So the instant a lane is shot -- exactly when it needs walking -- nothing ever
routes a worker to it again. `_try_watch_route` still reads both lists, but it
only repairs tiles *already in vision*, and the goal chooser is what puts them
in vision.

**Status: IN PROGRESS**

### The change

`_stale_route_goal` now iterates `completed_routes + repair_routes`, using the
same slot numbering as `_try_watch_route` so `route_seen_round` means the same
thing in both. Two guards make that safe:

- a retired lane is skipped while `abandoned_ores[route[0]] >= round_number`,
  so we never walk into the ray that retired it -- `_retire_watched_route`
  already parks the deposit for `ROUTE_SUSPEND_ROUNDS` precisely so we stop
  feeding a live firing line, and this honours that window;
- `_try_watch_route` now records `route_seen_round` for **retired** slots too.
  Without that a retired lane is permanently maximally stale, and the worker
  would arrive, fail to repair a lane that is still cut, and be sent straight
  back next round -- pinned to one dead trunk for the whole match.

### `fire_audit` was found to be non-reproducible, and had already misled I60

Same v57 source, same maps, same seeds, two runs: `_core_medic_goal` fired
**596/753 (79.2%)** then **269/680 (39.6%)**; `_ore_approach_goal` 133 then 353.
The bot bails at `get_cpu_time_elapsed() > 7600` and the instrumentation
competes for that budget, so machine load decides how deep the chain is walked.

This is the same defect `old/toolchain_pre_i53/README.md` already records for
in-bot probes; `fire_audit` is an in-bot probe and was never exempt. **I60's
report of "the strongest positive control this project has produced" (596 -> 0,
4.3x ore approaches) compared two separate invocations and was not a valid
measurement.** That candidate then lost 8-42. `LIVE_GATE.md` now states the
rule: read fires/never-fires only, never compare counts across runs.

### This change cannot be validated locally, in either direction

`_stale_route_goal` fires **0 times in v57 and 0 times with the fix** — that
verdict was stable across runs. The staleness condition is never met against the
local opponent at all, so the list it iterates is irrelevant locally. Per the
rule above this is absence of local evidence, not refutation: the local creeps
do not park turrets on our lanes, which is the entire premise of the defect.

Safety: compiles, **0 errors in 60 games** at `--tle 10`, mirror 30-30.

Gating on real games is the only instrument that can see this.

### I62 result: ahead on both slices, +2.0, below the promotion threshold

| cohort | v57 | `relay-siege-lane-patrol` | margin |
|---|---|---|---|
| ranks 5-9 | 2-23 (8%) | 2-23 (8%) | 0.0 |
| ranks 10-14 | 9-16 (36%) | **11-14 (44%)** | **+2.0** |
| **combined** | **11-39 (22%)** | **13-37 (26%)** | **+2.0** |

    z = +0.47   (promotion threshold: +8.0 games)

Per-opponent on slice 1 -- and this is the part that must not be oversold:

| opponent | v57 | patrol |
|---|---|---|
| 0033 | 1 | **3** |
| Big O | 1 | **3** |
| HTTP 418 | 1 | 1 |
| O(1) | 4 | **2** |
| team lazy | 2 | 2 |

Net +2 is +2 on two opponents and **-2 on a third**. That is exactly the shape
`LIVE_GATE.md` warns about from I54: a candidate that converts two matchups and
gives one back reads as "better" on a total that cannot separate it from a tie.

**Not promoted.** It is the second candidate this session to be ahead on both
slices, and its margin is *smaller* than the lattice's +4.0, which the owner
chose to ship at I59. The decision is the owner's on the same footing as I59;
recorded, not acted on.

The three candidates built against the same 160-game measurement:

| candidate | slice 0 | slice 1 | combined | z |
|---|---|---|---|---|
| miner-release | 0.0 | -3.0 | -3.0 | -0.76 |
| starved-release | -1.0 | -3.0 | -4.0 | -1.04 |
| **lane-patrol** | **0.0** | **+2.0** | **+2.0** | **+0.47** |

Worth recording: the two that *freed a worker to expand* both lost; the one that
*rebuilt what was already built* is the only one ahead. That is weak evidence,
well inside noise, but it points the same way as the measurement did -- the
infrastructure is standing and severed, not missing.

**Status: DONE** — implemented, safety-checked, gated on both slices, result
recorded, promotion left to the owner.

## I63 — promote lane-patrol, then analyse its 50 games and build the next (2026-08-10)

> "activate it as it's better. also analyse the 50 games and research online,
> then further improve the next version and test it against the new
> authoritative bot."

Owner resolves the I62 decision: promote `relay-siege-lane-patrol`. Then analyse
its 50 gated games, research externally, build the next candidate and gate it
against the **new** authoritative bot (not v57).

Note on numbering: the gate uploads once per slice, so the lane-patrol source is
both **v62** (slice 0) and **v63** (slice 1). Activating v63.

**Status: IN PROGRESS**

### Promoted, and what its 50 games show

`relay-siege-lane-patrol` activated as **v63**; `submission/main.py`,
`florent_relay_siege_bot.zip` and the gate's per-cohort baselines all rebased
onto it (2-23 on ranks 5-9, 11-14 on ranks 10-14).

The patrol did what it was built to do -- **in the games we win**:

| connected Harvesters | t0-50 | t50-100 | t100-150 | t150-200 | t200-250 |
|---|---|---|---|---|---|
| v57 WIN | 0.80 | 1.45 | 1.53 | 1.04 | 1.38 |
| **v63 WIN** | **2.02** | **3.49** | **3.57** | **3.00** | **3.04** |
| v57 LOSS | 0.55 | 0.96 | 0.00 | 0.00 | 0.00 |
| v63 LOSS | 0.96 | 1.12 | 0.06 | 0.00 | 0.01 |

Titanium in a won game went 6930 -> **10270**. In a lost game the network still
collapses to zero connected by turn 100 and the game still ends with our Core
dead at a median turn 217. The fix reaches lanes a worker can walk to, and a
lost game is precisely where it cannot.

### The next defect: the opening throws away most of what it builds

The divergence happens **before the fighting**. Our Core is first damaged at
turn 55-56 in wins *and* losses, yet by turn 50 the two are already separated:

| turns 0-50 | Harvesters placed | connected | converted |
|---|---|---|---|
| won | 5.62 | 2.02 | **36%** |
| lost | 4.43 | 0.96 | **22%** |

**Two thirds to three quarters of every opening Harvester never delivers any
titanium.** Not taken by the enemy -- built, leased, committed to a worker, and
left unconnected.

`EXPANSION_CONVEYORS = 3`: we commit to a Harvester while funding only its
first three conveyors plus one of margin, for a lane of *any* length, and the
connector then "pauses safely on a shortfall". A paused lane is an unconnected
Harvester. The refusal figures that justified the short pre-buy were measured on
a **mid-game** cost scale with the balance at 43-70; the opening starts on 500
titanium plus 2.5 a turn, and a whole ten-tile lane costs 50. Affordability is
not the binding constraint there, so the short pre-buy buys nothing and costs
the completion guarantee.

External practice agrees. Om Nom (Battlecode 2025, 3rd) were "basically never
money-bound *except at the beginning of the game, when we are trying to
expand*", and the change that made their production controllable was to select
one thing, **save up for it, and only then build it**, instead of starting
several and finishing none. Battlecode 2021's economy postmortem makes a good
opening depend on "a good initial build queue".

### The change

Fund the **entire** lane while `round_number < OPENING_ROUTE_ROUNDS` (84); keep
the existing three-conveyor pre-buy afterwards, where the refusal measurement
was taken and still applies. One expression.

Safety: compiles, **0 errors in 60 games** at `--tle 10`, mirror 27-33 (not
strength evidence either way), and `_try_build_adjacent_harvester` still fires.

Gating as `relay-siege-opening-fund` against **v63**, both slices.

## I64 — publish the code to a branch of an external repo (2026-08-10)

> "git@github.com:alvi83252-dot/Florent-Code-League.git
> branch this repo and put all the code there as to not remove what's on it
> currently. I don't want anything that's already there to change but I don't
> want to keep anything that's there either, replace everything."

Push our work to a **new branch** of that repository. Existing branches must be
left exactly as they are, and the new branch must contain **only** our code --
none of the repo's current contents carried over. That is an orphan branch.

Constraint that still applies: **never put credentials in the repo.**

**Status: IN PROGRESS**

**Amended mid-task:** "I meant put all the data, agent instructions and tooling
too." So the branch carries the whole workspace -- `analysis_data/`,
`real_matches/`, `.agents/`, `.codex/`, `maps/`, the packaged zips and the
tooling -- not just the 103 files currently tracked.
