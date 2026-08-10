"""Small dependency-free reporter for Florent ``.replay26`` files.

It decodes only the stable replay fields needed for strategy diagnostics:
map/Core metadata, entity placements/removals, player resources, Core damage,
and turret fire.  It deliberately does not depend on the visualiser or the
competition runtime, so local replay comparisons stay reproducible.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterator


TYPE_FIELDS = {
    10: "builder",
    11: "conveyor",
    12: "splitter",
    15: "harvester",
    18: "barrier",
    20: "core",
    21: "gunner",
    22: "sentinel",
    24: "launcher",
}


def read_varint(data: bytes, index: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        byte = data[index]
        index += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, index
        shift += 7


def fields(data: bytes) -> Iterator[tuple[int, int, int | bytes]]:
    index = 0
    while index < len(data):
        tag, index = read_varint(data, index)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, index = read_varint(data, index)
        elif wire == 1:
            value = data[index : index + 8]
            index += 8
        elif wire == 2:
            length, index = read_varint(data, index)
            value = data[index : index + length]
            index += length
        elif wire == 5:
            value = data[index : index + 4]
            index += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire}")
        yield number, wire, value


def scalar(data: bytes, wanted: int, default: int = 0) -> int:
    for number, wire, value in fields(data):
        if number == wanted and wire == 0:
            return int(value)
    return default


def message(data: bytes, wanted: int) -> bytes | None:
    for number, wire, value in fields(data):
        if number == wanted and wire == 2:
            return bytes(value)
    return None


def position(data: bytes | None) -> tuple[int, int] | None:
    if data is None:
        return None
    return scalar(data, 1), scalar(data, 2)


def parse_entity(data: bytes) -> dict[str, int | str | tuple[int, int] | None]:
    entity: dict[str, int | str | tuple[int, int] | None] = {
        "id": scalar(data, 1),
        "team": scalar(data, 2),
        "position": position(message(data, 3)),
        "hp": scalar(data, 4),
        "max_hp": scalar(data, 5),
        "type": "unknown",
    }
    for number, wire, _ in fields(data):
        if wire == 2 and number in TYPE_FIELDS:
            entity["type"] = TYPE_FIELDS[number]
            break
    return entity


def parse_player(data: bytes) -> dict[str, int]:
    return {
        "titanium": scalar(data, 1),
        "resources_collected": scalar(data, 3),
        "titanium_collected": scalar(data, 4),
        "ammo": scalar(data, 7),
    }


def parse_map(data: bytes) -> dict[str, object]:
    cores: list[dict[str, object]] = []
    for number, wire, value in fields(data):
        if number != 4 or wire != 2:
            continue
        core = bytes(value)
        cores.append(
            {
                "id": scalar(core, 1),
                "team": scalar(core, 2),
                "position": position(message(core, 3)),
            }
        )
    return {"width": scalar(data, 1), "height": scalar(data, 2), "cores": cores}


def parse_replay(path: Path) -> dict[str, object]:
    replay = path.read_bytes()
    map_data: bytes | None = None
    turns: list[bytes] = []
    winner = 0
    winner_seen = False
    for number, wire, value in fields(replay):
        if number == 1 and wire == 2:
            map_data = bytes(value)
        elif number == 3 and wire == 2:
            turns.append(bytes(value))
        elif number == 4 and wire == 0:
            winner = int(value)
            winner_seen = True
    if map_data is None:
        raise ValueError(f"{path}: replay has no map")

    entities: dict[int, dict[str, int | str | tuple[int, int] | None]] = {}
    players = [{"titanium": 500, "resources_collected": 0, "titanium_collected": 0, "ammo": 0} for _ in range(2)]
    placements: list[Counter[str]] = [Counter(), Counter()]
    removals: list[Counter[str]] = [Counter(), Counter()]
    first_placement: list[dict[str, int]] = [dict(), dict()]
    first_core_damage: list[int | None] = [None, None]
    fires: list[int] = [0, 0]
    placement_events: list[dict[str, object]] = []
    removal_events: list[dict[str, object]] = []
    timeline: list[dict[str, object]] = []
    # The replay stream may re-emit ``PlaceEntity`` for an existing id as a
    # state snapshot.  Count construction only once per entity id while still
    # replacing the live snapshot below so movement/removal decoding remains
    # correct.
    placed_entity_ids: set[int] = set()

    # Cores are never announced by PlaceEntity -- they exist from turn zero and
    # only appear in the map header.  Without seeding them here their UpdateHp
    # events are dropped, so first_core_damage and core_hp_timeline stay empty
    # and the one thing that decides most games is invisible.
    parsed_map = parse_map(map_data)
    core_ids: dict[int, int] = {}
    for core in parsed_map.get("cores", []):  # type: ignore[union-attr]
        core_id = int(core["id"])
        team = int(core["team"])
        entities[core_id] = {
            "id": core_id,
            "team": team,
            "type": "core",
            "position": core["position"],
            "hp": 500,
        }
        placed_entity_ids.add(core_id)
        core_ids[team] = core_id
    core_hp_timeline: list[list[tuple[int, int]]] = [[], []]

    for turn_number, turn in enumerate(turns):
        for number, wire, value in fields(turn):
            if number != 1 or wire != 2:
                continue
            update = bytes(value)
            for kind, update_wire, update_value in fields(update):
                if update_wire != 2:
                    continue
                payload = bytes(update_value)
                if kind == 1:  # PlaceEntity
                    raw_entity = message(payload, 1)
                    if raw_entity is None:
                        continue
                    entity = parse_entity(raw_entity)
                    entity_id = int(entity["id"])
                    team = int(entity["team"])
                    entity_type = str(entity["type"])
                    entities[entity_id] = entity
                    if entity_id not in placed_entity_ids:
                        placed_entity_ids.add(entity_id)
                        placements[team][entity_type] += 1
                        first_placement[team].setdefault(entity_type, turn_number)
                        placement_events.append(
                            {
                                "turn": turn_number,
                                "team": team,
                                "id": entity_id,
                                "type": entity_type,
                                "position": entity["position"],
                            }
                        )
                elif kind == 2:  # MoveBuilderBot
                    entity = entities.get(scalar(payload, 1))
                    if entity is not None:
                        entity["position"] = position(message(payload, 2))
                elif kind == 3:  # RemoveEntity
                    entity_id = scalar(payload, 1)
                    entity = entities.pop(entity_id, None)
                    if entity is not None:
                        removals[int(entity["team"])][str(entity["type"])] += 1
                        removal_events.append(
                            {
                                "turn": turn_number,
                                "team": int(entity["team"]),
                                "id": entity_id,
                                "type": str(entity["type"]),
                                "position": entity["position"],
                            }
                        )
                elif kind == 5:  # UpdateHp
                    entity = entities.get(scalar(payload, 1))
                    delta = scalar(payload, 2)
                    # Proto sign-extends a negative int32 across a ten-byte
                    # varint, so the raw value can exceed 2**32 and the old
                    # 32-bit-only fix left damage as a huge positive number --
                    # which silently hid every point of core damage in the
                    # reports. Mask to 32 bits first, then sign-extend.
                    delta &= 0xFFFFFFFF
                    if delta >= 1 << 31:
                        delta -= 1 << 32
                    if entity is not None:
                        entity["hp"] = int(entity["hp"]) + delta
                        if str(entity["type"]) == "core" and delta < 0:
                            team = int(entity["team"])
                            if first_core_damage[team] is None:
                                first_core_damage[team] = turn_number
                            core_hp_timeline[team].append(
                                (turn_number, int(entity["hp"]))
                            )
                elif kind == 6:  # UpdatePlayers
                    raw_players = message(payload, 1)
                    if raw_players is None:
                        continue
                    for team, player_field in enumerate((1, 2)):
                        raw_player = message(raw_players, player_field)
                        if raw_player is not None:
                            players[team] = parse_player(raw_player)
                elif kind == 12:  # FireTurret
                    origin = position(message(payload, 1))
                    if origin is None:
                        continue
                    for entity in entities.values():
                        if entity["position"] == origin:
                            fires[int(entity["team"])] += 1
                            break

        counts = [Counter() for _ in range(2)]
        for entity in entities.values():
            counts[int(entity["team"])][str(entity["type"])] += 1
        timeline.append(
            {
                "turn": turn_number,
                "players": [dict(player) for player in players],
                "counts": [dict(count) for count in counts],
            }
        )

    final_counts = timeline[-1]["counts"] if timeline else [{}, {}]
    return {
        "file": str(path),
        "map": parse_map(map_data),
        "turns": len(turns),
        # NOTE: this is the *zero-based team index* of the winner, verified
        # against the CLI: `fcode run` reporting winner "A" yields 0 here, and
        # team A is index 0.  Comparing it as one-based silently inverts every
        # win/loss split, which is exactly what happened across a whole session
        # of local comparisons.
        "winner": winner if winner_seen else None,
        "players": players,
        "placements": [dict(count) for count in placements],
        "removals": [dict(count) for count in removals],
        "first_placement": first_placement,
        "first_core_damage": first_core_damage,
        "core_hp_timeline": core_hp_timeline,
        "fires": fires,
        "final_counts": final_counts,
        "placement_events": placement_events,
        "removal_events": removal_events,
        "timeline": timeline,
    }


def extract_map(path: Path) -> bytes:
    """Return the raw map protobuf embedded in a replay."""

    for number, wire, value in fields(path.read_bytes()):
        if number == 1 and wire == 2:
            return bytes(value)
    raise ValueError(f"{path}: replay has no map")


def compact(report: dict[str, object]) -> dict[str, object]:
    return {
        key: value
        for key, value in report.items()
        if key not in ("timeline", "placement_events", "removal_events", "core_hp_timeline")
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--extract-maps", type=Path)
    arguments = parser.parse_args()
    if arguments.extract_maps is not None:
        arguments.extract_maps.mkdir(parents=True, exist_ok=True)
        for path in arguments.paths:
            output = arguments.extract_maps / f"{path.stem}.map26"
            output.write_bytes(extract_map(path))
        return
    reports = [parse_replay(path) for path in arguments.paths]
    if arguments.json:
        print(json.dumps([compact(report) for report in reports], indent=2))
        return
    for report in reports:
        print(json.dumps(compact(report), sort_keys=True))


if __name__ == "__main__":
    main()
