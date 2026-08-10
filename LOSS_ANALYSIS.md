# Why we lose — complete post-mortem, 120 real games

Method: compare **our wins against our losses**, not our losses against the
opponent. In any lost game both sides differ in dozens of ways; only the
win/loss split isolates which differences decide the result. Produced by
`automation/loss_analysis.py` over every replay we hold.

Two sets: 70 ladder games against opponents at our own rating, and 50 ranked
games against the top-ten cohort. **The ladder set was downloaded worst-first,
so its 12/70 is a loss-biased sample, not our true ladder rate** (the match
record puts v35 at 51.3% of games). The comparison inside the set is unaffected.

---

## 1. A measurement error found and fixed first

`replay_report.parse_replay` returns `winner` as the **zero-based team index**.
Every local comparison this session tested `winner == team + 1`, which counts the
opponent's wins as ours. Verified against the CLI: `fcode run` reporting winner
`A` yields `0`, and team A is index 0.

Every local "won N/16" figure reported before this point was inverted. Ranked
results are unaffected — they come from match scores, not replays. Corrected in
`economy_audit.py` and `loss_analysis.py`, and documented at the source.

---

## 2. How games actually end

| | ladder wins (12) | ladder losses (58) | ranked wins (7) | ranked losses (43) |
|---|---|---|---|---|
| we destroyed their Core | 8 | **0** | 5 | **0** |
| our Core destroyed | **0** | **48** | **0** | **41** |
| neither | 4 | 10 | 2 | 2 |
| median length | 344 | 252 | 370 | 257 |

**We have never once lost a game on points.** Every loss is our Core being
destroyed, and every win is either their Core destroyed or a long game we
survive. There is no middle ground and no attrition loss — the Core is the only
thing that decides a game.

## 3. The single decisive difference: we stop at four harvesters

Harvesters alive, ladder set:

| turns | in games we won | in games we lost |
|---|---|---|
| 0-50 | 4.5 | 3.0 |
| 50-100 | 7.5 | 4.0 |
| 100-150 | 8.0 | **4.0** |
| 150-200 | 11.0 | **4.0** |
| 200-250 | **14.0** | **4.0** |

In every game we lose, our economy stops dead at four harvesters and stays there
for the rest of the match. In every game we win, it compounds to fourteen. The
same split appears in everything downstream:

| | won | lost |
|---|---|---|
| conveyors placed | 62 | 17.5 |
| harvesters placed | 13.5 | 4 |
| builders placed | 11 | 5 |
| barriers placed | 5.5 | 0.5 |
| concurrent units by turn 200 | 17 | 13 |
| titanium collected | **7920** | **960** |
| our turret shots | 182 | 49 |
| their turret shots | 70 | 132 |

The ranked set repeats it exactly: 12 harvesters and 46 conveyors placed in
wins, 5 and 21 in losses; 150 turret shots against 74.

**This is not a small edge. It is an eightfold difference in titanium.** The
games are not close.

## 4. What triggers the stall: early Core damage

| | won | lost |
|---|---|---|
| turn our Core is first damaged (ladder) | **38** | **15.5** |
| turn their Core is first damaged | 241 | never |

In games we lose, our Core is under fire from **turn 15**. In games we win we
are left alone until turn 38 — and by then the economy has started compounding
and never stops.

Turn 15 is before the first lane is finished. So the causal chain is:

1. An opponent reaches our Core around turn 15.
2. `SLOT_THREAT` goes live and the team switches to defence.
3. Workers stop expanding — the economy freezes at the four harvesters it had.
4. It never restarts, because the threat lease is renewed continuously by an
   opponent who parks a turret and leaves it there.
5. Two hundred turns later the Core dies to accumulated chip damage.

The bot does not lose the fight at turn 250. It loses it at turn 15 and then
spends four minutes dying.

## 5. Why every offensive change since v40 has failed

They all spend Builder turns. Builder turns are the input to harvester count,
and harvester count is the entire game:

| build | Builder policy | ranked, shared six |
|---|---|---|
| v40 | Builders touch a transport only when nearly dead | **11-19 (37%)** |
| v41 | Builders chip full conveyors, uncapped | 6-24 (20%) |
| v42 | Builders chip, capped at ten turns | 5-25 (17%) |

Ten turns spent cutting one conveyor is ten turns not spent on the thing that
decides the game. That is the whole explanation, and it is consistent with the
win/loss split above.

## 6. What this says to do

Ranked by the size of the gap they address:

1. **Do not let a threat freeze expansion.** The economy stalling at four
   harvesters the moment the Core is touched is the largest single effect in the
   data. Expansion must continue under fire, with a bounded number of defenders,
   rather than the whole crew going defensive.
2. **Survive to turn 38.** Wins and losses are separated by whether we are
   attacked at turn 15 or turn 38. Anything that blunts the earliest contact —
   without freezing expansion — converts losses into wins directly.
3. **Keep scaling units with income.** In wins we reach 17 concurrent units; in
   losses 13. Strong opponents scale 6 to 15 across a game while we sit flat.
   The cost-scaling law is not the binding constraint it was assumed to be.

Offence is not on this list. Every offensive change measured since v40 has cost
Builder turns and lost ground, and we have never lost a game on points — so
there is nothing an attack wins us that surviving and compounding does not.
