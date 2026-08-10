# Adaptability benchmark maps

These maps are deliberately terrain-only, balanced stress fixtures for local
evaluation. They are not claims about the private competition map pool. Every
map is inside the documented 8--30 range, has two 2x2 Cores with a one-tile
clear margin, contains no pre-placed units, and is exactly symmetric under its
declared symmetry. The generator also rejects any wall placement that would
leave a disconnected passable island.

The suite is designed to detect strategies that memorise a fixed opening,
assume a square board, assume rotational symmetry, or require a single direct
economy/attack lane. It deliberately combines near-maximum maps, two odd
dimensions, both reflection types, branches, chokepoints, broad flanks, and
early-contact short-axis boards.

| ID | Size | Symmetry | Family | Split |
| --- | --- | --- | --- | --- |
| `atlas_bastions` | 30x30 | rotational | macro route choice | development |
| `braided_frontier` | 30x30 | rotational | multi-gate frontier | development |
| `spiral_switchbacks` | 30x30 | rotational | deceptive detours | development |
| `four_gate_quadrants` | 30x30 | rotational | multi-gate frontier | development |
| `fractured_gateway` | 30x29 | rotational | odd-dimension detours | development |
| `transposed_archipelago` | 29x30 | rotational | odd-dimension detours | holdout |
| `mirror_fjord` | 30x30 | horizontal | reflection | development |
| `north_south_citadel` | 30x30 | vertical | reflection | holdout |
| `crosswind_ridges` | 30x16 | rotational | wide short-axis | development |
| `crosswind_transpose` | 16x30 | rotational | tall short-axis | holdout |

`manifest.json` is the machine-readable source of truth. Its `weight` can be
used to give high-route-complexity maps more matches; `holdout: true` maps
should be reported but not tuned against. Use both team assignments and at
least several seeds: a board is not a useful regression if it is evaluated
only from one spawn/rng perspective.

Regenerate after editing the source (the output is deterministic):

```bash
python test_support/generate_benchmark_maps.py
python test_support/generate_benchmark_maps.py --check
python test_support/generate_benchmark_maps.py --ascii atlas_bastions
```

For a one-off engine match, use the usual local runner with one of these map
paths, for example:

```bash
fcode run submission/main.py test_support/aggressive_contact_bot.py \
  test_support/benchmark_maps/atlas_bastions_30x30.map26 --seed 41 --tle 10
```

The command name/environment can differ by local fcode installation; the map
files themselves contain only the standard `.map26` protobuf schema.
