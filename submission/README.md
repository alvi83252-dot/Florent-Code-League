# Relay Siege — Florent Code League bot

`main.py` is a self-contained submission entry point: it defines a top-level
`Player` class, uses only the Python standard library and the documented
`fcode` API, and is intended for Python 3.12 or 3.13.

The bot is deliberately adaptive rather than map-scripted:

- It supports every documented map width and height independently (8--30),
  including wide, tall, odd-sized, and maximum-area boards.  Store position
  and claim encodings are row-major and dimension-aware rather than relying
  on a five-bit coordinate layout.
- It selects discovery, economy, pressure, hold, and endgame postures from
  confirmed scouting, Core separation, nearby artillery, and actual Core
  damage.  This keeps short maps defended without turning distant maps into a
  premature all-in.
- Builders derive a deterministic complementary opening role from their
  stable birth tile around the Core, rather than a delayed shared role stamp
  or a global entity ID.  Narrow boards preserve the centre-facing first
  roster for the fastest income/contact lane; broader boards diversify opening
  exits before reusing one side.  A close confirmed matchup permits only the
  primary Vanguard's first contact probe, preventing duplicate opening
  platforms before a Store lease is visible.
- Titanium deposits use short Store-backed claims and are built only after a
  fully funded Harvester-to-any-Core-ingress route has been planned.  When an
  observed terminal conveyor corridor is already shared, a bounded alternate
  route prefers a separate final ingress while falling back to the shortest
  lane on narrow or blocked terrain.  Reuse is restricted to friendly
  conveyors, and route watches never destroy an unowned shared link.  A lost
  source is retried once through its paid partial lane before a repeated loss
  or proven unsafe topology is retired.
- Cached optimistic A* provides low-latency movement under fog; bounded
  current-vision BFS resolves traffic and newly seen walls without assuming a
  fixed map topology.  Core-normalized, transpose-canonical tie breaking keeps
  equal path and target choices consistent across wide/tall counterparts.
- Turret construction and Gunner rotation use the engine's exact
  `can_fire_from` geometry.  A Gunner abandons an incidental target only for a
  visible hostile Gunner/Sentinel with a current ray into our Core and a legal
  return shot.  A live ray elects one immediate responder before delayed Store
  locks are visible; it scores every legal counter square, rejects an exposed
  unsupported platform, and briefly remembers a freshly lost square rather
  than feeding repeated replacements into the same lane.  The default response
  is a rotatable Gunner; a verified Sentinel is reserved for a Core ray,
  mature route, or piercing threat.  Ammunition is requested just in time,
  preserving the capital for a first viable income route.
- Route watches distinguish a current firing lane from an ordinary missing
  conveyor: they retire a source instead of rebuilding into the same hostile
  ray.  Core repairs use one local medic election even before the delayed Core
  alarm arrives, leaving the other nearby Builders available to establish a
  counter-platform.
- A Builder stops stationary fire against a repairable economic structure or
  artillery piece when its own immediately preceding shot has demonstrably
  made no net progress.  Finishable targets and genuine allied focus fire stay
  eligible, while a protected turret cannot trap miners in an unwinnable
  two-damage-versus-four-repair loop.

## Recent changes

Two changes since the v26 baseline, both derived from measured engine costs
rather than tuning, and both A/B tested over hundreds of paired games on every
official map from both seats.

**Ammunition depth.** A gunner shot costs 4 titanium and a sentinel shot 10, so
the previous 36-round buffer was about nine shots for the entire team and ran
dry mid-exchange, leaving paid-for turrets silent. Sweeping the target shows a
single clear peak at 240 (72:44%, 140:50%, 240:58%, 400:54%, 700:49%), which
reproduced on an independent seed set for 170-130 over 300 paired games and
held at the server's 10 ms turn limit. The gain is survival rather than damage:
gunner retention rises from 35% to 56%, so fewer turrets are needed and the
economy behind them lives.

**Three core medics instead of one.** A builder heals 4 HP for 1 titanium while
a core under fire loses a measured 4.8 HP per turn, so electing a single medic
loses that race by 0.8 HP/turn -- a core dies over roughly a hundred turns even
in games we are winning on income. Three electors win it. Healing only fires
when an adjacent friendly entity is actually damaged, so quiet games are
unaffected: 76-74 against the single-medic build, with titanium unchanged.

## Official-map validation

After installing the current CLI and logging in, synchronize the official map
pool.  Treat its maps and your authenticated match replays as the strategy
source of truth:

```bash
fcode maps sync
fcode run submission/main.py submission/main.py maps/eider.map26 --seed 101 --tle 10
fcode match test florent_relay_siege_bot.zip florent_relay_siege_bot.zip \
  maps/eider.map26 maps/moonrise.map26 maps/archipelago.map26
```

Submit the archive with:

```bash
fcode submit florent_relay_siege_bot.zip --name relay-siege
```

The official pool is account-gated.  Use `fcode match test`, normal ladder
matches, and downloaded replays for validation and tuning; do not promote a
strategy change solely from synthetic local fixtures.  The archived local
fixtures are intentionally outside the submission archive and no longer part
of the active evaluation workflow.

The package intentionally contains only the submission entry point and this
README; it does not depend on the local regression fixtures.
