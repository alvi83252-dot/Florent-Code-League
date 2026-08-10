# v35 checklist — agreed scope before submission

Every item below must be **implemented and verified** before v35 is uploaded.
Status values: `TODO`, `WIP`, `DONE`, or `CHANGED` (with the reason recorded).

Ranked baseline this version must beat, measured on identical opponents:

| version | vs top-5 (1900+) | vs ranks 6-10 |
|---|---|---|
| v27 | 0-35 (0%) | 6-29 (17%) |
| v32 | 0-25 (0%) | 5-20 (20%) |
| v33 | 1-24 (4%) | not sampled |
| v34 | 1-24 (4%) | 3-22 (12%) |

**No version built this session has beaten v32 on ranked evidence.** v34 destroys
3.7x more enemy economy than v33 (30.0 against 8.1 conveyors a game) and still
did not convert that into wins. That is the central open problem for v35.

---

## A. Offence

| # | Item | Status | Notes |
|---|---|---|---|
| A1 | Deal passive damage to their base before they attack ours | DONE | Forward turret placed early, on their side, firing without a worker present |
| A2 | Use barriers for offence | DONE | Wall the gap after cutting a transport; must run **before** the adjacent raid or it never executes |
| A3 | Use barriers to block their ore supply | DONE | Barrier placed directly on their deposits is permanent denial for 3 titanium and no unit cost |
| A5 | Weapons aimed at their core rather than our defence | DONE | Our turrets sit a median 5 tiles from our own core; theirs sit 8 from ours |
| A6 | Attack must not switch off — keep permanent pressure | DONE | v34 fixed the PHASE_HOLD lockout; verify it holds under the new paths |
| A12 | Rush their base as early as possible instead of turtling | DONE | Builder to their core, then a sentinel aimed inward |
| A16 | Survive sudden core rushes by rushing first, not by pure defence | PARTIAL | Must not regress against `test_support/probes/rusher.py` |

## B. Launchers — scope corrected

| # | Item | Status | Notes |
|---|---|---|---|
| A13a | Launchers used for the rush | CHANGED | **A launcher is not a weapon.** `Controller.launch(bot_pos, target)` picks up one of our builders and throws it up to 5 tiles (`ENGINE_FACTS.md:111`). It deals no damage. Used here as a delivery system: throw a builder to their core so it can plant a sentinel, saving roughly five turns of walking per throw |
| A13b | Launchers to block their ore access early | CHANGED | **A barrier dominates a launcher for blocking.** Barrier: 3 titanium, a *building*, exempt from cost scaling. Launcher: 20 titanium, a *unit*, raises every later conveyor and harvester by 20% of base. Identical blocking effect, so ore denial uses barriers (A3) |

## C. Economy and worker discipline

| # | Item | Status | Notes |
|---|---|---|---|
| C4 | Three core medics | DONE | Already present since v32 — verify still live and not shadowed |
| C7 | Reconnect broken supply lines instead of pacing | DONE | v34 added `_stale_route_goal`; verify it actually reconnects rather than walking |
| C8 | No idle pacing — every worker on a useful task | PARTIAL | Audit every path that ends in a bare move; each must serve attack, supply, repair, or healing |
| C15 | Steal their harvesters by cutting their track and laying ours | DONE | Harvester output is team-agnostic and splits across *all* adjacent conveyors regardless of owner (measured, `probe_steal.py`) |

## D. Codebase quality

| # | Item | Status | Notes |
|---|---|---|---|
| D9 | Audit whole codebase; move unused code, scripts and bots into `old/`; organise files | DONE | |
| D10 | Check the bot for dead/unreachable code, bugs, and stale logic | DONE | The A2 ordering bug is exactly this class of defect |
| D11 | Scripts for repeated tasks instead of ad-hoc throwaway programs | DONE | Benchmarking, replay analysis, and match pulling are all currently retyped each time |
| D14 | This file exists and is kept current | DONE | |

---

## Measurement rules for this version

* **Only ranked games decide.** The local mirror is retired as a strength
  signal: against the top five our income collapses to 0.00/turn by turn 200,
  against ourselves it never collapses at all, so the mirror cannot reproduce
  the failure being fixed (`IMPROVEMENT_ANALYSIS.md` section 7).
* The top-five cohort is **saturated** — they are rated 1900-2070 against our
  1549, so a 400-point gap predicts about 5% whatever we change. Ranks 6-10 are
  the band that can actually distinguish versions.
* Local runs remain valid for crash-freedom, TLE safety, and confirming that a
  new code path fires at all.

---

## Verification record (v35, 2026-08-08)

`automation/fire_audit.py` instruments every tactical method, plays a batch of
games, and reports paths that never execute. It exists because the defect that
cost us most this session was invisible to static analysis: `_try_supply_wall`
was referenced, correct, and called on every turn, yet placed **zero** barriers
across 45 ranked games, because the adjacent raid above it returned True first
every time. Static tools see a called method; only runtime shows a guard that
can never be satisfied.

Audit result for v35: **every instrumented path both runs and succeeds.**

Two further bugs of that same class were found and fixed by the audit:

* `_denial_goal` walked workers *onto* the ore tile, but `_try_supply_wall`
  scans the worker's four neighbours — so a worker standing on the deposit
  could never wall it. Fixed by approaching to an adjacent tile; denial fires
  rose from 14 to over 1000.
* `_try_supply_wall` consulted the cached `visible_ores`, which is rebuilt only
  on scan rounds, so walling was silently throttled to those turns. Fixed by
  querying `get_tile_env` live.

### Measured mechanism, 16 paired games against v32

| metric | v32 | v34 | v35 |
|---|---|---|---|
| games where we damaged their core | 11/16 | 11/16 | **14/16** |
| barriers a game | 0.0 | 1.5 | **2.5** |
| our titanium | **3985** | 3510 | 3355 |
| enemy conveyors destroyed | 355* | 287 | 244 |

\* v32 against v32 is a perfect mirror, so its kill count is symmetric and not
comparable.

### One change tried and reverted

Routing the final "nothing to do" fallback into siege staging is the obvious
fix for idle pacing, and it is wrong: it **reduced** the games in which we
damaged their core from 14/16 to 9/16. Extra bodies crowd the staging tiles and
occupy the exact squares a turret platform needs, so the pressure cancels
itself. Reverted, with the reason recorded at the call site. This is why C8 is
marked PARTIAL rather than DONE — the denial goal absorbs most idle turns, but
a genuine scout fallback remains and is currently the better option.

### Honest status of the open problem

v35 attacks their core in 14 of 16 games against v34's 11, and places the most
barriers of any version we have built. It also mines about 15% less titanium
than v32. Every attack increment this session has traded economy for offence,
and **on ranked evidence that trade has not yet produced wins**: v34 destroyed
3.7x more enemy economy than v33 and scored 12% against ranks 6-10 where v32
scored 20%. Those differences are not statistically separable at 25 games each
(p is around 0.7), so the honest position is that v32, v34 and v35 are not yet
distinguishable, and the ranks 6-10 benchmark for v35 is the deciding test.

---

## Result (2026-08-08)

**v35 against ranks 6-10: 3-22 (12%)** — identical to v34, against v32's 20%.
It did take a match off The Flotte Experience 3-2, its only match win.

| version | vs top-5 | vs ranks 6-10 |
|---|---|---|
| v32 | 0-25 (0%) | 5-20 (**20%**) |
| v34 | 1-24 (4%) | 3-22 (12%) |
| v35 | pending | 3-22 (12%) |

Every checklist item is implemented and verified to execute. The complete
attack package produced no ranked improvement, and the reason is now measured:
see `IMPROVEMENT_ANALYSIS.md` section 8. Passive income is excluded from
`titanium_collected`, so collected/2.5 is an exact count of *connected*
harvesters — and ours are connected 35% of the time against their 86%, from a
starting point of 60% at turn 50 when nothing has yet been destroyed.

**Offence is not the lever. Harvester connection is.** That is the v36 scope.

---

# v36 — rebuild always (2026-08-08)

## Answering "is everything implemented actually functional or unused?"

`automation/fire_audit.py` on v35, 16 games: **every instrumented path both runs
and succeeds at least once.** Nothing is dead code. Per-game success counts:

| path | per game | path | per game |
|---|---|---|---|
| `_try_watch_route` | 246 | `_try_supply_wall` | 7.6 |
| `_try_adjacent_raid` | 244 | `_try_sentinel_platform` | 2.3 |
| `_try_heal_priority` | 207 | `_try_active_shooter_response` | 2.3 |
| `_try_emergency_defence` | 157 | `_denial_goal` | 1.7 |
| `_try_offensive_platform` | 9.4 | `_try_siphon_conveyor` | 0.9 |
| `_try_build_adjacent_harvester` | 9.3 | `_try_attack_gunner` | 0.7 |

The problem was never unused features. It was that the repair path gave up.

## What was exactly lacking — measured, not inferred

`automation/economy_audit.py` on 70 overnight ladder games and 25 top-five games:

| cohort | our rebuild rate | our median delay | their rebuild | their delay |
|---|---|---|---|---|
| vs top-5 (1900+) | **9.3%** | **52 turns** | **90.3%** | **1 turn** |
| vs peers (~1546) | 40.1% | 25 turns | 33.6% | 10 turns |

Two defects produced the 9.3%:

1. **`ROUTE_STALE_ROUNDS = 45`.** A lane had to go unseen for 45 rounds before
   anybody walked over to check it. The measured 52-turn median delay is that
   constant plus the walk. Now **8**.
2. **`_retire_watched_route` deleted lanes permanently** and blacklisted their
   deposit. Strong opponents do not raid a lane once — they park a turret
   covering it and leave it there, so one enemy gunner permanently cost us a
   harvester, and they run seven. Now **suspends for 30 rounds and retries**.
3. **The Courier's idle turns went to `_next_scout_goal`** (438 pacing turns a
   game). It now patrols lanes on a 3-round cadence.

## Why this outranks the whole attack package

The exchange rate is decisive and was not checked until now. A conveyor has
20 HP; a gunner does 7 damage for 4 ammo a shot; ammo converts to titanium 1:1.

* Destroying one conveyor costs the attacker **3 shots = 12 titanium**.
* Replacing it costs the defender **3 titanium**.

**Rebuilding is four times cheaper than destroying.** Attacking supply lines is
therefore a losing trade against anyone who rebuilds — and they rebuild 90.3%
within one turn. That is the complete explanation for why v34 and v35 destroyed
3.7x more enemy economy than v33 and gained nothing: every conveyor we spent ten
builder-turns killing was replaced for 3 titanium on the next turn.

Also corrected: the 60% connection rate at turn 50 is **not** self-inflicted, as
section 8 of `IMPROVEMENT_ANALYSIS.md` first suggested. It is simply the
build-up ramp — the top five sit at 57% in the same window, and against peers we
reach 89% by turn 150. The collapse to 5% happens only against opponents who
sustain fire on our lanes.

## Measured effect, 16 paired games against v32

| | rebuild rate | median delay | games won | vs rusher |
|---|---|---|---|---|
| v35 | 27.8% | 12 turns | 4/16 | 1/8 |
| **v36** | **46.4%** | **8 turns** | 5/16 | 1/8 (no regression) |

Late-game connection improved from 76% to 99% in the 200-300 window.

## Status

| # | Item | Status |
|---|---|---|
| E1 | Never abandon a lane permanently | DONE |
| E2 | Detect a severed lane within 8 rounds, not 45 | DONE |
| E3 | Courier patrols lanes instead of pacing | DONE |
| E4 | `automation/economy_audit.py` for connection and rebuild rate | DONE |
| E5 | `automation/fire_audit.py` proves no path is unused | DONE |
| E6 | Archives moved to `old/archives/`, repo root cleaned | DONE |

---

# v37 — reroute around walled breaks (2026-08-08)

## v36 ranked result

**2-23 (8%)** against today's ranks 6-10. The ladder reshuffled overnight and
that cohort is harder than the one v34 and v35 were measured on (not adgato
1902 and Pivot 1854 were top-five yesterday). On the two shared opponents v36
matched v35 exactly. v37 is therefore being benchmarked against the *original*
five opponents for a clean comparison.

## Why rebuilding faster was not enough — measured

Of 408 of our conveyors destroyed across 25 ranked games:

| outcome | count | share |
|---|---|---|
| we rebuilt it first | 23 | 5.6% |
| **enemy built on the tile before we returned** | **184** | **45.1%** |
| tile left empty for the rest of the game | 201 | 49.3% |

Of those 184 blocks, **120 were barriers**, plus 26 gunners and 8 sentinels.
They cut the lane and then wall the gap — the same combination we adopted in
v35, used against us at scale. No amount of repair speed fixes a walled tile:
`can_build_conveyor` is simply false there forever.

The old code left this to the adjacent raid, with a comment saying so. That is
not an answer: a barrier has 30 hit points and a builder deals 2, so clearing
one costs fifteen worker-turns while every harvester upstream earns nothing,
and `_try_adjacent_raid` scores barriers at 20 so it usually shoots something
else anyway.

`_try_reroute_blocked_lane` replans the lane instead. The blocking tile is
already in `known_blocked`, so the existing planner avoids it at no extra cost,
and a detour is 3 titanium a tile against 30 titanium of builder fire.

## Verification

Against v32 the path is **dormant** — v32 places no barriers, so nothing is ever
blocked, and v37 measures identically to v36 (45.5% against 46.4% rebuild rate,
5/16 games, 1/8 against the rush probe). That is the desired behaviour, not a
null result.

Against an opponent that *does* wall (our own v36, 7.6 barriers a game) the
audit shows `_try_reroute_blocked_lane` firing **32 of 32 calls, 4 per game**.
It activates exactly against the teams that wall us and never otherwise.

## One genuinely unused path found

`_try_defensive_screen` fires 5 times per 16 games against v32 and **zero**
times against a walling opponent. It is effectively dead code behind a 48-round
cooldown and a very narrow trigger. Recorded here rather than quietly ignored;
it is a candidate for either removal or a rebuild, and since barriers do block
gunner rays it is plausibly worth reviving properly.

| # | Item | Status |
|---|---|---|
| F1 | Reroute a lane whose break has been walled | DONE |
| F2 | Confirm the path fires against walling opponents only | DONE |
| F3 | `_try_defensive_screen` identified as effectively unused | RECORDED |

---

# Open gaps after v37, with the negative results recorded

## The third gap, quantified

Ranked replays, 25 games against the top five:

| | harvesters placed/game | median reach (share of core-to-core span) | upper quartile | max |
|---|---|---|---|---|
| us | 7.0 | 0.36 | 0.50 | 1.14 |
| them | **10.7** | **0.46** | **0.71** | **2.50** |

They harvest our half of the board routinely, and past our core in the extreme.

## Negative result: `_ore_is_safe` is NOT the cause — do not retry this

The obvious fix is to relax the deposit-safety margin, which rejects ore four or
more steps closer to the enemy core. Tested at margins 8 and 14 over 16 paired
games each:

| variant | harvesters placed | median reach | connection 100-200 | titanium |
|---|---|---|---|---|
| v37 (margin 4) | 7.5 | 0.50 | 80% | 3245 |
| margin 8 | 8.0 | 0.50 | 76% | 3265 |
| margin 14 | 7.5 | 0.50 | 76% | 3265 |

**Completely inert.** Reach does not move, because our mirror reach is already
0.50 — *above* the leaders' 0.46. The predicate was never binding. The ranked
figure of 0.36 is therefore an outcome of being pushed off the board, not of a
self-imposed limit, and relaxing the margin cannot fix it. Not shipped.

A second reading of the same data: the leaders' extra placements are largely
*replacements*. They place 10.7 and keep 7; we place 7.0 and keep 3. That routes
back to retention and repair, which is what v36 and v37 address.

## Open inefficiency: 432 pacing turns a game

`automation/fire_audit.py` on v37 against a walling opponent: `_next_scout_goal`
returns a destination **432 times a game**, against 8.9 harvester builds. With
five builders over roughly 250 turns that is about **35% of all our worker-turns
spent walking to symmetry waypoints**.

It is not obvious what to do with them, and one plausible answer is already
disproved: routing the fallback into siege staging *reduced* the games in which
we damaged their core from 14/16 to 9/16, because extra bodies occupy the exact
tiles a turret platform needs. `_denial_goal` currently absorbs only about one
of those turns a game, since it requires enemy-side ore within ten tiles.

The reason those turns exist is that `_best_visible_ore` returned nothing — every
known deposit is taken, claimed by another worker, or blacklisted. So this is a
*symptom of deposit scarcity*, not of bad fallback logic, and the productive use
of an idle worker on a mined-out map is a genuinely open question. Recorded
rather than guessed at.

---

# Final: v37 cohort result and the standing decision

**v37 against the original five opponents: 3-22 (12%)** — identical to v34 and
v35, both also 3-22.

| version | vs the same five | notes |
|---|---|---|
| v32 | **5-20 (20%)** | best unrated result we have |
| v34 | 3-22 (12%) | forward turrets, PHASE_HOLD unlocked |
| v35 | 3-22 (12%) | + barriers, denial, siphon, sentinel siege |
| v37 | 3-22 (12%) | + rebuild-always, reroute around walls |

Per opponent v37 beat v34 and v35 on Erebus (1-4 against 0-5 twice) and lost the
Flotte match v35 won. Net: **no separation whatsoever.**

## Why this cohort cannot settle it, and what can

Two-sided Fisher on v32's 5-20 against v37's 3-22 gives **p ≈ 0.7**. Twenty-five
games cannot distinguish a 12% bot from a 20% bot, and both samples are one pass
of five opponents. Running it again would cost another rate-limited hour and
still not separate them.

The ladder can. It plays continuously and free against opponents at our own
rating and reports an Elo delta per match:

| version | matches | games | game% | elo/match | median opponent |
|---|---|---|---|---|---|
| v34 | 15 | 37-38 | 49.3% | **-0.77** | 1507 |
| v35 | 53 | 136-129 | 51.3% | **-0.22** | 1552 |
| v36 | 1 | 5-0 | 100% | +15.98 | 1507 |

`automation/ladder_report.py` prints this on demand. v36's +15.98 is one match
and means nothing; v35's -0.22 over 53 matches is the only figure here with any
power, and it says v35 is break-even against its own rating band.

## The standing decision

Leave **v37** active and let the ladder accumulate roughly 50 matches, then run
`automation/ladder_report.py`. Keep v37 if its elo/match is clearly above v35's
-0.22; reactivate v32 if it is below. This spends no rate limit and answers the
question with a sample size that can actually support it.

## Session ledger, honestly

Validated by measurement:

* the PHASE_HOLD lockout that disabled all offence whenever our core was touched
* the rebuild rate, 27.8% -> 46.4%, and delay 12 -> 8 turns
* rerouting around walled breaks, firing 32/32 when an opponent walls
* the replay parser bug that hid every point of core damage
* passive income is excluded from `titanium_collected`, which makes connection
  rate an exact measurement rather than an estimate
* rebuilding costs 3 titanium against 12 to destroy — attacking supply lines is
  a losing trade against anyone who rebuilds

Not validated: **that any of it wins more games than v32.** Five successive
versions sit at 10-15% on the cohort where v32 sits at 20%, and while none of
those gaps is statistically real, neither is any improvement.

---

# v38 — seal every cut (2026-08-08)

## You were right about walling, and my earlier framing was wrong

The "rebuilding costs 3, destroying costs 12" arithmetic only holds for a *bare*
cut. Measured over 70 ladder games:

| | cases | they rebuilt |
|---|---|---|
| we cut **and walled** the tile | 140 | **5.7%** |
| we cut and left it bare | 596 | **40.1%** |

Walling cuts their rebuild rate **sevenfold**. Cutting alone is a losing trade;
cut-then-seal is decisive. The problem was coverage: only **140 of 736 cuts
(19%)** were ever sealed.

Two causes, both fixed:

1. `cut_sites` was populated only by `_try_adjacent_raid`, so every kill our
   turrets made — 150 to 200 shots a game — was invisible to the walling logic.
   `_observe` now records any tile that held an enemy transport and is now empty.
2. Walling could fire only when a worker already stood beside the tile, and our
   turrets make their kills far from anybody. `_seal_goal` now *walks* an idle
   worker to a cut and seals it. The opening gate (`round >= 70` unless Vanguard)
   was also removed for sealing; it now applies only to ore denial, which is the
   branch that involves walking somewhere speculative.

## Measured, 16 paired games against v32

| | barriers/game | seal coverage | walled-rebuilt | our titanium | their titanium | won |
|---|---|---|---|---|---|---|
| v36 | 6.2 | 29.0% | 5.0% | 3245 | 4530 | 5/16 |
| v37 | 6.2 | 28.9% | 4.9% | 3245 | 4135 | 5/16 |
| **v38** | **7.6** | **31.4%** | **2.6%** | **4145** | **3760** | **6/16** |

Our titanium **+28%** and theirs −9%, with no rush regression (1/8 both). This is
the first change this session that improves our own economy while damaging
theirs — because sealing converts idle turns into work that also denies their
income. Idle pacing fell from **432 to 272 turns a game (−37%)**.

## Two requests that the data says are already solved

Lane build time and harvester placement speed are **already better than the
rankers**, so there is nothing to reduce:

| | our first harvester | conveyors per harvester | turn reaching 100 collected |
|---|---|---|---|
| vs top-5 | turn **4** (them 4) | **3.6** (them 4.6) | **25** (them 26) |
| vs peers | turn **4** (them 7) | **3.9** (them 4.5) | **28** (them 40) |

Our lanes are *shorter* than theirs and our harvesters go down *earlier*. Trunk
merging was considered and rejected: it would optimise a non-problem while
changing route semantics (the final tile's expected direction stops being the
core ingress), which is a real risk of breaking the economy for no measured gain.

## The teammate's suggestions — tested, not assumed

Their central claim is that we are passive because the offence gates open too
late. **Measured, the gates are not binding.**

* Lowering the `_offence_release_round` caps as proposed (54→40 and 68→46) left
  the first gunner at turn **42, unchanged**, while titanium fell 4145 → 3660,
  the opponent's rose 3760 → 4205, and connection fell 86% → 79%. Inert on its
  stated target, harmful everywhere else. **Not adopted.**
* The underlying premise is already false as of v34: in ranked games our median
  first gunner lands on turn **32, the same as the top teams**. The "turn 67"
  figure they may be recalling is the v26 baseline, from before the PHASE_HOLD
  lockout was fixed.
* We are not money-bound either: median held titanium at the release round is
  46 against a gunner cost near 40, and peak held titanium between release and
  the actual build is 246.

Their good instincts, already implemented independently: keeping the early r4-7
gunner (retained), and not going quiet afterwards (that is exactly the
PHASE_HOLD fix in v34). Their "do not" list is sound and was already followed —
no `_astar` rewrite, no Store slot changes, `main.py` remains the only
submission file.

| # | Item | Status |
|---|---|---|
| G1 | Seal every cut, not just builder-made ones | DONE |
| G2 | Remove the opening gate on sealing | DONE |
| G3 | `_seal_goal` walks idle workers to unsealed cuts | DONE |
| G4 | Lane build time / harvester speed | ALREADY AHEAD — measured, no change |
| G5 | Teammate's offence-release knob | TESTED, REJECTED (inert + harmful) |

## v38 ranked result: 7-18 (28%) — best of the session

| version | vs the same five opponents |
|---|---|
| **v38** | **7-18 (28%)** |
| v32 | 5-20 (20%) |
| v34 / v35 / v37 | 3-22 (12%) each |

It also took a match off Besvikomat (3-2) and won 2 games against team lazy,
who had beaten v34, v35 and v37 by 0-5 each.

**But it is not statistically significant.** Two-sided Fisher: against v32's
5-20, p = 0.74; against v37's 3-22, p = 0.29; against the pooled v34+v35+v37
9-66, p = 0.11. Twenty-five games still cannot separate 28% from 20%.

What makes v38 more credible than its win rate alone is that the *mechanism*
moved in the predicted direction and was measured independently: seal coverage
19% -> 31.4%, walled-rebuild 4.9% -> 2.6%, our titanium +28% while the
opponent's fell 9%, and idle pacing 432 -> 272 turns a game. A win rate and a
mechanism moving together is weaker than a significant p-value and stronger than
either alone.

## Negative result: do not raise sealing above mining

Tested moving `_seal_goal` ahead of ore selection, and separately with the walk
limit raised from 14 to 20:

| variant | barriers/game | coverage | our titanium | won |
|---|---|---|---|---|
| v38 (seal as last resort) | 7.6 | 31.4% | **4145** | **6/16** |
| seal before mining | 9.2 | 36.0% | 3595 | 5/16 |
| seal before mining, walk 20 | 9.1 | 35.9% | 3595 | 5/16 |

Higher coverage, worse outcome. Sealing pays because it uses turns that were
otherwise wasted; buying it with mining turns costs more than it returns. v38's
ordering — every productive task first, sealing instead of pacing — is correct
and stays. Not shipped.

---

# v39 — feed the turrets (2026-08-08)

## Looking at an actual board, not just statistics

`automation/board_view.py` renders a real game's entities at a chosen turn.
Ranked game vs sporks, our team uppercase:

```
turn 30            turn 60            turn 120
......h...         ......h...         ......h...
.....--b..         .....---h.         .....---h.
..cc--H.B.         ..cc--x...         ..cc--x...
.-ccb.=...         .-cc..=...         .-cc-.=...
.-...G=...         .-...G=.G.         .-..-G=g..
b-gb..=B..         .-g.b.=B..         .-g.-g=...
.-BB..CC..         .-bb..CC..         .-..-xCCbb
.-.H==CC..         .-.H==CC..         .-.H-=CC..
.h........         .hb.......         .h.--.....
....B.....         .....B....         ...h......
us 2 harvesters    us 1 harvester     us 0 harvesters
them 2             them 3             them 5, 17 conveyors
```

At turn 30 the game is dead even. Our harvester `H` sits on the ore at (6,2)
with a three-tile lane home. By turn 60 that harvester is gone and there is an
enemy **barrier on that exact tile** — they killed it and sealed the deposit, so
it can never be worked again. We keep maintaining the three dead conveyors below
it for the rest of the game. By turn 120 we have no harvesters at all while they
run 17 conveyors and five harvesters, three of them on *our* half.

Also visible: our gunner at (8,4) sits on the map edge where nothing passes.

## The turrets were starving, not merely misplaced

Per-turret shot counts across 25 ranked games against the top five:

| | turrets | never fired a shot | median shots |
|---|---|---|---|
| us | 194 | **72 (37.1%)** | 3.0 |
| them | 318 | 11 (3.5%) | 8.5 |

Ammunition explains it. `ammo_target` defaulted to **0**, so ammunition was
bought only inside a twelve-round window after a builder requested it, while a
turret lives about sixty-four turns:

| turn | our ammo | their ammo |
|---|---|---|
| 30 | 0 | 25 |
| 90 | 2 | 41 |
| 240 | 2 | 56 |

**We held less than one gunner shot for 60.1% of the turn-slices in which we
owned a turret. They were dry 1.5% of the time.** A forward gunner with no
ammunition is still a wasted unit, so placement alone could not have fixed this.

Fixes: a standing `ARMED_AMMO_FLOOR` of 60 once the team has ever built a
turret, and ammunition pre-empting the construction reserve when the pool falls
below 24 — but not before round 48, because overriding the first lane's reserve
measurably weakened the opening.

## One cut per lane, then move on

Per the standing instruction: a lane is severed by a single sealed gap, so
`_try_adjacent_raid` now skips a transport when we have already walled a tile
within two squares of it. Continuing to chew the same trunk spends ten
builder-turns a conveyor to remove capacity that is already earning them
nothing, while a different lane goes untouched.

## Measured, 16 paired games against v32

| | never fired | dry time | ammo at turn 150 | turret shots | our titanium | their titanium |
|---|---|---|---|---|---|---|
| v38 | 27.9% | 49.6% | 3 | 202 | 4145 | 3760 |
| **v39** | **9.2%** | **5.6%** | **42** | **222** | **4305** | **3300** |

Rush defence over 24 games: our core survives **24/24** against v38's 21/24,
median final core HP 490 against 486.

## On focused early gunner attacks

The enemy Core is **already** the top-ranked offensive target — priority 1000 in
`_offensive_targets`, above every building — and each builder selects
independently, so they converge on it without extra coordination. Locally we
damage their Core in 14 of 16 games. In ranked games we managed it in only 4 of
25, and the reason is not target selection: it is that we could not afford to
fire. That is precisely what the ammunition fix addresses.

Kings College Munich (1588) has been added to the benchmark cohort.

## Placement: what the ammunition fix already did, and one honest failure

The ammunition fix improved siting on its own, because a turret that cannot fire
is indistinguishable from one placed badly. Turrets built, and how many never
fired, by distance from our own Core:

| distance | v38 built / never fired | v39 built / never fired |
|---|---|---|
| 0-4 | 92 / **47.8%** | 47 / **8.5%** |
| 5-9 | 117 / 32.5% | 114 / 14.9% |
| 15-19 | 56 / 16.1% | 57 / 5.3% |
| 20-24 | 54 / 14.8% | 30 / **0.0%** |

Home turret construction roughly halved and the near-Core waste fell from 47.8%
to 8.5%, without any change to placement logic.

**Failure, recorded so it is not retried.** A forward-siting tiebreak — among
squares that are equally supported and equally risky, prefer the one nearer
their Core — looked free and measured worse on every axis:

| | turret distance own/enemy | never fired | our titanium | won |
|---|---|---|---|---|
| v39 | 9.0 / 9.0 | 9.2% | **4305** | **5/16** |
| with forward tiebreak | 9.0 / 9.0 | 3.8% | 3155 | 3/16 |

It did not move placement at all, because the support and risk keys dominate the
ordering, and it cost 27% of our titanium. Reverted, with the reason left at the
call site.

## Dead deposits are now retired

From the board rendering: they kill a Harvester and place a Barrier on the ore,
which permanently deletes the deposit, and we went on maintaining the lane
beneath it for ninety turns. `_try_watch_route` now detects an enemy building on
a lane's source tile, blacklists that deposit and drops the lane, instead of
attempting a re-route that has no source to route from. Rebuild delay improved
from 10 to 7 turns and the opponent's from 89 to 158.

---

# Wall and gunner placement: six implementations, all measured worse

Standing instruction was to implement the wall-placement and gunner-placement
fixes fully **before** any further submission. All six were implemented and
measured against v32 over 16 paired games each. **None is shipped**, because
none beat the v39 baseline. `submission/` is left at v39, which is the live bot.

## The diagnosis that started it

Lanes, not tiles, are the unit that matters: severing any one tile of a run
idles every harvester behind it. Measured over 16 games, their transports formed
about 30 distinct runs of three or more tiles, and we had a wall touching only
**25.8%** of them. Three quarters of their network was never touched, while our
barriers piled up around the two or three lanes we happened to fight over.

## What was tried

| # | change | lanes severed | our/their titanium | won |
|---|---|---|---|---|
| — | **v39 baseline** | **25.8%** | **1.30** | 5/16 |
| 1 | `_lane_cut_goal` — walk to the nearest lane we have not severed | 20.0% | 1.21 | 5/16 |
| 2 | Builders only finish transports at low HP; gunners do demolition | 21.9% | 1.07 | **6/16** |
| 3 | Escort gunners raised from 1 to 3 per builder, sited on their lanes | 20.6% | 1.15 | 5/16 |
| 4 | Forward siting tiebreak among equally safe squares | — | 0.86 | 3/16 |
| 5 | Core medic recall, three roles | — | 0.93 | 4/16 |
| 6 | Core medic recall, Warden only, range 9 | — | 1.06 | 5/16 |

Details worth keeping:

* **(1) Lane targeting made severance worse, not better.** Walking to an
  untouched lane is only useful if the worker can then cut it, and a builder
  needs ten turns to cut one conveyor. The walk displaced the cutting.
* **(2) is the interesting one.** It produced the most wins (6/16) and the most
  titanium (4705) of anything tested, but *both* economies rose — theirs by 33%
  — so the relative position worsened. Grinding does suppress them somewhat;
  the open question is whether suppression or our own growth matters more, and
  16 games cannot answer it.
* **(3)** More escort gunners did not convert into more sealed lanes, because
  the seal still requires a builder to walk to the gap afterwards.
* **(4) Forward siting did not move placement at all** — turret distance from
  either core was unchanged, because the support and risk keys dominate the
  ordering — and cost 27% of our titanium.
* **(5) and (6)**: see the medic bug below.

## A real latent bug found: nothing ever sends a medic to the Core

`_is_core_medic` elects up to three healers, but **only from builders already
orthogonally adjacent to the Core**, and no code path ever walks one there. The
"three medics" rule therefore silently degraded to "whoever happens to be
standing next to the Core heals it". Measured across 25 ranked games: our Core
took **1889 damage ticks and received 205 heals, with zero healing in 13 of the
25 games**.

The fix is genuine and the implementation is not. Recalling three roles lifted
heals from 171 to 731 in 16 games and still left the Core **worse off** — median
final HP 484 → 440 — because it cost 33% of our titanium. Narrowing it to the
Warden alone at range 9 gave heals 189 and titanium 3505, still below v39's
4305 at HP 484. Healing loses to mining because the titanium it consumes is the
titanium that would have replaced the lane being shot.

**Recorded as an open bug, not a fixed one.** Any future attempt should trigger
on observed Core HP loss rather than the shared threat lease, which is live
almost permanently against strong opponents and therefore recalls constantly.

## Status

| # | Item | Status |
|---|---|---|
| H1 | Wall placement — one wall per lane | IMPLEMENTED, MEASURED WORSE, NOT SHIPPED |
| H2 | Gunner placement — forward / on their lanes | IMPLEMENTED (two ways), MEASURED WORSE, NOT SHIPPED |
| H3 | Builders build instead of grinding | IMPLEMENTED, best wins and titanium, worse relative position — UNRESOLVED |
| H4 | Core medic recall | BUG CONFIRMED, two fixes both cost more than they saved — OPEN |
| H5 | Kings College Munich added to the benchmark cohort | DONE |
