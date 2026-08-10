# Generalisation benchmark protocol

This directory is deliberately separate from `submission/`.  It is a
repeatable way to decide whether a bot change is more adaptable, rather than
merely better at one opening, one opponent, or one side of a map.

The benchmark should use the generated maps in `../benchmark_maps/` together
with the real maps in `../real_maps/`.  Keep at least one map template from
each family permanently held out from tuning.  A candidate may be investigated
on the training maps, but it must not be changed in response to an individual
held-out replay.

## What to vary

Each family should have at least two independently generated layouts and,
where applicable, a transpose or a different legal symmetry.  A large board
is useful only when its topology changes a decision; adding empty floor does
not test generalisation.

| Family | Main adaptation being tested | Required variation |
| --- | --- | --- |
| `open_macro` | scalable scouting, ore ranking, worker cap | 30x30 and a non-square board |
| `multi_corridor` | choose/recover an income route without assuming a fixed lane | 2--4 unequal-but-fair gates |
| `chokepoint_weave` | dynamic path repair and traffic around walls | alternating wall islands, no single scripted path |
| `short_axis_contact` | early contact, Core safety, and no duplicate counter-build | 30x8 plus its 8x30 transpose |
| `artillery_geometry` | exact Gunner/Sentinel geometry and safe counter squares | several competing firing lanes with cover |
| `distributed_ore` | do not overcommit to a far or contested deposit | near, middle, and far symmetric ore clusters |
| `core_exit_pressure` | choose among constrained Core ingress/egress tiles | different clear exits around each 2x2 Core |
| `symmetry_breaker` | rely on the declared rotational/horizontal/vertical symmetry correctly | all three legal symmetry modes |
| `fog_replan` | react to newly observed terrain rather than cached optimism | obstacle information that is encountered only after travel |
| `endgame_space` | convert a lead on a large board without throwing the economy | long paths, several late attack platforms |

The map generator should make every map fair by construction: mirror every
wall and ore under its declared symmetry, keep both Core footprints legal,
preserve at least one clear ingress and an ore-reachable route for each team,
and avoid placing pre-built units.  Counterbalance every direction-specific
case with a transpose or reflection.  This is important: a hard but
side-biased map tests the fixture, not the bot.

## Split and evaluation matrix

The map generator owns `../benchmark_maps/manifest.json`.  Convert it once to
the runnable `suite.json` with `build_suite.py`; the generated suite is then
the source of truth for a particular benchmark run.  For
each selected map, run every seed twice:

1. Candidate as A versus the fixture opponent.
2. Candidate as B versus the same opponent and seed.

Run at least three fixed seeds for the fast suite and five for the full suite.
The paired seats remove an accidental advantage from spawn order, direction,
or a one-sided engine detail.  Evaluate against more than one opponent style:

- an inert bot catches basic economy/path failures;
- an economy/contact bot catches early Gunner pressure without making every
  game an all-in rush;
- a future artillery-focused fixture should stress Core rays and counter-site
  safety;
- the previous accepted bot is the regression baseline.

Do not use a single aggregate win rate to select changes.  Record results by
map family and opponent, then compare the candidate with the saved baseline
on the exact same map/seed/seat matrix.  The runner treats a `coinflip` result
as 0.5, not as a strategic win.

## Regression gates

Use these gates before packaging a new submission:

1. Zero candidate crashes, resignations caused by a time limit, or malformed
   replay files at the server-equivalent 10 ms TLE.
2. No overall paired-seat outcome regression against the baseline.
3. No family may fall by more than five percentage points; critical
   `short_axis_contact`, `artillery_geometry`, and `multi_corridor` families
   should not fall at all.
4. The held-out split must not regress.  A training-only gain is evidence of
   overfitting, not a promotion criterion.
5. Inspect every new loss, newly neutral coinflip, and the worst income margin
   replay.  A high aggregate can conceal a repeatable transition failure.

For a candidate that clears the local suite, use authenticated remote test
matches on the official pool and retain the downloaded replays as a separate,
time-stamped external validation set.  Do not tune directly on a single
recent ladder result; wait for a cohort spanning different maps/opponents.

## Running the local matrix

`run_benchmarks.py` is standard-library only.  It shells out to the installed
Florent CLI, stores every replay, and writes a portable JSON report.  The
default CLI command is `fcode`; set `--fcode-command` if it is not on your
`PATH`.  Once `suite.json` exists it has an obvious safe default: the smoke
track and the local contact/passive fixtures.  Use `--track full` for a
promotion gate.

```bash
python3 test_support/benchmark/build_suite.py \
  test_support/benchmark_maps/manifest.json \
  --output test_support/benchmark/suite.json

python3 test_support/benchmark/run_benchmarks.py \
  --suite test_support/benchmark/suite.json \
  --candidate submission/main.py \
  --opponent contact=test_support/aggressive_contact_bot.py \
  --opponent passive=test_support/passive_bot.py \
  --track smoke --split all --tle 10 \
  --output benchmark_results/candidate-smoke

python3 test_support/benchmark/run_benchmarks.py \
  --suite test_support/benchmark/suite.json \
  --candidate /path/to/previous/main.py \
  --opponent contact=test_support/aggressive_contact_bot.py \
  --opponent passive=test_support/passive_bot.py \
  --track smoke --split all --tle 10 \
  --output benchmark_results/baseline-smoke

python3 test_support/benchmark/compare_reports.py \
  benchmark_results/baseline-smoke/report.json \
  benchmark_results/candidate-smoke/report.json
```

Use `--dry-run` first to show the exact map/seed/seat matrix.  A full suite
should be run before changing the accepted baseline.  The reports contain
replay paths, stdout/stderr tails for failures, outcome, end resource margin,
and seat-pair summaries so a regression can be traced to one game rather than
hidden in a mean.

`suite.example.json` is a schema example, not an executable suite.  Do not
silently replace held-out flags when tuning.
