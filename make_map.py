"""Create a simple .map26 for local fcode testing."""

from pathlib import Path


def _varint(n: int) -> bytes:
    out = bytearray()
    n &= (1 << 64) - 1
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _key(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _len_delim(field: int, data: bytes) -> bytes:
    return _key(field, 2) + _varint(len(data)) + data


def _int32(field: int, value: int) -> bytes:
    if value == 0:
        return b""
    return _key(field, 0) + _varint(value)


def encode_pos(x: int, y: int) -> bytes:
    return _int32(1, x) + _int32(2, y)


def encode_tile_row(tiles: list[int]) -> bytes:
    # proto3 packed repeated enum
    packed = b"".join(_varint(t) for t in tiles)
    return _len_delim(1, packed)


def encode_core(cid: int, team: int, x: int, y: int) -> bytes:
    body = b""
    body += _int32(1, cid)
    body += _int32(2, team)
    body += _len_delim(3, encode_pos(x, y))
    return body


def build_map(width: int = 24, height: int = 24) -> bytes:
    # 2x2 core footprints with rotational symmetry.
    core_a = (3, 3)
    core_b = (width - 5, height - 5)

    ENV_EMPTY, ENV_WALL, ENV_ORE = 0, 1, 2
    grid = [[ENV_EMPTY for _ in range(width)] for _ in range(height)]

    for x in range(width):
        grid[0][x] = ENV_WALL
        grid[height - 1][x] = ENV_WALL
    for y in range(height):
        grid[y][0] = ENV_WALL
        grid[y][width - 1] = ENV_WALL

    # Dense ore near each core so economy races are meaningful.
    ores = [
        (6, 4), (7, 4), (6, 5), (7, 5), (5, 6), (8, 5), (6, 7), (8, 6),
        (9, 4), (5, 5), (9, 7), (7, 8), (10, 5), (4, 7), (8, 8), (5, 8),
        (11, 6), (6, 9), (10, 8), (9, 9),
    ]
    for x, y in ores:
        if 0 <= x < width and 0 <= y < height:
            grid[y][x] = ENV_ORE
        mx, my = width - 1 - x, height - 1 - y
        if 0 <= mx < width and 0 <= my < height:
            grid[my][mx] = ENV_ORE

    for cx, cy in (core_a, core_b):
        for dy in range(-1, 3):
            for dx in range(-1, 3):
                xx, yy = cx + dx, cy + dy
                if 0 <= xx < width and 0 <= yy < height:
                    if dx in (0, 1) and dy in (0, 1):
                        grid[yy][xx] = ENV_EMPTY
                    elif grid[yy][xx] == ENV_WALL:
                        grid[yy][xx] = ENV_EMPTY

    rows = b"".join(_len_delim(3, encode_tile_row(grid[y])) for y in range(height))
    cores = (
        _len_delim(4, encode_core(1, 0, core_a[0], core_a[1]))
        + _len_delim(4, encode_core(2, 1, core_b[0], core_b[1]))
    )
    return _int32(1, width) + _int32(2, height) + rows + cores + _int32(5, 0)


def main() -> None:
    out = Path(__file__).resolve().parent / "maps"
    out.mkdir(exist_ok=True)
    path = out / "test_arena.map26"
    path.write_bytes(build_map())
    print("wrote", path, "bytes", path.stat().st_size)


if __name__ == "__main__":
    main()
