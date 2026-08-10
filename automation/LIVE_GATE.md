# The live gate — the only promotion protocol

**This is the authoritative testing flow.** It replaced every previous one at
I53. The retired machinery and the measurements that retired it are in
`old/toolchain_pre_i53/`.

A candidate is judged by playing **real opponents**, not by playing us.

## The protocol

1. **Wait for a ladder match to conclude.** That opens the widest gap before
   the next one — ladder matches were observed firing roughly every ten
   minutes.
2. **Record the authoritative version** (whatever is active now).
3. **Upload the candidate and activate it.**
4. **Issue 5 unrated challenges** against the frozen cohort. Unrated matches do
   not affect rating. Five is also exactly the platform's limit per ten
   minutes.
5. **Collect scores and replays.**
6. **Restore the authoritative version — unconditionally.**
7. **Compare.** If the candidate's game win rate against the cohort beats the
   authoritative version's on the same cohort, the candidate becomes the new
   authoritative version. Otherwise it is discarded.

Every future bot is judged exactly this way.

## Commands

```bash
# 1. Establish what the authoritative bot scores. Never switches anything.
python3.13 automation/live_gate.py --baseline

# 2. Judge a candidate.  Waits for a ladder boundary, activates, challenges,
#    restores.  Add --promote to activate it permanently if it wins.
python3.13 automation/live_gate.py candidate.zip --name relay-siege-<change>

# 3. If anything goes wrong, at any time:
python3.13 automation/live_gate.py --restore
python3.13 automation/live_gate.py --collect   # finish an interrupted run
```

State lives in `analysis_data/live_gate/`:

- `cohort.json` — the frozen five opponents. **Do not regenerate it casually**;
  a candidate and its baseline must face the same bots or the comparison is
  meaningless.
- `record.json` — the authoritative bot's record and every candidate's.
- `state.json` — which version must be restored. `--restore` reads this.

Replays land in `real_matches/live_gate/`.

## The risk, and how it is bounded

Between steps 3 and 6 the **candidate is the active bot**, so any ladder match
the platform schedules in that window is played by it and counts for rating.
This cannot be reduced to zero without a platform feature that does not exist.
It is bounded by:

- starting immediately after a ladder match concludes;
- a hard `ACTIVE_DEADLINE_SECONDS` ceiling (480s) regardless of match state;
- restoring in a `finally` block, an `atexit` hook, and SIGINT/SIGTERM
  handlers;
- `--restore`, which force-reverts from `state.json` at any time.

If a run is killed in a way that defeats all of those, **check
`fcode status` and run `--restore`.**

## What still runs before a candidate reaches the gate

The gate costs real match capacity and real ladder exposure, so a candidate
earns its way there:

```bash
python3.13 -m py_compile submission/main.py
python3.13 automation/fire_audit.py       # does the changed path execute at all?
python3.13 automation/local_ab.py <cand>.py <base>.py --seeds 101 202 --tle 10
```

These are **safety checks only** — crash-freedom, TLE safety at the server's
turn limit, and whether the code path fires. A local win rate is not evidence
of strength and must never be reported as though it were. Four candidates in
I48–I52 were caught by `fire_audit` as paths that never fired; that check is
worth more than every local A/B combined.

## `fire_audit` numbers are NOT reproducible — read only fires/never-fires

Measured at I62. The **same** v57 source, the same eight maps and the same two
seeds, run twice:

| | run 1 | run 2 |
|---|---|---|
| `_choose_builder_goal` calls | 753 | 680 |
| `_core_medic_goal` fires | 596 (79.2%) | 269 (39.6%) |
| `_ore_approach_goal` | 133 | 353 |

The bot bails out of its own decision chain at `get_cpu_time_elapsed() > 7600`.
Instrumentation competes for that same budget, so machine load decides how many
units reach the lower branches. This is the identical defect
`old/toolchain_pre_i53/README.md` already records for in-bot probes ("88, 77,
28 and 0 for the same quantity on the same code") — `fire_audit` is an in-bot
probe and was never exempt.

**Therefore:**

- Use it for exactly one thing: **does this path ever fire, or never?** That
  verdict was stable across runs where every count was not.
- **Never compare counts between two invocations**, and never quote a ratio of
  them as evidence. At I60 a candidate was reported as "the strongest positive
  control this project has produced" on a 596→0 count comparison across
  separate runs. It went on to lose 8–42 against 11–39 on real games.
- A path that never fires locally is **not** thereby refuted. The local
  opponents do not reproduce the ranked siege, so a lane-repair path can be
  dead locally and load-bearing in a real game. Absence of local firing is
  absence of local evidence, not evidence of absence.

## The authoritative side comes from history

A candidate run measures **only the candidate**. The authoritative side is read
from the pooled record for that cohort, accumulated over every time it has been
measured. That halves the match cost of a candidate and roughly doubles the
iteration rate.

The stored baseline is re-measured automatically when:

- **an opponent submitted a new bot** — the check compares each cohort team's
  current submission version against the versions recorded with the baseline.
  Comparing *who occupies a rank* is useless: the ladder reshuffles every few
  minutes and that check never passes. What actually invalidates a record is
  the opponent changing;
- the pool holds fewer than `MIN_BASELINE_GAMES` (25) for the active version;
- the active version itself changed.

Version lookups use `fcode match list --team <id> --limit 1`, a free listing
call that creates no matches.

## A full evaluation is two slices

One five-opponent cohort is not enough. Measured at I54: v49 scores 7-18
against ranks 9-13 and **five of those seven wins are a single opponent**;
against the other four it is 2-20. Three structurally different candidates each
converted two 0-5 sweeps into wins and gave that one matchup back, and all
three read as ties. A cohort where one opponent supplies 71% of the baseline's
score cannot separate "broadly better" from "worse at one matchup".

Run both slices — ten opponents, fifty games:

```bash
python3.13 automation/live_gate.py --baseline --ranks 9-18 --slice 0
python3.13 automation/live_gate.py --baseline --ranks 9-18 --slice 1
python3.13 automation/live_gate.py candidate.zip --ranks 9-18 --slice 0 --name <change>
python3.13 automation/live_gate.py candidate.zip --ranks 9-18 --slice 1 --name <change>
```

Cohorts and authoritative records are keyed per slice and never overwrite each
other. Promote on the combined margin, not on one slice.

## Reading the result

The comparison is a game win rate over 25 games (5 matches × 5 games) against
the same five opponents. That is a small sample, so:

- **Treat anything inside about ±4 games as a tie.** The first run through this
  gate measured it: candidate and authoritative both finished 7–18, while the
  per-opponent scores swung −4 (0033: 5–0 → 1–4) and +3 (Big O: 1–4 → 4–1).
  The five games inside a match are the same two bots on different maps, so
  they are strongly correlated — **the effective sample is closer to five than
  twenty-five.**
- **Re-run a promising candidate before promoting it.** Two independent runs
  agreeing beats one larger-looking margin.
- **Report the margin, not just the verdict.** 13–12 and 20–5 are both
  "better" and mean very different things.
- **Re-baseline periodically.** The cohort's own bots change as those teams
  submit new versions, so yesterday's authoritative record is stale evidence.
