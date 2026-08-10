# Handoff prompt — next bot improvement cycle

Paste everything below the line into a fresh Claude Code session started in
`/home/pengen/Desktop/DCIM/stocholm_hackathon`.

---

You are picking up an established competitive-bot project mid-stream. It is a
Python bot for the Florent Code League "Relay Siege" arena, played through the
official `fcode` CLI. Your job is to make the bot measurably stronger against
top-ranked teams and, only if the evidence earns it, ship that change.

## Read these first, in this order

1. `AGENTS.md` — layout, engine facts, promotion protocol, working rules.
2. `INSTRUCTIONS.md` — the authoritative instruction register. Read **I45, I46,
   and I47** (the end of the file) closely; they contain the current diagnosis
   and everything recently ruled out.
3. `LOSS_ANALYSIS.md` — why we lose, from 120 real games.
4. `test_support/ENGINE_FACTS.md` — measured engine mechanics, each naming the
   probe that proves it.
5. `fcode status`

Note that `AGENTS.md`'s "Current strategy" section is stale — it still
describes the v26 era. `INSTRUCTIONS.md` is authoritative where they disagree.
Updating `AGENTS.md` is welcome.

## Where things stand

- Active server bot: **v49** (`relay-siege-growth-budget`). Rating ~1573 Gold,
  rank ~#28 of 115.
- `submission/main.py` is **local v50**, which is byte-equivalent in behaviour
  to server v49. The tree is clean and committed.
- Git metadata is in `.local-git`, not `.git`. Always use
  `git --git-dir=.local-git --work-tree=. <command>`. Latest commit: `3b80af3`.

## The diagnosis you are inheriting

**93% of our losses are our Core being destroyed, at a median turn of 230.** We
are not out-grown — we are killed. Median titanium in a lost game (780) is a
symptom of the game ending early, not a cause. Every economic intervention
since v44 has been aimed at a failure mode that accounts for 7% of losses.

The enemy plants ~14.8 Gunners a game, 7.89 of them within chebyshev 4 of our
Core, with the first turret inside 8 tiles by median turn 17 in 99 of 100
games. We field 8.5. We are losing a turret siege on our own Core.

I47 instrumented `_try_active_shooter_response`, the exact counter to that
siege. Over eight games against `test_support/probes/rusher.py`, of 288
responses that reach the purchase — **every one of them a ray on our own
Core**:

    refused: cannot afford a Gunner            204   71%
    affordable                                  84
      no legal firing site                      44   52% of affordable
      site found                                40
        allowed by _turret_emergency            39
        refused by _may_build_turret             1

At the moment of need we hold a mean of **30 titanium against a Gunner costing
62** — 3x its base 20, because our own unit count sets the cost scale. Only
7.9% of refusals are short by 10 or less.

## Closed directions — do not re-litigate without new causal evidence

- **Making the counter-turret affordable by reallocating titanium.** I47 tried
  reserving a Gunner's price against ammunition conversion (40-50, 44.4%),
  against the expansion commitment gate (43-47, 47.8%), and lowering the late
  worker cap (40-50, 44.4%). The first is the informative one: it worked as
  designed — ammunition conversion fell 4863 to 3989 titanium over eight games
  — and left us **poorer** at the moment of need, 19.7 against 29.7, with the
  Gunner's price risen 62 to 72. Titanium saved from ammunition was spent on
  expansion, which raised our unit count, which raised the cost scale on the
  turret we were trying to buy. **Reallocation moves the poverty, it does not
  remove it.** A fix must come from outside the budget: a cheaper answer, or
  fewer enemy turrets to answer.
- **`_may_build_turret` as the blocker.** One refusal in 288. Stop suspecting it.
- **Barrier/wall screens around the Core.** I46, four variants, all rejected.
  The tiles that block an aligned ray are the tiles our own lanes need, and a
  Gunner at chebyshev 1-2 sits inside any possible screen.
- **Offence and lane-cutting.** Every offensive change since v40 measured
  worse; they all spend Builder turns. We have never lost a game on points.
- **Economy work.** Across v40/v46/v49 our economy rose monotonically (1949,
  2189, 2385 mean titanium) and wins went 10, 9, 8.

## How candidates are tested now — read this first

**`automation/live_gate.py` is the only promotion protocol.** Full detail in
`automation/LIVE_GATE.md`. A candidate is judged by playing **real opponents**:

1. wait for the unrated quota *and* for a ladder match to conclude — both
   before anything is activated;
2. upload the candidate and activate it;
3. five unrated challenges against the frozen cohort (ranks **9–13**, the band
   a top-16 finish has to take a place from);
4. restore the authoritative version, unconditionally;
5. promote only if the candidate beat the authoritative record on that cohort.

```bash
python3.13 automation/live_gate.py --baseline                 # score the active bot
python3.13 automation/live_gate.py candidate.zip --name relay-siege-<change> --promote
python3.13 automation/live_gate.py --restore                  # if anything goes wrong
```

**Authoritative record to beat: v49 scored 7–18 (28.0%) against ranks 9–13.**

The cohort band is the most important setting in the tool. Against ranks 1–5
the same bot scores 2–23 (8.0%), where a real improvement moves 2 wins to 3 and
no 25-game sample can resolve it. Never set the band below our own rank.

**If a run is interrupted, check `fcode status` and run `--restore`.** Between
activation and restore, any ladder match the platform schedules is played by
the candidate.

## Why every local harness was retired

They are in `old/toolchain_pre_i53/` with the evidence. The short version:
seven candidates across I48–I52 were "not worse" on every local measure, and
the two that reached a remote gate came back **10–15** and **11–14**. Same
direction both times — a systematic bias, not noise.

I48 did build a referee that genuinely worked (it separated a defence ablation
at t = 3.09 where the older creeps could not), but it only saw Core defence,
and I50 showed that is not the failing stage. I52 then found the mechanism that
mattered was unreachable locally at all: against every creep in the repository
`_try_offensive_platform` is never called and `_knows_enemy_economy` never
fires, and v50 plants 18.72 turrets a game against the besieger versus 8.29 in
real games, because a permanent Core threat routes every purchase through the
`_turret_emergency` bypass.

Local runs are still worth exactly three things — crash-freedom, TLE safety at
`--tle 10`, and **whether a code path fires**. `fire_audit.py` caught four
candidates that never executed; it is worth more than every local A/B combined.

## What the replays say the problem is

`automation/counter_chain.py` over 175 ranked games (builds v46–v49),
uninstrumented:

|  | our home | their home | our siege | their siege |
|---|---|---|---|---|
| planted per game | **6.87** | 2.93 | **1.16** | **11.35** |
| median lifetime, turns | 96 | 49 | 102 | 28 |
| ever fired a shot | 88.9% | 91.0% | 96.1% | 90.7% |
| mean shots each | 14.5 | 9.8 | **34.9** | 15.4 |

Our Core defence is not failing — we out-build, out-live and out-shoot them at
our own Core. The asymmetry is siege, roughly 10:1, and a turret of ours at
*their* Core is the most productive asset either side owns. Closing that is not
a guard tweak; it is how Builders are allocated across the whole game.

Published summary:
https://claude.ai/code/artifact/3f5c496c-80ec-49d3-911c-4149259624dd

## Closed directions — do not re-litigate without new causal evidence

- **Defensive acquisition.** I47 closed affordability-by-reallocation; I49
  measured an unleakable reserve at −7.1 ± 14.8 Core HP; I50 showed the defence
  was never the failing stage. Three cycles at the healthiest part of the bot.
- **Barrier screens** (I46, four variants) and a **reactive barrier on the live
  ray** (I48).
- **Economy work.** Across v40/v46/v49 economy rose monotonically and wins went
  10, 9, 8.
- **In-bot counter probes.** They trip the bot's own CPU guards; three variants
  of one probe returned 88, 77, 28 and 0 for the same quantity on the same
  code. Use replays.

## Hard rules

- **Update `INSTRUCTIONS.md` the moment you receive an instruction, before
  starting work.** An entry may only be marked DONE when the behaviour is
  confirmed in `submission/main.py` *and* confirmed to execute at runtime by
  `automation/fire_audit.py`. Compiling is not evidence.
- **Never close an instruction because a local A/B measured it worse.** Local
  games are evidence of exactly three things: crash-freedom, TLE safety, and
  whether a code path fires.
- **Change exactly one thing and A/B it alone.** 90 paired both-seat games take
  about two minutes:
  `python3.13 automation/local_ab.py <cand>.py <base>.py --seeds 101 202 303 --jobs 14 --tle 0`
- Verify any retained change at `--tle 10`, the server's turn limit, before
  packaging.
- **Promotion is decided by `automation/live_gate.py` and nothing else.** Read
  `automation/LIVE_GATE.md`. A candidate is activated between ladder matches,
  plays five unrated challenges against a frozen cohort, and the authoritative
  version is restored unconditionally; it is promoted only if it beats the
  authoritative version's record on the same cohort. Every earlier flow — the
  25-game paired `version_gate.py`, the local A/B harnesses, the Core-defence
  referee — is retired in `old/toolchain_pre_i53/` with the evidence that
  retired it.
- **A local win rate is not evidence of strength.** Local runs are good for
  three things only: crash-freedom, TLE safety at `--tle 10`, and whether a
  code path fires. Seven candidates across I48–I52 were locally "not worse" and
  the two that reached a remote gate came back 10–15 and 11–14.
- **Run `automation/fire_audit.py` before gating anything.** Four of those
  seven candidates were paths that never fired at runtime, and it caught all
  four.
- Fcode allows five test/unrated match requests per rolling ten minutes, which
  is exactly what one live-gate run consumes. Polling is free.
- **If a gate run is interrupted, check `fcode status` and run
  `python3.13 automation/live_gate.py --restore`.**
- Keep `florent_relay_siege_bot.zip` (the baseline) in the root. It was rebuilt
  in I47 from the v50 source and is behaviourally the active bot, but is not
  the original artifact, so its SHA differs from earlier records.
- Put a candidate zip in the root only while gating it; `gio trash` it if
  rejected. Do not keep failed zips.
- Use the official `fcode` CLI only. Never scrape the site or touch
  browser/Discord credentials, and never put credentials in the repo.

## Measurement tooling, and one trap

`test_support/probes/probe_shooter_guard.py` is an instrumented copy of the bot
carrying the I47 counters; it is the template for this kind of work. It writes
counter dumps to the path in `$GOAL_OUT`.

**The trap:** all of a team's units run in several concurrent processes that
append to the same `$GOAL_OUT` file, so lines from different processes
interleave and any "sum the last line per segment" parse over-counts badly. In
I47 this inflated a total 33-fold and briefly looked like a real effect.
Trust ratios within a single run, verify anything surprising against game
length and outcome, and prefer one process or one file per game.

Other tools: `automation/fire_audit.py` (which paths actually execute),
`automation/bench_analysis.py`, `automation/loss_analysis.py`,
`automation/ladder_bench.py`, `automation/top_ten.py`,
`test_support/replay_report.py`.

## How to start

Read the files above, run `fcode status`, then tell me your falsifiable
hypothesis and how you intend to measure it **before** you edit anything. If
you conclude the honest answer is that no change earned promotion, say so and
ship nothing — that is a valid and expected outcome here, and it has happened
in each of the last several cycles.
