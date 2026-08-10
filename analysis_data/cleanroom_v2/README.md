# Clean-room rebuild, cycle 2

Context: the user was asked whether to lift the `old/submission_v26_main.py`
no-read restriction after it was found to be **byte-identical** to our own
baseline (SHA-256 `4c2bf087…`, also `submission/main.py` at commit `414fe0b`
and the `main.py` inside `florent_relay_siege_bot.zip`). The user chose to
**keep the clean-room restriction**, so this cycle rebuilt from measured engine
behaviour only, using the archive purely as a black-box `fcode run` opponent.

## What replaced what

`local_vision_rejected.py` is the previously uncommitted working-tree candidate.
Measured against the baseline over 60 paired games (15 maps x 2 seeds x both
seats, `automation/local_ab.py`):

| Candidate | W-L | Our titanium | Opponent | Margin | Our buildings |
| --- | --- | --- | --- | --- | --- |
| `local_vision_rejected.py` | 6-54 | 743 | 3274 | -2531 | 15.7 |
| new trunk bot (`net`) | 2-58 | 2000 | 3152 | -1152 | 28.7 |

The economy engine is a large, real improvement — 2.7x the titanium and nearly
double the structures — built on the mechanics in `../../test_support/ENGINE_FACTS.md`:
short merged supply trunks chosen by greedy nearest-attachment to the existing
network (the standard Steiner-tree heuristic), a small builder crew because
every unit inflates all costs by 20% of base, and no wasted turns because a
builder may move *or* act, never both.

Against an inert opponent the ramp beats the baseline outright — 23 harvesters
by turn 100 against its 14, and 21 820 titanium over a full game against 2 520.

**It still loses.** Win count did not improve and is arguably worse (6-54 vs
2-58 is not significant at 60 games, p ≈ 0.14, but it is certainly not better).

## Why it loses: infrastructure attrition, not the core rush

Replay accounting of one representative game (`eider`, seed 101):

| | Placed | Destroyed | Final |
| --- | --- | --- | --- |
| Us: harvesters | 14 | **8** | 6 |
| Us: conveyors | 31 | 9 | 22 |
| Baseline: harvesters | 14 | **1** | 13 |
| Baseline: conveyors | 48 | 6 | 42 |

The baseline also fielded 4 gunners and 5 sentinels; we fielded none. It builds
the same number of harvesters we do and simply keeps them.

The same split shows in 50 official top-ten replays: winning sides keep 86-88%
of their harvesters and conveyors, losing sides keep 48-49%.

## Defence experiments — all measured worse, do not repeat blind

Each was A/B tested alone against the baseline over the same 60 paired games,
on top of the `net` economy build (control: **W2, margin -1152, 2000 titanium**).

| Variant | W-L | Our titanium | Margin | Verdict |
| --- | --- | --- | --- | --- |
| `net` (control, no defence) | 2-58 | 2000 | -1152 | best |
| `apron` — barrier ring on the core's 12 tiles | 2-58 | 1577 | -2543 | worse |
| `battery` — rotating gunners on the ring | 0-60 | 986 | -1682 | much worse |
| `bat_apron` | 0-60 | 1188 | -1076 | worse |
| `bat_warden` — plus a builder holding the shell | 1-59 | 765 | -1241 | worse |
| `net_patrol` — walk home to re-see raided belt | 2-58 | 1854 | -1751 | worse |
| `net_home` — one builder garrisons permanently | 0-60 | 815 | -1092 | much worse |
| `meta_all` — all of it, tuned to the top-ten timings | 1-59 | 684 | -1172 | worse |
| `net_apron` (meta timings) | 2-58 | 1706 | -1748 | worse |
| `net_gun` (meta timings) | 0-60 | 744 | -1194 | much worse |

Two mechanisms explain the pattern:

1. **Turrets are units**, so each one raises the price of every future conveyor
   and harvester by 20% of base. A four-gunner battery roughly halved our
   titanium, and the guns did not save the core.
2. **Fortification alone does not hold.** The barrier ring is built and then
   punched through at one point faster than a builder can re-wall it; the
   attacker only has to open one lane. This matches the standard Screeps
   result that active defence beats walls, and the observed meta, where winners
   pair 13 barriers with 11 gunners rather than choosing one.

The top-ten meta (50 official replays) is barriers from turn ~33 and gunners
from turn ~29, sustained by replacement all game. Reproducing those *timings*
was not enough — what is missing is the micro that makes turrets survive and
trade, which is where the remaining gap almost certainly lies.

## What is worth keeping

- `../../test_support/ENGINE_FACTS.md` and `test_support/probes/` — the measured mechanics.
- `automation/local_ab.py` — parallel paired both-seat A/B harness, 60 games in
  ~25 s on 16 cores. Every number above came from it.
- The economy engine itself, if the attrition problem is ever solved.

## Recommendation

Do not submit this candidate; it would fail the 25-game gate outright. The
three clean-room attempts to date (Railguard 1-24, local-vision 6-54, this one
2-58) all lost decisively to a baseline that is itself only ladder rank ~28,
which is evidence about the approach rather than about any one implementation.
