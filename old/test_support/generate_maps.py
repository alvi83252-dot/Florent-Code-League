"""Generate small local .map26 fixtures for fcode engine verification.

The competition pool itself is authenticated, so these maps exercise protocol
and algorithmic invariants only; they are not intended as leaderboard proxies.
"""

from pathlib import Path


EMPTY = 0
WALL = 1
ORE = 2

# Values in the .map26 schema's Map.symmetry enum.  The map editor calls the
# left/right reflection "horizontal" and the top/bottom reflection "vertical".
SYM_ROTATIONAL = 0
SYM_HORIZONTAL = 1
SYM_VERTICAL = 2


def varint(value: int) -> bytes:
    result = bytearray()
    while value > 0x7F:
        result.append((value & 0x7F) | 0x80)
        value >>= 7
    result.append(value)
    return bytes(result)


def field_varint(number: int, value: int) -> bytes:
    return varint(number << 3) + varint(value)


def field_message(number: int, payload: bytes) -> bytes:
    return varint((number << 3) | 2) + varint(len(payload)) + payload


def position(x: int, y: int) -> bytes:
    return field_varint(1, x) + field_varint(2, y)


def core(core_id: int, team: int, x: int, y: int) -> bytes:
    return (
        field_varint(1, core_id)
        + field_varint(2, team)
        + field_message(3, position(x, y))
    )


def write_map(
    path: Path,
    grid: list[list[int]],
    core_a: tuple[int, int],
    core_b: tuple[int, int],
    symmetry: int = SYM_ROTATIONAL,
) -> None:
    height = len(grid)
    width = len(grid[0])
    payload = field_varint(1, width) + field_varint(2, height)
    for row in grid:
        # TileRow.tiles is a packed repeated enum field.
        row_payload = field_message(1, bytes(row))
        payload += field_message(3, row_payload)
    payload += field_message(4, core(1, 0, *core_a))
    payload += field_message(4, core(2, 1, *core_b))
    payload += field_varint(5, symmetry)
    path.write_bytes(payload)


def rotational_grid(width: int, height: int | None = None) -> list[list[int]]:
    """Return a 180-degree-rotationally symmetric grid scaffold.

    The first fixtures happened to be square, but the map format and the
    game API expose independent width and height.  Keeping the generator
    rectangular makes it useful for catching accidental ``width == height``
    assumptions in a bot.
    """

    if height is None:
        height = width
    return [[EMPTY for _ in range(width)] for _ in range(height)]


def mirror(grid: list[list[int]], x: int, y: int) -> tuple[int, int]:
    return len(grid[0]) - 1 - x, len(grid) - 1 - y


def mirror_for_symmetry(
    grid: list[list[int]], x: int, y: int, symmetry: int
) -> tuple[int, int]:
    """Return the schema-defined counterpart of a tile for one symmetry."""

    if symmetry == SYM_ROTATIONAL:
        return mirror(grid, x, y)
    if symmetry == SYM_HORIZONTAL:
        return len(grid[0]) - 1 - x, y
    if symmetry == SYM_VERTICAL:
        return x, len(grid) - 1 - y
    raise ValueError(f"unsupported symmetry enum: {symmetry}")


def add_rotational(grid: list[list[int]], x: int, y: int, value: int) -> None:
    add_symmetric(grid, x, y, value, SYM_ROTATIONAL)


def add_symmetric(
    grid: list[list[int]], x: int, y: int, value: int, symmetry: int
) -> None:
    """Paint a tile and its reflected/rotated counterpart."""

    grid[y][x] = value
    mx, my = mirror_for_symmetry(grid, x, y, symmetry)
    grid[my][mx] = value


def build_fixtures(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)

    open_grid = rotational_grid(20)
    for x, y in ((5, 3), (4, 6), (7, 7), (8, 4), (3, 9)):
        add_rotational(open_grid, x, y, ORE)
    write_map(output / "open_20.map26", open_grid, (2, 2), (16, 16))

    maze_grid = rotational_grid(20)
    for x, y in ((5, 3), (4, 6), (7, 7), (8, 4), (3, 9)):
        add_rotational(maze_grid, x, y, ORE)
    for x, y in (
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 4),
        (8, 5),
        (5, 9),
        (6, 9),
        (7, 9),
        (9, 5),
    ):
        add_rotational(maze_grid, x, y, WALL)
    write_map(output / "maze_20.map26", maze_grid, (2, 2), (16, 16))

    small_grid = rotational_grid(12)
    for x, y in ((4, 2), (3, 5), (5, 5)):
        add_rotational(small_grid, x, y, ORE)
    for x, y in ((6, 1), (6, 2), (5, 6)):
        add_rotational(small_grid, x, y, WALL)
    write_map(output / "small_12.map26", small_grid, (1, 1), (9, 9))

    split_grid = rotational_grid(20)
    for y in range(20):
        split_grid[y][9] = WALL
        split_grid[y][10] = WALL
    for x, y in ((4, 3), (5, 6), (7, 8), (3, 9)):
        add_rotational(split_grid, x, y, ORE)
    write_map(output / "split_20.map26", split_grid, (2, 2), (16, 16))

    # Rectangular cases deliberately exercise each dimension independently:
    # a wide map has a short vertical core separation, while a tall map has a
    # short horizontal separation.  Both layouts retain 180-degree symmetry
    # so they are valid head-to-head fixtures rather than side-biased tests.
    wide_open = rotational_grid(30, 12)
    for x, y in ((4, 3), (8, 5), (12, 2), (13, 7), (6, 8)):
        add_rotational(wide_open, x, y, ORE)
    write_map(output / "wide_open_30x12.map26", wide_open, (2, 2), (26, 8))

    tall_open = rotational_grid(12, 30)
    for x, y in ((3, 4), (5, 8), (2, 12), (7, 13), (8, 6)):
        add_rotational(tall_open, x, y, ORE)
    write_map(output / "tall_open_12x30.map26", tall_open, (2, 2), (8, 26))

    # A central detour is intentionally incomplete.  It tests discovery and
    # replanning without creating an unwinnable disconnected half-map.
    wide_detour = rotational_grid(30, 12)
    for x, y in ((4, 3), (8, 5), (12, 2), (13, 7), (6, 8)):
        add_rotational(wide_detour, x, y, ORE)
    for y in (0, 1, 2, 4, 5):
        add_rotational(wide_detour, 14, y, WALL)
    write_map(output / "wide_detour_30x12.map26", wide_detour, (2, 2), (26, 8))

    tall_detour = rotational_grid(12, 30)
    for x, y in ((3, 4), (5, 8), (2, 12), (7, 13), (8, 6)):
        add_rotational(tall_detour, x, y, ORE)
    for x in (0, 1, 2, 4, 5):
        add_rotational(tall_detour, x, 14, WALL)
    write_map(output / "tall_detour_12x30.map26", tall_detour, (2, 2), (8, 26))

    # The maximum documented 30x30 area exercises the bot's largest A*/BFS
    # arrays and its area-scaled worker cap.
    max_open = rotational_grid(30)
    for x, y in ((4, 4), (8, 7), (13, 11), (7, 15), (10, 4), (3, 12)):
        add_rotational(max_open, x, y, ORE)
    write_map(output / "max_open_30x30.map26", max_open, (2, 2), (26, 26))

    # Odd dimensions exercise midpoint arithmetic too: a single central tile
    # maps to itself under 180-degree rotation, rather than forming a pair.
    odd_wide = rotational_grid(29, 13)
    for x, y in ((4, 3), (9, 5), (12, 8), (14, 6)):
        add_rotational(odd_wide, x, y, ORE)
    write_map(output / "odd_wide_29x13.map26", odd_wide, (2, 2), (25, 9))

    odd_tall = rotational_grid(13, 29)
    for x, y in ((3, 4), (5, 9), (8, 12), (6, 14)):
        add_rotational(odd_tall, x, y, ORE)
    write_map(output / "odd_tall_13x29.map26", odd_tall, (2, 2), (9, 25))

    # Boundary dimensions catch the opposite failure mode from the 30x30
    # case: very short axes, edge-adjacent Core rings, and near-by reflected
    # hypotheses.  These are deliberately legal 8--30 maps, not synthetic
    # oversized stress boards.
    min_wide = rotational_grid(30, 8)
    for x, y in ((4, 3), (9, 1), (14, 2), (18, 3)):
        add_rotational(min_wide, x, y, ORE)
    write_map(output / "min_wide_30x8.map26", min_wide, (2, 1), (26, 5))

    min_tall = rotational_grid(8, 30)
    for x, y in ((3, 4), (1, 9), (5, 14), (3, 18)):
        add_rotational(min_tall, x, y, ORE)
    write_map(output / "min_tall_8x30.map26", min_tall, (1, 2), (5, 26))

    min_square = rotational_grid(8)
    for x, y in ((3, 1), (2, 3), (3, 2)):
        add_rotational(min_square, x, y, ORE)
    write_map(output / "min_square_8x8.map26", min_square, (1, 1), (5, 5))

    # Reflection maps exercise the two non-rotational hypotheses exposed by
    # the Map.symmetry enum.  Core anchors use the same 2x2-footprint rule as
    # the visual editor: horizontal reflection maps x -> width - 2 - x, while
    # vertical reflection maps y -> height - 2 - y.
    horizontal_wide = rotational_grid(30, 12)
    for x, y in ((5, 3), (9, 6), (12, 8), (13, 1)):
        add_symmetric(horizontal_wide, x, y, ORE, SYM_HORIZONTAL)
    write_map(
        output / "horizontal_sym_30x12.map26",
        horizontal_wide,
        (2, 5),
        (26, 5),
        SYM_HORIZONTAL,
    )

    vertical_wide = rotational_grid(30, 12)
    for x, y in ((5, 3), (10, 5), (21, 4), (14, 6)):
        add_symmetric(vertical_wide, x, y, ORE, SYM_VERTICAL)
    write_map(
        output / "vertical_sym_30x12.map26",
        vertical_wide,
        (14, 1),
        (14, 9),
        SYM_VERTICAL,
    )

    horizontal_tall = rotational_grid(12, 30)
    for x, y in ((4, 8), (5, 14), (2, 19), (3, 25)):
        add_symmetric(horizontal_tall, x, y, ORE, SYM_HORIZONTAL)
    write_map(
        output / "horizontal_sym_12x30.map26",
        horizontal_tall,
        (1, 3),
        (9, 3),
        SYM_HORIZONTAL,
    )

    vertical_tall = rotational_grid(12, 30)
    for x, y in ((2, 5), (7, 10), (4, 13), (9, 7)):
        add_symmetric(vertical_tall, x, y, ORE, SYM_VERTICAL)
    write_map(
        output / "vertical_sym_12x30.map26",
        vertical_tall,
        (5, 2),
        (5, 26),
        SYM_VERTICAL,
    )

    # Short-axis boards are strategically unlike merely shrinking a square:
    # scouts meet almost immediately, long-range turrets can cover a large
    # fraction of the map, and a single blocked rank must not make a worker
    # assume a fixed horizontal opening.  Keep a few asymmetric-looking but
    # 180-degree paired pockets so both teams retain equivalent logistics.
    short_horizontal = rotational_grid(22, 8)
    for x, y in ((2, 1), (7, 2), (9, 5), (10, 1), (5, 6)):
        add_rotational(short_horizontal, x, y, ORE)
    for x, y in ((8, 0), (9, 0), (9, 2), (10, 3), (7, 5)):
        add_rotational(short_horizontal, x, y, WALL)
    write_map(
        output / "short_axis_horizontal_22x8.map26",
        short_horizontal,
        (4, 3),
        (16, 3),
    )

    # The transpose catches direction-specific shortcuts in sighting,
    # core-footprint handling, and path tie breaking.  It has the same close
    # separation but cannot be passed merely by a left/right-special case.
    short_vertical = rotational_grid(8, 22)
    for x, y in ((1, 2), (2, 7), (5, 9), (1, 10), (6, 5)):
        add_rotational(short_vertical, x, y, ORE)
    for x, y in ((0, 8), (0, 9), (2, 9), (3, 10), (5, 7)):
        add_rotational(short_vertical, x, y, WALL)
    write_map(
        output / "short_axis_vertical_8x22.map26",
        short_vertical,
        (3, 4),
        (3, 16),
    )

    # Long, mostly open artillery lanes exercise the response to early
    # Launcher/Sentinel pressure without placing any scripted unit on the
    # map.  Staggered centre cover leaves several legal firing and detour
    # choices, so a bot must validate geometry instead of memorising one
    # platform coordinate.
    launcher_lanes = rotational_grid(26, 16)
    for x, y in ((4, 4), (7, 10), (10, 2), (11, 6), (8, 13), (2, 8)):
        add_rotational(launcher_lanes, x, y, ORE)
    for x, y in (
        (11, 1),
        (12, 1),
        (10, 4),
        (11, 4),
        (12, 6),
        (9, 8),
        (10, 8),
        (7, 12),
    ):
        add_rotational(launcher_lanes, x, y, WALL)
    write_map(
        output / "launcher_lanes_26x16.map26",
        launcher_lanes,
        (3, 7),
        (21, 7),
    )

    # A detour fixture with two non-equivalent-looking gates forces a
    # route-plan repair after a new wall is seen.  There is deliberately no
    # full barrier: both sides have a valid but nontrivial economy path.
    terrain_detour = rotational_grid(24, 18)
    for x, y in ((4, 2), (6, 6), (9, 3), (10, 8), (3, 10), (7, 14)):
        add_rotational(terrain_detour, x, y, ORE)
    for x, y in (
        (8, 1),
        (8, 2),
        (8, 3),
        (8, 5),
        (9, 5),
        (10, 5),
        (11, 5),
        (6, 8),
        (7, 8),
        (8, 8),
        (9, 8),
    ):
        add_rotational(terrain_detour, x, y, WALL)
    write_map(
        output / "terrain_detour_gates_24x18.map26",
        terrain_detour,
        (3, 3),
        (19, 13),
    )

    # This is a topology fixture for the common "raid a forward Harvester"
    # interaction.  The paired Ore tiles can each become a forward Harvester
    # site.  Their north/south walls leave exactly a defender-side repair
    # square and an attacker-side firing square: on the left, (9, 7) repairs
    # a Harvester at (10, 7) while (11, 7) raids it (and vice versa on the
    # right).  No units are scripted into a map, so the fixture remains useful
    # for any bot or simulated opponent that creates that situation naturally.
    healer_lock = rotational_grid(24, 16)
    for x, y in ((6, 3), (7, 11), (8, 6), (8, 10), (9, 3), (10, 7)):
        add_symmetric(healer_lock, x, y, ORE, SYM_HORIZONTAL)
    for x, y in ((10, 6), (10, 8)):
        add_symmetric(healer_lock, x, y, WALL, SYM_HORIZONTAL)
    write_map(
        output / "healer_lock_24x16.map26",
        healer_lock,
        (3, 7),
        (19, 7),
        SYM_HORIZONTAL,
    )

    # A compact board should not automatically imply immediate contact.  The
    # symmetric two-column centre wall has top and bottom routes, so a unit
    # heading for a close Core-firing square must make a real detour.  This
    # catches fixed round gates while preserving several valid route choices
    # and equal local economies for both teams.
    compact_delayed_contact = rotational_grid(16, 12)
    for x, y in ((4, 3), (4, 8), (5, 4), (5, 7), (6, 2), (6, 9)):
        add_symmetric(compact_delayed_contact, x, y, ORE, SYM_HORIZONTAL)
    for y in range(3, 9):
        add_symmetric(compact_delayed_contact, 7, y, WALL, SYM_HORIZONTAL)
    write_map(
        output / "compact_delayed_contact_16x12.map26",
        compact_delayed_contact,
        (2, 5),
        (12, 5),
        SYM_HORIZONTAL,
    )


if __name__ == "__main__":
    build_fixtures(Path(__file__).resolve().parent / "maps")
