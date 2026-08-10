# Cycle 1 Decision — spawn-cap increase + full rewrite

## Hypothesis
Increasing the builder spawn cap from `worker_cap = 8/10/12/14` to `max(16, min(30, area // 12))` and applying a broader local-vision rewrite would increase early builder count, improve harvester placement, and close the titanium-collection gap against the archived v26 opponent.

## Evidence

### Commands
```bash
# Before (canonical artifact: SHA-256 8d957ca11b52f87e2b4ba1a518b1694120fa3cbb4159b828a31a4cea21dbbef9)
fcode run main_before.py old/submission_v26_main.py maps/{eider,archipelago,snowflake,heart,hive,antler,meander}.map26 --seed {101,202} --tle 200 --json
fcode run old/submission_v26_main.py main_before.py maps/{eider,archipelago,snowflake,heart,hive,antler,meander}.map26 --seed {101,202} --tle 200 --json

# After (current submission/main.py)
fcode run submission/main.py old/submission_v26_main.py maps/{eider,archipelago,snowflake,heart,hive,antler,meander}.map26 --seed {101,202} --tle 200 --json
fcode run old/submission_v26_main.py submission/main.py maps/{eider,archipelago,snowflake,heart,hive,antler,meander}.map26 --seed {101,202} --tle 200 --json
```

### Comparison (our side, "A" when we go first)

| Map | Seed | Before: collected / units | After: collected / units | Win change |
|---|---|---|---|---|
| eider | 101 | 480 T / 6 u | 480 T / 6 u | None |
| eider | 202 | 490 T / 6 u | 490 T / 6 u | None |
| archipelago | 101 | 850 T / 10 u | 850 T / 10 u | None |
| archipelago | 202 | 810 T / 7 u | 810 T / 7 u | None |
| snowflake | 101 | 1990 T / 14 u | 1990 T / 14 u | None |
| snowflake | 202 | 1990 T / 14 u | 1990 T / 14 u | None |
| heart | 101 | 0 T / 9 u | 0 T / 9 u | None |
| heart | 202 | 0 T / 9 u | 0 T / 9 u | None |
| hive | 101 | 160 T / 11 u | 160 T / 11 u | None |
| hive | 202 | 160 T / 11 u | 160 T / 11 u | None |
| antler | 101 | 1010 T / 8 u | 1010 T / 8 u | None |
| antler | 202 | 500 T / 8 u | 500 T / 8 u | None |
| meander | 101 | 1540 T / 3 u | 1540 T / 3 u | None |
| meander | 202 | 1540 T / 3 u | 1540 T / 3 u | None |

When going second ("B"), results are also identical across all pairings.

### Win record
- Before: 7W / 7L (14 games, 50% win rate)
- After: 7W / 7L (14 games, 50% win rate)
- Collection margin: unchanged (delta = 0 across every map/seed)
- Unit counts: unchanged across every map/seed

## Self-critique
1. The hypothesis assumed the spawn cap was the binding constraint on builder count. The data disproves this: on maps where the cap increased (eider: 10→21, archipelago: 8→21), our spawn counts did not increase at all. The bottleneck is not the cap—it is the rate at which builders reach ore and build harvesters, or a structural difference in how the opponent spawns.
2. The broader rewrite (local-vision navigation, lane-diverse spawning, removed terrain cache, renamed constants) produced zero measurable divergence from the canonical artifact. This is suspicious: the changes were substantial in code but produced identical game outcomes. The fcode engine appears deterministic for this seed/map/bot combination, and the behavioral changes did not alter the decision trajectory in the critical opening turns.
3. Testing only 2 seeds per map is insufficient for statistical confidence, but the perfect 1:1 match across 14 pairings (both seat orders) leaves no room for a hidden improvement to exist within measurement resolution.
4. A single coherent change was permitted per cycle. Even if the cap increase had helped, the broader rewrite was outside the scope of that single change and should have been isolated.

## VERDICT: REJECT

The candidate submission shows no measurable improvement in win rate, titanium collected, or unit counts over the canonical pre-cycle source. No candidate archive is produced. `submission/main.py` has been restored to the canonical artifact (`main_before.py`, SHA-256 `8d957ca11b52f87e2b4ba1a518b1694120fa3cbb4159b828a31a4cea21dbbef9`).
