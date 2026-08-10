# Retired testing toolchain (pre-I53)

Everything here was the project's promotion machinery until **I53**, when the
owner replaced the whole flow with `automation/live_gate.py` — judging a
candidate against real players between ladder matches.

Nothing here is wrong as code. It is retired because of what it measured.

## Why it was retired

Local instruments judged strength wrong, repeatedly and in the same direction.
Across I48–I52, **seven candidates** were built and every one of them was "not
worse" on every local measure available. The two that went on to a remote gate
came back:

| candidate | local verdict | remote gate |
|---|---|---|
| I47 counter-election fix | 45–45 (50.0%) mirror | **10–15** |
| I52 Warden press release | 50–50 referee, identical Core HP | **11–14** |

Two independent changes, both argued from real replay evidence, both locally
neutral, both behind on real games. That is a systematic bias, not noise.

The deeper problem is coverage. I52 established that the mechanism the project
most needed to test is **unreachable locally**: against every creep in this
repository, `_try_offensive_platform` is never called and
`_knows_enemy_economy` is called but never fires, so the entire `PHASE_HOLD`
offence release cannot execute in a local game. Against the besieger, v50
already plants 18.72 turrets a game versus 8.29 in real ranked games, because a
permanent Core threat routes every purchase through the `_turret_emergency`
bypass. No amount of tuning a local opponent fixes that.

## What each file was

| File | What it did | Why it is here |
|---|---|---|
| `version_gate.py` | The 25-game paired remote gate: candidate vs the downloaded active baseline, both seats, ten maps, exact binomial p < 0.10. | Superseded by `live_gate.py`. It needed 17 of 25 wins, so it rejected nearly every realistic improvement, and it compared against *ourselves* rather than the ladder. |
| `siege_profile.py` | The Core-defence referee. Scored a bot's Core survival under siege and compared a creep's siege against the measured ranked profile. | Genuinely worked — it separated a defence ablation at t = 3.09 where the older creeps could not — but only for Core defence, which I50 showed is not the failing stage. |
| `make_besieger.py` | Generated `probes/besieger.py`: v50's economy plus a siege crew. The only local opponent that could referee Core defence. | Its siege is faithful; its phase and threat dynamics are not, which is what made the offence paths unreachable. |
| `make_ablations.py` | Generated defence-ablated copies of the bot — the positive controls that proved an opponent could see a defence change at all. | The method is sound and worth reusing if a local instrument is ever rebuilt: always validate a new opponent against an ablation before trusting it. |
| `probes/besieger.py` | The generated referee opponent. | — |
| `probes/ablate_counter.py` | v50 with `_try_active_shooter_response` disabled. | — |
| `probes/ablate_defence.py` | v50 with all reactive Core defence disabled. | — |
| `analysis_data/version_gate_warden_press/` | The final run of the old gate: 11–14. | The measurement that closed this era. |

## What survived, and in what role

These stayed in `automation/`, demoted to safety and analysis only. **None of
them is a promotion signal any more:**

- `local_ab.py` — crash-freedom and TLE safety at `--tle 10`. Never strength.
- `fire_audit.py` — does a code path actually execute? Still required before
  any candidate is gated; a path that never fires cannot be judged by anything.
- `counter_chain.py`, `loss_analysis.py`, `bench_analysis.py` — replay-derived
  analysis of real games. Uninstrumented, so still trustworthy.
- `top_ten.py` — benchmarks the *active* submission against a frozen ranked
  cohort. Still the right way to measure where the bot stands.

## Two lessons worth carrying forward

1. **Do not trust in-bot instrumentation.** Counters compiled into the bot
   compete with it for the same CPU budget and trip its own
   `get_cpu_time_elapsed` guards. Three variants of one probe returned 88, 77,
   28 and 0 for the same quantity on the same code. Prefer replays.
2. **Validate any instrument with an ablation before trusting it.** Deleting
   the code a harness is supposed to judge must move its number. If it does
   not, the harness is blind — and `rusher.py` and `waller.py` were blind for
   several versions without anyone noticing.
