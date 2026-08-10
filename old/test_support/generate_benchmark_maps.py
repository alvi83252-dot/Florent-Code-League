"""Generate the large, symmetry-balanced adaptability benchmark suite.

The public map editor accepts boards from 8x8 through 30x30.  These fixtures
intentionally stay inside that envelope and contain terrain only: neither side
gets a scripted unit or an economic advantage.  Every board is regenerated
from deterministic source and is structurally checked before it is written.

Run from the workspace root:

    python test_support/generate_benchmark_maps.py

Use ``--check`` to validate the generated suite without rewriting it, and
``--ascii <id>`` to inspect one terrain layout in a terminal.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import argparse
import json
from pathlib import Path
from random import Random
from typing import Callable, Iterable

try:  # Running this file directly puts test_support on sys.path.
    from generate_maps import (
        EMPTY,
        ORE,
        WALL,
        SYM_HORIZONTAL,
        SYM_ROTATIONAL,
        SYM_VERTICAL,
        mirror_for_symmetry,
        write_map,
    )
except ModuleNotFoundError:  # Allow ``python -m test_support...`` too.
    from test_support.generate_maps import (
        EMPTY,
        ORE,
        WALL,
        SYM_HORIZONTAL,
        SYM_ROTATIONAL,
        SYM_VERTICAL,
        mirror_for_symmetry,
        write_map,
    )


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "benchmark_maps"
MANIFEST = OUTPUT / "manifest.json"

SYMMETRY_NAMES = {
    SYM_ROTATIONAL: "rotational",
    SYM_HORIZONTAL: "horizontal",
    SYM_VERTICAL: "vertical",
}


@dataclass(frozen=True)
class MapSpec:
    """One deterministic terrain fixture and how it should be evaluated."""

    map_id: str
    filename: str
    family: str
    width: int
    height: int
    symmetry: int
    core_a: tuple[int, int]
    weight: float
    holdout: bool
    description: str
    build: Callable[["Board"], None]


class Board:
    """Symmetric board painter that never creates an inaccessible island.

    Obstacle candidates are accepted only if *all* traversable terrain remains
    in one component.  That gives pathfinders hard choices without turning a
    failed fixture into a disconnected-map test or accidentally privileging a
    side through one blocked starting region.
    """

    def __init__(self, spec: MapSpec) -> None:
        self.spec = spec
        self.width = spec.width
        self.height = spec.height
        self.grid = [[EMPTY for _ in range(self.width)] for _ in range(self.height)]
        self.core_a = spec.core_a
        self.core_b = self._opposite_core(spec.core_a)
        self.protected = self._core_margin(self.core_a) | self._core_margin(self.core_b)

    def _opposite_core(self, core: tuple[int, int]) -> tuple[int, int]:
        x, y = core
        if self.spec.symmetry == SYM_ROTATIONAL:
            return self.width - 2 - x, self.height - 2 - y
        if self.spec.symmetry == SYM_HORIZONTAL:
            return self.width - 2 - x, y
        if self.spec.symmetry == SYM_VERTICAL:
            return x, self.height - 2 - y
        raise AssertionError("unsupported symmetry")

    def _core_margin(self, core: tuple[int, int]) -> set[tuple[int, int]]:
        x, y = core
        return {
            (tx, ty)
            for ty in range(y - 1, y + 3)
            for tx in range(x - 1, x + 3)
            if 0 <= tx < self.width and 0 <= ty < self.height
        }

    def counterpart(self, x: int, y: int) -> tuple[int, int]:
        return mirror_for_symmetry(self.grid, x, y, self.spec.symmetry)

    def _paired_cells(self, x: int, y: int) -> tuple[tuple[int, int], ...]:
        if not (0 <= x < self.width and 0 <= y < self.height):
            return ()
        mate = self.counterpart(x, y)
        return ((x, y),) if mate == (x, y) else ((x, y), mate)

    def _paint(self, x: int, y: int, value: int, *, keep_connected: bool) -> bool:
        cells = self._paired_cells(x, y)
        if not cells or any(cell in self.protected for cell in cells):
            return False
        if any(
            self.grid[cy][cx] not in (EMPTY, value)
            for cx, cy in cells
        ):
            return False
        before = [(cx, cy, self.grid[cy][cx]) for cx, cy in cells]
        for cx, cy in cells:
            self.grid[cy][cx] = value
        if keep_connected and not self.is_fully_connected():
            for cx, cy, old in before:
                self.grid[cy][cx] = old
            return False
        return True

    def wall(self, x: int, y: int) -> bool:
        return self._paint(x, y, WALL, keep_connected=True)

    def ore(self, x: int, y: int) -> bool:
        return self._paint(x, y, ORE, keep_connected=False)

    def walls(self, cells: Iterable[tuple[int, int]]) -> int:
        return sum(self.wall(x, y) for x, y in cells)

    def ores(self, cells: Iterable[tuple[int, int]]) -> int:
        return sum(self.ore(x, y) for x, y in cells)

    def horizontal(self, x0: int, x1: int, y: int, gaps: Iterable[int] = ()) -> int:
        gap_set = set(gaps)
        return self.walls((x, y) for x in range(x0, x1 + 1) if x not in gap_set)

    def vertical(self, x: int, y0: int, y1: int, gaps: Iterable[int] = ()) -> int:
        gap_set = set(gaps)
        return self.walls((x, y) for y in range(y0, y1 + 1) if y not in gap_set)

    def stair(
        self,
        x: int,
        y: int,
        steps: int,
        dx: int,
        dy: int,
        *,
        rung: int = 0,
    ) -> int:
        """Add a broken diagonal ridge with optional perpendicular mini-rungs."""

        painted = 0
        for index in range(steps):
            px = x + index * dx
            py = y + index * dy
            painted += self.wall(px, py)
            if rung and index % 3 == 1:
                for delta in range(1, rung + 1):
                    painted += self.wall(px + delta * dy, py - delta * dx)
        return painted

    def cloud(
        self,
        seed: int,
        target_walls: int,
        *,
        centres: Iterable[tuple[int, int]],
        radius: int = 3,
    ) -> int:
        """Add deterministic, connected-safe wall islands around many fronts.

        The occasional global jump keeps the fixture from being only a set of
        neat hand-drawn lanes.  It is deterministic, so a benchmark failure is
        reproducible rather than a consequence of a random board at test time.
        """

        rng = Random(seed)
        hubs = list(centres)
        if not hubs:
            hubs = [(self.width // 2, self.height // 2)]
        painted = 0
        attempts = target_walls * 35
        for attempt in range(attempts):
            if painted >= target_walls:
                break
            if attempt % 7 == 0:
                hub = hubs[rng.randrange(len(hubs))]
            else:
                hub = hubs[-1]
            if rng.random() < 0.18:
                hub = (rng.randrange(self.width), rng.randrange(self.height))
            x = hub[0] + rng.randint(-radius, radius)
            y = hub[1] + rng.randint(-radius, radius)
            if self.wall(x, y):
                painted += len(self._paired_cells(x, y))
                hubs.append((x, y))
                if len(hubs) > 48:
                    hubs.pop(0)
        return painted

    def is_fully_connected(self) -> bool:
        start = self.core_a
        if self.grid[start[1]][start[0]] == WALL:
            return False
        passable = sum(tile != WALL for row in self.grid for tile in row)
        seen = {start}
        queue: deque[tuple[int, int]] = deque([start])
        while queue:
            x, y = queue.popleft()
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if (
                    0 <= nx < self.width
                    and 0 <= ny < self.height
                    and self.grid[ny][nx] != WALL
                    and (nx, ny) not in seen
                ):
                    seen.add((nx, ny))
                    queue.append((nx, ny))
        return len(seen) == passable

    def shortest_path(self) -> int:
        """Static shortest route between core anchors, for manifest context."""

        start = self.core_a
        goal = self.core_b
        queue: deque[tuple[int, int, int]] = deque([(start[0], start[1], 0)])
        seen = {start}
        while queue:
            x, y, distance = queue.popleft()
            if (x, y) == goal:
                return distance
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if (
                    0 <= nx < self.width
                    and 0 <= ny < self.height
                    and self.grid[ny][nx] != WALL
                    and (nx, ny) not in seen
                ):
                    seen.add((nx, ny))
                    queue.append((nx, ny, distance + 1))
        raise AssertionError("core anchors unexpectedly disconnected")

    def stats(self) -> dict[str, int]:
        return {
            "wall_count": sum(tile == WALL for row in self.grid for tile in row),
            "ore_count": sum(tile == ORE for row in self.grid for tile in row),
            "shortest_core_path": self.shortest_path(),
            "passable_count": sum(tile != WALL for row in self.grid for tile in row),
        }

    def validate(self) -> None:
        if not (8 <= self.width <= 30 and 8 <= self.height <= 30):
            raise ValueError(f"{self.spec.map_id}: dimensions outside 8..30")
        for core in (self.core_a, self.core_b):
            if not (0 <= core[0] < self.width - 1 and 0 <= core[1] < self.height - 1):
                raise ValueError(f"{self.spec.map_id}: Core is outside a 2x2 footprint")
        if (
            abs(self.core_a[0] - self.core_b[0]) <= 2
            and abs(self.core_a[1] - self.core_b[1]) <= 2
        ):
            raise ValueError(f"{self.spec.map_id}: Core margins overlap")
        if any(self.grid[y][x] != EMPTY for x, y in self.protected):
            raise ValueError(f"{self.spec.map_id}: terrain intrudes on a Core margin")
        for y, row in enumerate(self.grid):
            if len(row) != self.width or any(tile not in (EMPTY, WALL, ORE) for tile in row):
                raise ValueError(f"{self.spec.map_id}: malformed terrain row")
            for x, tile in enumerate(row):
                mx, my = self.counterpart(x, y)
                if tile != self.grid[my][mx]:
                    raise ValueError(f"{self.spec.map_id}: terrain is not symmetric")
        expected_b = self._opposite_core(self.core_a)
        if self.core_b != expected_b:
            raise ValueError(f"{self.spec.map_id}: Core B does not match its symmetry")
        if not self.is_fully_connected():
            raise ValueError(f"{self.spec.map_id}: passable terrain is disconnected")
        # A 30x30 map needs more deposits than a 30x16 early-contact board,
        # but even the smallest member retains at least five paired choices.
        minimum_ore = max(10, (self.width * self.height + 74) // 75)
        if self.stats()["ore_count"] < minimum_ore:
            raise ValueError(
                f"{self.spec.map_id}: not enough economic choices "
                f"({self.stats()['ore_count']} < {minimum_ore})"
            )

    def ascii(self) -> str:
        glyph = {EMPTY: ".", WALL: "#", ORE: "o"}
        rows = [[glyph[value] for value in row] for row in self.grid]
        for label, (x, y) in (("A", self.core_a), ("B", self.core_b)):
            rows[y][x] = label
            rows[y][x + 1] = label
            rows[y + 1][x] = label
            rows[y + 1][x + 1] = label
        return "\n".join("".join(row) for row in rows)


def _ore_lattice(board: Board, points: Iterable[tuple[int, int]]) -> None:
    """Place paired safe, flank, and contested deposits after wall topology."""

    board.ores(points)


def _atlas_bastions(board: Board) -> None:
    # Three unequal obstacle clusters per side force choice among broad lanes.
    board.vertical(7, 5, 13, gaps=(8, 11))
    board.horizontal(4, 10, 12, gaps=(6, 9))
    board.vertical(11, 3, 9, gaps=(5,))
    board.horizontal(10, 16, 7, gaps=(13,))
    board.stair(12, 14, 4, 1, -1, rung=1)
    board.cloud(811, 52, centres=((5, 17), (13, 5), (10, 19), (17, 11)))
    _ore_lattice(
        board,
        ((4, 5), (5, 15), (8, 3), (9, 10), (10, 18), (12, 5), (13, 16), (14, 12), (15, 9), (18, 4), (20, 11), (6, 22)),
    )


def _braided_frontier(board: Board) -> None:
    # Offset broken spines are intentionally not a single central gate.
    board.vertical(10, 2, 20, gaps=(4, 9, 15, 18))
    board.vertical(14, 5, 25, gaps=(8, 13, 19, 23))
    board.horizontal(5, 17, 9, gaps=(7, 12, 16))
    board.horizontal(2, 13, 17, gaps=(4, 8, 11))
    board.stair(5, 20, 6, 1, -1, rung=1)
    board.cloud(1429, 44, centres=((7, 6), (12, 13), (6, 22), (18, 18)))
    _ore_lattice(
        board,
        ((3, 6), (5, 11), (6, 19), (8, 4), (9, 14), (11, 7), (12, 21), (13, 11), (15, 5), (17, 15), (19, 9), (21, 18)),
    )


def _spiral_switchbacks(board: Board) -> None:
    # Open C-shapes create long false-shortcuts without trapping a side.
    board.horizontal(5, 15, 5, gaps=(8, 13))
    board.vertical(15, 5, 13, gaps=(9, 12))
    board.horizontal(9, 15, 13, gaps=(11,))
    board.vertical(8, 9, 22, gaps=(12, 17, 20))
    board.horizontal(3, 11, 21, gaps=(5, 9))
    board.stair(4, 16, 7, 1, 1, rung=1)
    board.cloud(2027, 40, centres=((6, 7), (12, 16), (5, 23), (18, 8)))
    _ore_lattice(
        board,
        ((3, 8), (4, 16), (6, 3), (7, 12), (9, 18), (10, 7), (11, 25), (13, 3), (14, 18), (16, 10), (18, 6), (22, 12)),
    )


def _four_gate_quadrants(board: Board) -> None:
    # A broken cross plus staggered quadrant shelves tests multi-route repair.
    board.vertical(14, 1, 28, gaps=(4, 10, 15, 21, 26))
    board.horizontal(2, 27, 14, gaps=(5, 11, 16, 22, 25))
    board.horizontal(4, 11, 7, gaps=(6, 9))
    board.vertical(7, 17, 25, gaps=(19, 23))
    board.stair(10, 19, 5, 1, -1, rung=1)
    board.cloud(3503, 42, centres=((5, 5), (10, 10), (6, 21), (18, 18)))
    _ore_lattice(
        board,
        ((3, 5), (4, 12), (5, 20), (7, 3), (8, 16), (10, 5), (11, 12), (12, 23), (14, 8), (15, 19), (17, 6), (20, 10), (22, 17)),
    )


def _fractured_gateway(board: Board) -> None:
    # Odd height makes the rotational midpoint a row rather than a 2x2 centre.
    board.vertical(8, 3, 22, gaps=(6, 12, 16, 20))
    board.horizontal(5, 18, 10, gaps=(7, 13, 17))
    board.vertical(13, 6, 25, gaps=(9, 14, 19, 23))
    board.stair(3, 16, 8, 1, -1, rung=1)
    board.cloud(4021, 50, centres=((5, 6), (11, 17), (7, 23), (17, 9)))
    _ore_lattice(
        board,
        ((3, 7), (4, 15), (6, 4), (7, 18), (9, 8), (10, 23), (12, 4), (13, 15), (14, 10), (16, 6), (18, 18), (21, 11)),
    )


def _transposed_archipelago(board: Board) -> None:
    # A true transpose-style counterpart rather than a left/right special case.
    board.horizontal(3, 22, 8, gaps=(6, 11, 16, 20))
    board.vertical(10, 5, 18, gaps=(7, 12, 16))
    board.horizontal(7, 25, 13, gaps=(9, 15, 21, 24))
    board.stair(15, 4, 7, -1, 1, rung=1)
    board.cloud(4999, 50, centres=((6, 5), (17, 11), (10, 20), (23, 16)))
    _ore_lattice(
        board,
        ((4, 4), (5, 13), (7, 20), (8, 7), (10, 3), (11, 17), (13, 9), (15, 5), (17, 14), (19, 8), (21, 20), (24, 11)),
    )


def _mirror_fjord(board: Board) -> None:
    # Horizontal reflection: the primary conflict axis is left/right only.
    board.vertical(9, 2, 27, gaps=(5, 10, 16, 22, 25))
    board.horizontal(4, 13, 7, gaps=(6, 11))
    board.horizontal(3, 12, 14, gaps=(5, 9))
    board.horizontal(5, 14, 22, gaps=(8, 13))
    board.stair(12, 4, 6, -1, 1, rung=1)
    board.cloud(5711, 50, centres=((5, 5), (13, 11), (6, 21), (16, 17)))
    _ore_lattice(
        board,
        ((4, 5), (5, 11), (6, 20), (8, 3), (10, 16), (11, 8), (12, 24), (14, 5), (16, 14), (18, 9), (20, 21), (23, 12)),
    )


def _north_south_citadel(board: Board) -> None:
    # Vertical reflection changes the deployment and artillery orientation.
    board.horizontal(2, 27, 9, gaps=(5, 10, 15, 20, 25))
    board.vertical(7, 5, 15, gaps=(7, 12))
    board.vertical(14, 3, 13, gaps=(6, 10))
    board.horizontal(11, 25, 17, gaps=(13, 18, 23))
    board.stair(4, 16, 7, 1, -1, rung=1)
    board.cloud(6203, 48, centres=((5, 5), (12, 13), (19, 7), (7, 20)))
    _ore_lattice(
        board,
        ((3, 5), (4, 13), (6, 20), (8, 4), (9, 15), (11, 7), (13, 22), (15, 5), (17, 13), (19, 8), (21, 19), (24, 11)),
    )


def _crosswind_ridges(board: Board) -> None:
    # Maximum width with a comparatively short axis: early contact, many rays.
    board.vertical(8, 1, 14, gaps=(3, 7, 11, 13))
    board.vertical(14, 2, 13, gaps=(5, 9, 12))
    board.horizontal(4, 17, 5, gaps=(6, 11, 16))
    board.horizontal(3, 15, 10, gaps=(5, 9, 13))
    board.cloud(7109, 34, centres=((5, 3), (11, 8), (6, 12), (18, 6)), radius=2)
    _ore_lattice(
        board,
        ((3, 3), (4, 9), (6, 13), (8, 5), (10, 2), (11, 11), (13, 7), (15, 4), (17, 12), (20, 8), (23, 5)),
    )


def _crosswind_transpose(board: Board) -> None:
    # The same scale pressure rotated: catches x/y-specialized logic.
    board.horizontal(1, 14, 8, gaps=(3, 7, 11, 13))
    board.horizontal(2, 13, 14, gaps=(5, 9, 12))
    board.vertical(5, 4, 17, gaps=(6, 11, 16))
    board.vertical(10, 3, 15, gaps=(5, 9, 13))
    board.cloud(7919, 34, centres=((3, 5), (8, 11), (12, 6), (6, 18)), radius=2)
    _ore_lattice(
        board,
        ((3, 3), (9, 4), (13, 6), (5, 8), (2, 10), (11, 11), (7, 13), (4, 15), (12, 17), (8, 20), (5, 23)),
    )


SPECS = (
    MapSpec(
        "atlas_bastions",
        "atlas_bastions_30x30.map26",
        "macro-route-choice",
        30,
        30,
        SYM_ROTATIONAL,
        (2, 2),
        1.25,
        False,
        "Dense paired bastions with safe, flank, and contested ore.",
        _atlas_bastions,
    ),
    MapSpec(
        "braided_frontier",
        "braided_frontier_30x30.map26",
        "multi-gate-frontier",
        30,
        30,
        SYM_ROTATIONAL,
        (2, 2),
        1.25,
        False,
        "Offset broken spines create several equivalent crossing choices.",
        _braided_frontier,
    ),
    MapSpec(
        "spiral_switchbacks",
        "spiral_switchbacks_30x30.map26",
        "deceptive-detours",
        30,
        30,
        SYM_ROTATIONAL,
        (2, 2),
        1.2,
        False,
        "Open spiral shelves punish fixed shortest-route assumptions.",
        _spiral_switchbacks,
    ),
    MapSpec(
        "four_gate_quadrants",
        "four_gate_quadrants_30x30.map26",
        "multi-gate-frontier",
        30,
        30,
        SYM_ROTATIONAL,
        (2, 2),
        1.3,
        False,
        "Broken cross, shelves, and four changing ingress sectors.",
        _four_gate_quadrants,
    ),
    MapSpec(
        "fractured_gateway",
        "fractured_gateway_30x29.map26",
        "odd-dimension-detours",
        30,
        29,
        SYM_ROTATIONAL,
        (2, 2),
        1.1,
        False,
        "Near-maximum odd-height terrain with staggered gateways.",
        _fractured_gateway,
    ),
    MapSpec(
        "transposed_archipelago",
        "transposed_archipelago_29x30.map26",
        "odd-dimension-detours",
        29,
        30,
        SYM_ROTATIONAL,
        (2, 2),
        1.1,
        True,
        "Transpose-style odd-width holdout with dispersed wall islands.",
        _transposed_archipelago,
    ),
    MapSpec(
        "mirror_fjord",
        "mirror_fjord_30x30.map26",
        "horizontal-reflection",
        30,
        30,
        SYM_HORIZONTAL,
        (2, 14),
        1.15,
        False,
        "Left/right reflection fixture with fjord-like shelves and crossings.",
        _mirror_fjord,
    ),
    MapSpec(
        "north_south_citadel",
        "north_south_citadel_30x30.map26",
        "vertical-reflection",
        30,
        30,
        SYM_VERTICAL,
        (14, 2),
        1.15,
        True,
        "Top/bottom reflection holdout for orientation-independent strategy.",
        _north_south_citadel,
    ),
    MapSpec(
        "crosswind_ridges",
        "crosswind_ridges_30x16.map26",
        "wide-short-axis",
        30,
        16,
        SYM_ROTATIONAL,
        (2, 7),
        1.0,
        False,
        "Wide dense ridge field: early contact and long firing lanes.",
        _crosswind_ridges,
    ),
    MapSpec(
        "crosswind_transpose",
        "crosswind_transpose_16x30.map26",
        "tall-short-axis",
        16,
        30,
        SYM_ROTATIONAL,
        (7, 2),
        1.0,
        True,
        "Tall transpose holdout for x/y-neutral navigation and targeting.",
        _crosswind_transpose,
    ),
)


def build_suite() -> list[tuple[MapSpec, Board]]:
    boards: list[tuple[MapSpec, Board]] = []
    for spec in SPECS:
        board = Board(spec)
        spec.build(board)
        board.validate()
        boards.append((spec, board))
    return boards


def manifest_entry(spec: MapSpec, board: Board) -> dict[str, object]:
    return {
        "id": spec.map_id,
        "path": spec.filename,
        "family": spec.family,
        "weight": spec.weight,
        "holdout": spec.holdout,
        "width": spec.width,
        "height": spec.height,
        "symmetry": SYMMETRY_NAMES[spec.symmetry],
        "description": spec.description,
        **board.stats(),
    }


def write_suite(boards: list[tuple[MapSpec, Board]]) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for spec, board in boards:
        write_map(OUTPUT / spec.filename, board.grid, board.core_a, board.core_b, spec.symmetry)
    payload = {
        "version": 1,
        "description": "Large terrain-only adaptability benchmark maps.",
        "maps": [manifest_entry(spec, board) for spec, board in boards],
    }
    MANIFEST.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate deterministic layouts without rewriting generated files",
    )
    parser.add_argument(
        "--ascii",
        metavar="MAP_ID",
        help="print one generated layout using # wall, o ore, A/B Core",
    )
    args = parser.parse_args()
    boards = build_suite()
    if args.ascii:
        by_id = {spec.map_id: board for spec, board in boards}
        try:
            print(by_id[args.ascii].ascii())
        except KeyError as exc:
            known = ", ".join(sorted(by_id))
            raise SystemExit(f"unknown map {args.ascii!r}; choose one of: {known}") from exc
    if not args.check:
        write_suite(boards)
    print(f"validated {len(boards)} benchmark maps")


if __name__ == "__main__":
    main()
