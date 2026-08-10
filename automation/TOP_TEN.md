# Official top-ten evaluation

This utility evaluates the active Fcode submission against a cohort frozen
from the official ladder.  It uses only `fcode ladder`, `fcode match unrated`,
`fcode match info`, and `fcode match replay`; it never scrapes the website or
accesses a rival's private source.

The platform limits remote match requests.  Queue at most five challenges,
then run the same command again after the limit window to queue the remainder:

```bash
python3.13 automation/top_ten.py --queue --collect --max-queues 5
```

Poll completed games without creating any more matches:

```bash
python3.13 automation/top_ten.py --collect
```

State is persisted in `analysis_data/top_ten/state.json`; replay files are
stored in `real_matches/official_top10/`, while compact reports and the
cohort-level `summary.json` are written under `analysis_data/top_ten/`.

The initial selection is immutable, even if the live ladder moves.  Delete or
move the state file only when deliberately beginning a new evaluation cohort.
Use a new cohort after activating a candidate; do not compare matches against
different snapshots as though they were paired evidence.

## Promotion gate

**Promotion is not decided here.** `automation/live_gate.py` is the only
promotion protocol — see `automation/LIVE_GATE.md`. This tool benchmarks the
*active* submission against a frozen ranked cohort, which answers "where does
the bot stand", not "is this candidate better".

The previous gate, `version_gate.py`, is retired to `old/toolchain_pre_i53/`
together with the measurements that retired it.
