# Candidate bots

Bots kept because they measured **better than v26** locally but had not yet
earned a submission. Each entry records the exact measurement that justifies
keeping it, so a later agent can pick up the strongest base rather than
re-deriving it.

All numbers come from `automation/local_ab.py` against
`old/submission_v26_main.py`, playing every map from both seats so map and seat
bias cancel. `p` is a two-sided exact binomial test against 50%.

| File | Change | vs v26 | p | Notes |
| --- | --- | --- | --- | --- |
| `v27_ammo_depth.py` | ammunition target 36→240, HOLD 12→80, per-turn cap 32→160 | **170–130 (56.7%)** | **0.024** | 300 paired games over two independent seed sets. Currently `submission/main.py`. |
| `v18_main.py` | historical v18 submission | 32–58 (36%) | 0.008 | **worse** than v26; kept only as a regression reference |

## Why the ammunition change works

A gunner shot costs 4 titanium and a sentinel shot 10, so v26's 36-round buffer
was about nine shots for the entire team and ran dry mid-exchange. Sweeping the
target gave a clean single peak — 72:44%, 140:50%, **240:58%**, 400:54%,
700:49% — and beyond the peak the stockpile just strands titanium.

Measured over five maps, ammunition depth does not mainly buy damage; it buys
*survival*, which is the retention problem `IMPROVEMENT_ANALYSIS.md` identifies:

| | ammo 240 | v26 stock |
| --- | --- | --- |
| turret fires per game (median) | 262 | 202 |
| **gunner retention** | **56%** | 35% |
| harvester retention | 53% | 48% |
| gunners placed (5 games) | 85 | 110 |

A turret that can shoot back lives longer, so fewer are needed and the economy
behind them survives.

## Rejected directions (do not retry blind)

Measured against v26 over 90–150 paired games each:

| Change | Result |
| --- | --- |
| Builder schedule 8→12 (`w_fast`) | 36–54 (40%), p=0.073 |
| Builder schedule 7→13 (`w_faster`) | 30–60 (33%), p=0.002 |
| Builder schedule 5→8 (`w_slow`) | 77–73 (51%), p=0.81 — noise |
| Always take the shortest route, allowing trunk merges (`merge_short`) | 42–48 (47%), p=0.60 |
| Ammunition target 36→72 | 40–50 (44%) |
| Ammunition target 36→140 | 45–45 (50%) |

See `IMPROVEMENT_ANALYSIS.md` for what the 250-game ranked benchmark says is
actually wrong, and `analysis_data/cleanroom_v2/README.md` for the defence
experiments that failed on the clean-room bot.
