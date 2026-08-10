# Archived local-fixture code

Archived on 2026-08-07 at the user's direction after switching validation and
strategy decisions to the authenticated official `fcode` map pool, matches,
and replays.

The contents preserve the former synthetic-map generators, local fixtures,
and local benchmark notes.  They are not part of the active workflow and must
remain untouched unless the user explicitly asks to change them.

Active tooling is limited to `automation/` (official replay ingestion) and
`test_support/replay_report.py` (replay decoding).  The live official map
cache is `maps/`, synchronized with `fcode maps sync`.
