# Florent Code League bot handoff

This repository is a Python bot project for the Florent Code League Relay
Siege arena.  The objective is not merely a valid bot: improve the active bot
until it reliably beats top-ranked teams, using only reproducible Fcode games
and replay evidence.

## Instruction register — read and update this first

`INSTRUCTIONS.md` is the authoritative record of every instruction the project
owner has given. **It must be updated the moment a new instruction arrives,
before starting the work**, and each entry must be carried until the behaviour
is verified present in the shipped bot.

- An entry may only be marked `DONE` when the behaviour is confirmed in
  `submission/main.py` **and** confirmed to execute at runtime by
  `automation/fire_audit.py`. Compiling is not evidence, and neither is a code
  path that is called but whose guard can never be satisfied — that exact defect
  cost this project a whole version.
- **Never close an instruction because a local A/B measured it worse.** Games
  against our own previous versions cannot judge strength: they do not wall, do
  not rush, and do not scale their unit count, so they cannot show the value of
  countering any of those. See `IMPROVEMENT_ANALYSIS.md` §7. Local games are
  evidence of three things only — crash-freedom, TLE safety, and whether a code
  path fires. Strength is decided by ranked games and `automation/ladder_report.py`.
- If an instruction is impossible as stated, mark it `CHANGED` and record the
  engine fact that makes it so, plus what was done instead. Do not silently
  substitute your own judgement.

## Safety and scope

- Use the official `fcode` CLI for maps, matches, submissions, ladder data,
  and authentication. Do not scrape the website or access browser/Discord
  credentials.
- The former clean-room restriction on `old/submission_v26_main.py` was
  **lifted by the user on 2026-08-07**, when they asked for v26 to become the
  working base and to be improved directly. That file is byte-identical to
  `submission/main.py` at commit `414fe0b` and to the `main.py` inside
  `florent_relay_siege_bot.zip` (SHA-256 `4c2bf087…`). It is now an ordinary
  reference and a black-box opponent for `automation/local_ab.py`.
- Keep the active submission archive `florent_relay_siege_bot.zip` unchanged;
  it is the authoritative direct-comparison baseline. Preserve the previous
  submitted archives too.
- Do not upload or activate a candidate simply because it wins a few local
  games. Use the exact remote gate below first.
- Do not keep failed or intermediate zip files. Put a candidate zip in the
  project root only while it is being gated, then remove it recoverably with
  `gio trash <candidate>.zip` if it is rejected.
- The local Git metadata is in `.local-git`, not `.git`. Always use:

  ```bash
  git --git-dir=.local-git --work-tree=. <command>
  ```

## Current layout

| Path | Purpose |
| --- | --- |
| `submission/main.py` | Current clean-room candidate source. Standard library plus `fcode` only. |
| `submission/README.md` | Submission description, packaged with `main.py`. |
| `old/submission_v26_main.py` | Archived black-box-only former source. |
| `florent_relay_siege_bot.zip` | Current authoritative submitted baseline. |
| `maps/*.map26` | Official pool, refreshed with `fcode maps sync`. |
| `real_matches/` | Downloaded official replays and gate replays. |
| `analysis_data/` | Compact decoded replay reports and cohort summaries. |
| `test_support/replay_report.py` | Dependency-free replay decoder/reporter. |
| `test_support/probes/` | One-shot diagnostic bots that measure engine behaviour. Not submission code. |
| `test_support/ENGINE_FACTS.md` | Measured engine mechanics, each naming the probe that proves it. |
| `IMPROVEMENT_ANALYSIS.md` | 250-game analysis of v26 against ranked teams, the prioritised change list, and every attempt's measured result. |
| `old/candidates/` | Bots that beat v26 but have not yet earned a submission, each with its measurement. |
| `analysis_data/bench_v26_p*/` | Fresh v26 benchmark against ranks 1-9 (50 games). |
| `analysis_data/cleanroom_v2/` | Abandoned clean-room cycle: rejected candidates and defence experiments. |
| `automation/ladder_bench.py` | Multi-pass top-N cohort driver; paces the five-per-ten-minutes limit. |
| `automation/bench_analysis.py` | Per-game cohort analysis: economy curves, build order, attrition, retention, fires, placement distance. |
| `automation/local_ab.py` | Parallel paired both-seat local A/B harness. 60 games in ~25s on 16 cores. |
| `automation/counter_chain.py` | **Replay-derived turret audit.** Tracks every turret from placement to removal with its shots, split into home defence and siege. Uninstrumented, so it is trustworthy where in-bot probes are not. |
| `analysis_data/match_sides.json` | Match id to the seat we played, from `fcode match list --mine`. Required by `counter_chain.py`. |
| `automation/live_gate.py` | **The only promotion gate.** Activates a candidate between ladder matches, plays five unrated challenges against a frozen cohort, restores the authoritative version, and compares. See `automation/LIVE_GATE.md`. |
| `old/toolchain_pre_i53/` | Every retired testing flow — the paired remote gate, the local referee, the generated creeps and ablations — with the measurements that retired them. |
| `automation/top_ten.py` | Frozen-ladder active-submission ranker cohort runner. |
| `automation/pull_matches.py` | Idempotent two-hour replay/map synchronizer. |
| `automation/ranker_profile.py` | Replay behavior profiling helper. |
| `automation/local_model_review.py` | Local llama.cpp advisory reviewer; never edits or submits code. |
| `automation/qwen_takeover.py` | Launches the locally loaded Qwen through OpenCode as the autonomous evidence-driven implementation and review agent. It never permits submission/upload. |

## Engine facts used by the bot

**`test_support/ENGINE_FACTS.md` is the authoritative, measured version of
this section**, with the probe that proves each claim in `test_support/probes/`.
Re-run those probes after any engine update. The essentials:

- **Costs scale with living unit count**: `scale% = 100 + 20 * (units - 1)`,
  and every cost is `base * scale%`. Builders, turrets, launchers and the core
  are units; conveyors, splitters, harvesters and barriers are not. One extra
  builder makes every future structure 20% of base dearer for the rest of the
  game. Base costs: conveyor 3, splitter 6, barrier 3, harvester 20, gunner 20,
  launcher 20, sentinel 30, builder 30.
- **A unit may move or act in a round, never both.** Both cooldowns clear by
  the next round, so a builder acts every round but only once. Travel is the
  dominant economic cost; a spur of length *m* costs about `3m + 2` rounds.
- **A harvester earns nothing until a complete conveyor path reaches the core.**
  A connected one is worth exactly +2.5 titanium/round, equal to the entire
  passive income. Conveyors accept input from any side and output only along
  their facing, so harvesters merge onto one trunk with no loss — two measured
  7.5/round together. Splitters are not needed for merging.
- Builders move cardinally and may build only on an orthogonally adjacent tile.
- **The core is a 2x2 building** whose `get_position()` is the north-west
  corner, wrapped by exactly 12 spawnable ring tiles. Builders can traverse
  allied conveyors but never the core, so the belt tile feeding it must be
  built from the side. Getting this wrong silently zeroes the whole economy.
- The team store is delayed by one round and concurrent increments can lose
  updates. Treat it as a hint, never an authoritative count. Give each builder
  its own slot rather than sharing a counter.
- `get_tile_env` is vision-limited. Do not build a global terrain cache or
  global planner from it: it raises `Position out of vision range`. Accumulate
  a per-entity memory of tiles actually seen and plan over that.
- **Turret lines**: gunner 3 tiles along its facing, sentinel 5. Any building
  or builder blocks the line; walls block but cannot be targeted. **A gunner
  can rotate and has `get_gunner_target()`; a sentinel can do neither** — its
  facing is fixed at build time, which is why strong opponents walk a builder
  to the core and plant sentinels adjacent to it, aimed inward.
- **Builder attacks damage buildings only**, so builders cannot kill an enemy
  turret. Removing enemy turrets needs turrets of our own.
- Guns require shared ammunition; check an exact line with `can_fire_from`
  before building one. Converting titanium to ammo with no turret alive to
  fire it is pure waste — a measured cause of one dead candidate.
- Bot `print()` to stdout is swallowed; `sys.stderr` and file writes both work.
  That is the debugging channel (`test_support/probes/probe_telemetry.py`).

## Current strategy

`submission/main.py` is **v50**, behaviourally the active server bot **v49**
(`relay-siege-growth-budget`). `INSTRUCTIONS.md` is authoritative for anything
below; read **I45-I48** before planning work.

### The diagnosis

**93% of our losses are our Core being destroyed, at a median turn of 230.** We
are not out-grown; we are killed, and the low titanium in a lost game is a
symptom of the game ending early. Across v40/v46/v49 our economy rose
monotonically (1949, 2189, 2385 mean titanium) while wins went 10, 9, 8.

The enemy plants ~14.8 Gunners a game, 7.89 within chebyshev 4 of our Core,
with the first turret inside 8 tiles by median turn 17 in 99 of 100 games. We
field 8.5. We are losing a turret siege on our own Core.

**I50 corrected what that means.** A replay audit of 175 ranked games
(`automation/counter_chain.py`) shows the defence itself is healthy: we plant
**6.87 home turrets a game against their 2.93**, ours live a median **96 turns
against their 49**, and **88.9% of ours fire**, averaging 14.5 shots. Neither
acquisition nor retention is failing. The asymmetry is siege --
**11.35 turrets at our Core against our 1.16 at theirs, roughly 10:1** -- and
the shortfall is total turret output, not defensive affordability.

### Closed directions — do not re-litigate without new causal evidence

* **Defensive acquisition, as a direction.** I47 closed affordability by
  reallocation; I49 tested an unleakable reserve and measured it neutral
  (-7.1 +- 14.8 Core HP over 90 paired referee games). I50 then showed on
  uninstrumented replays that **the defence was never the failing stage** --
  we out-build, out-live and out-shoot the teams beating us at our own Core.
  Three cycles were aimed at the healthiest part of the machine. I48's
  contrary affordability figure was retracted in I49: in-bot counter probes
  compete with the bot for its own CPU budget and were not reproducible.
* **`_may_build_turret` as the blocker.** One refusal in 288.
* **Barrier screens around the Core** (I46, four variants) and a **reactive
  Barrier on the live ray** (I48). The reactive version is affordable — 53.5
  titanium held against a Barrier at 8.5 — but the elected responder is never
  standing beside the ray, and 82% of the live rays reaching that fallback are
  Sentinels, whose ray pierces buildings.
* **Offence and lane-cutting.** Everything since v40 measured worse; all of it
  spends Builder turns. We have never lost a game on points.

### Judging a change — retired local instruments

The local referee built in I48 (`siege_profile.py` + a generated besieger) is
retired to `old/toolchain_pre_i53/`. It was a real instrument — it separated a
defence ablation at t = 3.09 where the older creeps could not — but it could
only see Core defence, and I50 showed that is not the failing stage. I52 then
found the mechanism that mattered was unreachable locally at all:
`_try_offensive_platform` is never called and `_knows_enemy_economy` never
fires against any creep we own.

Two lessons are worth keeping from that work:

1. **Do not trust in-bot instrumentation.** Counters compiled into the bot
   compete for its CPU budget and trip its own `get_cpu_time_elapsed` guards.
   Three variants of one probe returned 88, 77, 28 and 0 for the same quantity
   on the same code. Prefer replay-derived evidence
   (`automation/counter_chain.py`).
2. **Validate any instrument with an ablation.** Deleting the code a harness is
   meant to judge must move its number. `rusher.py` and `waller.py` were blind
   for several versions because nobody checked.

### Abandoned: the clean-room rebuild

Three clean-room rewrites each lost decisively to v26 (Railguard 1–24,
local-vision 6–54, Trunk 2–58), the last despite a genuinely better economy
engine (23 harvesters by turn 100 against v26's 14 in isolation). The bot is
archived at `old/trunk_cleanroom_main.py` and at commit `d8531d5`; the eleven
defence configurations it tried, all of which measured worse than no defence,
are in `analysis_data/cleanroom_v2/README.md`.

The first autonomous Qwen cycle is recorded in
`analysis_data/qwen_takeover/cycle_01_20260807T142617Z/decision.md`. It tested
an increased builder-cap formula against the exact pre-cycle source on seven
official maps, two seeds, and both seats (28 games per version). Every
measured result—wins, titanium, units, and turns—was identical, so Qwen
restored the pre-cycle source and issued `VERDICT: REJECT`. Do not retry that
cap-only change without new causal evidence. The primary and resumed OpenCode
transcripts are retained in that directory for audit; no candidate zip was
created or submitted.

## Fast checks

From the project root:

```bash
fcode status
fcode maps sync
python3.13 -m py_compile submission/main.py
fcode run submission/main.py submission/main.py maps/eider.map26 --seed 101 --tle 10 --json
python3.13 test_support/replay_report.py replay.replay26 --json
```

For a black-box local comparison, never inspect the archived source:

```bash
fcode run submission/main.py old/submission_v26_main.py maps/eider.map26 --seed 101 --tle 10 --json
fcode run old/submission_v26_main.py submission/main.py maps/eider.map26 --seed 101 --tle 10 --json
```

Use multiple official maps, both seats, and several fixed seeds before spending
remote match capacity. A local result is a diagnostic only, not promotion
evidence.

## Replay analysis

Decode any replay with:

```bash
python3.13 test_support/replay_report.py path/to/game.replay26 --json
```

Compare, per side and map:

- first harvester/conveyor/gunner turn;
- placements and final counts for builders, harvesters, conveyors, gunners,
  sentinels, and barriers;
- titanium collected, turret fires, core-hit/turn outcomes;
- loss concentration by map geometry and seat.

Do not infer construction timing from one replay alone: replay placement events
can include entities becoming visible later. Cohort means and direct paired
games are more reliable.

## Packaging and promotion protocol

**The only promotion protocol is `automation/live_gate.py`.** Read
`automation/LIVE_GATE.md` before using it. Every previous flow — the 25-game
paired `version_gate.py`, the local A/B harnesses, the Core-defence referee —
was retired at I53 and lives in `old/toolchain_pre_i53/`, with the
measurements that retired it.

A candidate is judged by playing **real opponents**, not by playing us:

1. Wait for a ladder match to conclude, opening the widest gap before the next.
2. Record the authoritative (currently active) version.
3. Upload the candidate and activate it.
4. Issue five unrated challenges against the frozen cohort. Unrated matches do
   not affect rating, and five is the platform's ten-minute limit.
5. Collect scores and replays.
6. Restore the authoritative version, unconditionally.
7. If the candidate's game win rate beats the authoritative version's on the
   same cohort, it becomes the new authoritative version.

```bash
python3.13 automation/live_gate.py --baseline                  # score the active bot
python3.13 automation/live_gate.py candidate.zip --name relay-siege-<change>
python3.13 automation/live_gate.py --restore                   # emergency revert
```

Build the candidate archive with exactly the two submission files:

```bash
test ! -e candidate.zip
zip -j candidate.zip submission/main.py submission/README.md
```

**The exposure this carries:** between activation and restore, a ladder match
the platform schedules is played by the candidate and counts for rating. It is
bounded by starting straight after a ladder match, a hard 480-second ceiling,
restore in a `finally` block plus `atexit` plus signal handlers, and
`--restore`. **If a run is interrupted, check `fcode status` and run
`--restore`.**

### What a candidate must clear before it reaches the gate

The gate costs match capacity and real ladder exposure, so these run first —
and they are **safety checks only, never strength evidence**:

```bash
python3.13 -m py_compile submission/main.py
python3.13 automation/fire_audit.py       # does the changed path actually execute?
python3.13 automation/local_ab.py <cand>.py <base>.py --seeds 101 202 --tle 10
```

`fire_audit` is the valuable one: four candidates in I48–I52 were code paths
that never fired, and it caught all four. A local win rate must never be
reported as though it measured strength — that error cost this project seven
candidates and two failed gates.

## Two-hour data refresh

Read `automation/README.md` for the full setup. The idempotent manual command
is:

```bash
python3.13 automation/pull_matches.py
```

It syncs official maps and downloads/decodes only new completed matches. The
README includes the recommended systemd user timer that runs it about every
two hours. Never place Fcode credentials in this repository.

## Local Qwen takeover loop

The configured local Qwen model is the principal improvement agent. The
project's `opencode` configuration points `local/qwen35b` at the currently
running llama.cpp server; `automation/qwen_takeover.py` verifies that a Qwen
model is actually loaded before invoking OpenCode. Do not silently substitute
a different model for a writing pass.

The Qwen agent is responsible for reading the real replay/map evidence,
forming and criticizing a falsifiable hypothesis, choosing the implementation,
editing `submission/main.py`, running Fcode checks, and producing a candidate
zip only when it judges the recorded evidence supportive. It may make at most
one coherent strategy change per cycle. Its operational constraints are hard:

- use the official `maps/` and `real_matches/` data; never invent benchmark
  maps or infer rival source code;
- never read the archived source, including indirectly through shell commands;
- never run `fcode submit`, activate/upload a bot, or invoke a gate option
  that submits. Packaging is allowed; submission is not;
- record its evidence, decision, commands/tests, and package name in the
  cycle artifact directory so the next pass can criticize the prior pass;
- retain a change only after `py_compile` and both-seat official-map tests.

The small controller around Qwen is deliberately mechanical: it checks model
availability, provides an isolated artifact directory, records the transcript,
and enforces the no-submission boundary. Before Qwen writes, it creates an
exact two-seat, two-seed official-map baseline cohort on antler, archipelago,
eider, heart, hive, meander, and snowflake. After Qwen finishes, it creates
the same cohort and records the direct delta. A separate Qwen verification
session receives those two reports, may retain or restore the primary Qwen
patch, and writes `critic.md`. Neither role is permitted to submit. This
mechanism does not choose the strategy or write a competing patch. A
human/agent must still inspect an output and run the remote 25-game gate before
any future upload.

## Working rules for the next agent

1. Start by reading this file, `test_support/ENGINE_FACTS.md`,
   `analysis_data/cleanroom_v2/README.md`, `automation/README.md`,
   `automation/TOP_TEN.md`, the latest `analysis_data/*/summary.json`, and
   `fcode status`.
2. Preserve unrelated user changes and inspect `git status` before edits.
3. Do not open the archived v26 source, nor its byte-identical copies in git
   history or the baseline zip. Use it only through `fcode run` or a gate.
4. Form a falsifiable strategic hypothesis from full replay cohorts, then
   **change exactly one thing and A/B it alone** with

   ```bash
   python3.13 automation/local_ab.py <candidate>.py <baseline>.py \
     --seeds 101 202 303 --jobs 14 --tle 0
   ```

   90 paired both-seat games take about two minutes, so there is no excuse for
   stacking several changes and guessing which one helped. Several plausible
   upgrades in this repo measured *worse*; only the harness told us. Always
   report how many games actually **differed**: maps where a change never fires
   return 3-3 with margin 0.0 and dilute the rate toward 50%.

   For a **Core-defence** change this harness is the wrong tool — see
   "Judging a Core-defence change locally" above and use
   `automation/siege_profile.py`, scored on Core survival rather than wins.

5. **Confirm the path actually runs** with `python3.13 automation/fire_audit.py
   --opponent test_support/probes/besieger.py`. A method that is called but
   never fires is the defect class that has cost this project the most, and two
   candidates in I48 died exactly there. The tool itself was silently broken
   until I48 (it instrumented zero methods and printed a clean bill of health);
   it now refuses to run rather than report a vacuous all-clear.
6. Verify a retained change still behaves identically at `--tle 10`, the
   server's turn limit, before packaging.
7. Update this file whenever paths, gates, bot architecture, Fcode limitations,
   or promotion rules change materially.
