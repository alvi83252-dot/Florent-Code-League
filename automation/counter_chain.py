"""Re-derive the Core-defence chain from replays, with no instrumentation.

I49 retracted every in-bot counter figure this project had: a probe that
snapshots a counter to a file costs enough CPU to trip the bot's own
``get_cpu_time_elapsed`` guards, so it changes the game it is measuring.  Three
variants over identical code returned 88, 77, 28 and 0 elected responses.

A replay is written by the engine.  It perturbs nothing, it already exists for
real ranked games against real opponents, and it carries every fact the
question needs: turret placements with turn and position, removals with turn,
and per-turret fire events.

The question it answers is which stage of the defence actually fails:

* **acquisition** -- we never build the counter-turret.  Then our home turret
  count is low and everything tactical is downstream of a budget problem.
* **retention / utilisation** -- we build it, and it dies fast or never fires.
  Then affordability was never the binding constraint at all.

Usage:

    python3.13 automation/counter_chain.py real_matches --sides sides.json \
        --min-version 46 --type ladder --json out.json

``--sides`` is ``{"sides": {match_id: our_seat}, "meta": {...}}``, built from
``fcode match list --mine --json``; replays are named ``<match_id>_game_N``.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test_support"))

from replay_report import fields, message, parse_entity, parse_map, position, scalar  # noqa: E402

TURRETS = ("gunner", "sentinel")
# Chebyshev band that counts as "at a Core".  The ranked siege profile is
# quoted at 4 and 8; 8 is the band in which the first enemy turret appears by
# median turn 17 in 99 of 100 games.
HOME_BAND = 8
# How long after an enemy turret appears near our Core a turret of ours counts
# as an answer to it.
RESPONSE_WINDOW = 30


def chebyshev(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def footprint(pos: tuple[int, int]) -> tuple[tuple[int, int], ...]:
    x, y = pos
    return ((x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1))


def core_distance(where: tuple[int, int], core: tuple[int, int]) -> int:
    return min(chebyshev(where, tile) for tile in footprint(core))


def scan(path: Path) -> dict[str, Any] | None:
    """Decode one replay into a per-turret life history."""

    replay = path.read_bytes()
    map_data: bytes | None = None
    turns: list[bytes] = []
    winner: int | None = None
    for number, wire, value in fields(replay):
        if number == 1 and wire == 2:
            map_data = bytes(value)
        elif number == 3 and wire == 2:
            turns.append(bytes(value))
        elif number == 4 and wire == 0:
            winner = int(value)
    if map_data is None:
        return None

    parsed = parse_map(map_data)
    cores = {int(c["team"]): tuple(c["position"]) for c in parsed["cores"] if c["position"]}
    if len(cores) != 2:
        return None

    live: dict[int, dict[str, Any]] = {}
    at: dict[tuple[int, int], int] = {}
    # Builder presence: turns spent within HOME_BAND of each Core.  A gate
    # cannot be the binding constraint on a decision that is never reached, so
    # before blaming permission, measure arrival.
    presence = {0: 0, 1: 0}
    arrival: dict[int, int | None] = {0: None, 1: None}
    builder_turns = {0: 0, 1: 0}
    turrets: list[dict[str, Any]] = []
    core_hp = {0: 500, 1: 500}
    core_ids = {int(c["id"]): int(c["team"]) for c in parsed["cores"]}

    for turn, payload in enumerate(turns):
        for number, wire, value in fields(payload):
            if number != 1 or wire != 2:
                continue
            for kind, update_wire, update_value in fields(bytes(value)):
                if update_wire != 2:
                    continue
                body = bytes(update_value)
                if kind == 1:  # PlaceEntity
                    raw = message(body, 1)
                    if raw is None:
                        continue
                    entity = parse_entity(raw)
                    entity_id = int(entity["id"])
                    if entity_id in live or entity["position"] is None:
                        continue
                    kind_name = str(entity["type"])
                    record = {
                        "id": entity_id,
                        "team": int(entity["team"]),
                        "type": kind_name,
                        "pos": tuple(entity["position"]),
                        "born": turn,
                        "died": None,
                        "fires": 0,
                    }
                    live[entity_id] = record
                    if kind_name in TURRETS:
                        at[record["pos"]] = entity_id
                        turrets.append(record)
                elif kind == 3:  # RemoveEntity
                    record = live.pop(scalar(body, 1), None)
                    if record is not None:
                        record["died"] = turn
                        if record["type"] in TURRETS:
                            at.pop(record["pos"], None)
                elif kind == 5:  # UpdateHp
                    entity_id = scalar(body, 1)
                    if entity_id in core_ids:
                        delta = scalar(body, 2) & 0xFFFFFFFF
                        if delta >= 1 << 31:
                            delta -= 1 << 32
                        core_hp[core_ids[entity_id]] += delta
                elif kind == 2:  # MoveBuilderBot
                    record = live.get(scalar(body, 1))
                    if record is not None:
                        moved = position(message(body, 2))
                        if moved is not None:
                            record["pos"] = tuple(moved)
                elif kind == 12:  # FireTurret
                    origin = position(message(body, 1))
                    if origin is None:
                        continue
                    holder = at.get(tuple(origin))
                    if holder is not None and holder in live:
                        live[holder]["fires"] += 1

        # Sample presence once per turn, after this turn's moves are applied.
        for record in live.values():
            if record["type"] != "builder":
                continue
            team = record["team"]
            builder_turns[team] += 1
            enemy_core = cores[1 - team]
            own_core = cores[team]
            # "Present" must mean *at their base*, not merely within eight
            # tiles of it.  On a 10x10 board the two Cores are themselves
            # inside that radius, so a distance test alone counts a Builder
            # standing on its own spawn ring as besieging -- which reported
            # 32% presence and a median arrival of turn 4.
            near = core_distance(record["pos"], enemy_core)
            if near <= HOME_BAND and near < core_distance(record["pos"], own_core):
                presence[team] += 1
                if arrival[team] is None:
                    arrival[team] = turn

    end = len(turns)
    for record in turrets:
        record["life"] = (record["died"] if record["died"] is not None else end) - record["born"]
        record["survived"] = record["died"] is None
    return {
        "file": path.name,
        "turns": end,
        "winner": winner,
        "cores": cores,
        "turrets": turrets,
        "core_hp": core_hp,
        "presence": presence,
        "arrival": arrival,
        "builder_turns": builder_turns,
    }


def classify(game: dict[str, Any], our_team: int) -> dict[str, Any]:
    """Split every turret into home defence and siege, from our point of view."""

    cores = game["cores"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turret in game["turrets"]:
        team = turret["team"]
        own_core = cores[team]
        enemy_core = cores[1 - team]
        side = "our" if team == our_team else "their"
        near_own = core_distance(turret["pos"], own_core) <= HOME_BAND
        near_enemy = core_distance(turret["pos"], enemy_core) <= HOME_BAND
        # A turret can only be near one Core on any real map; prefer the
        # nearer one when a tiny board makes both true.
        if near_own and near_enemy:
            near_own = core_distance(turret["pos"], own_core) <= core_distance(
                turret["pos"], enemy_core
            )
            near_enemy = not near_own
        if near_own:
            groups[f"{side}_home"].append(turret)
        elif near_enemy:
            groups[f"{side}_siege"].append(turret)
        else:
            groups[f"{side}_field"].append(turret)

    # Did an enemy turret appearing near our Core get answered by one of ours?
    besiegers = sorted(groups["their_siege"], key=lambda t: t["born"])
    defenders = sorted(groups["our_home"], key=lambda t: t["born"])
    answered = 0
    used: set[int] = set()
    for besieger in besiegers:
        for defender in defenders:
            if defender["id"] in used:
                continue
            if besieger["born"] <= defender["born"] <= besieger["born"] + RESPONSE_WINDOW:
                used.add(defender["id"])
                answered += 1
                break
    presence = game["presence"]
    builder_turns = game["builder_turns"]
    arrival = game["arrival"]
    return {
        "our_presence": presence[our_team],
        "their_presence": presence[1 - our_team],
        "our_builder_turns": builder_turns[our_team],
        "their_builder_turns": builder_turns[1 - our_team],
        "our_arrival": arrival[our_team],
        "their_arrival": arrival[1 - our_team],
        "groups": groups,
        "besiegers": len(besiegers),
        "answered": answered,
        "won": game["winner"] == our_team,
        "our_core_destroyed": game["core_hp"][our_team] <= 0,
        "turns": game["turns"],
    }


def stats(turrets: list[dict[str, Any]]) -> dict[str, Any]:
    if not turrets:
        return {"n": 0}
    lives = [t["life"] for t in turrets]
    fires = [t["fires"] for t in turrets]
    return {
        "n": len(turrets),
        "median_life": round(statistics.median(lives), 1),
        "mean_life": round(statistics.mean(lives), 1),
        "ever_fired": round(sum(1 for f in fires if f > 0) / len(fires), 3),
        "median_shots": round(statistics.median(fires), 1),
        "mean_shots": round(statistics.mean(fires), 2),
        "survived_to_end": round(sum(t["survived"] for t in turrets) / len(turrets), 3),
    }


def aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    pooled: dict[str, list[dict[str, Any]]] = defaultdict(list)
    per_game: Counter[str] = Counter()
    for record in records:
        for key, turrets in record["groups"].items():
            pooled[key].extend(turrets)
            per_game[key] += len(turrets)
    n = max(1, len(records))
    # Games we win run far longer than games we lose, so a per-game count
    # rewards simply surviving.  Rate per 100 turns removes that confound --
    # the exact trap I45 records as having misled this project twice.
    total_turns = max(1, sum(r["turns"] for r in records))
    out: dict[str, Any] = {"games": len(records)}
    for key in ("our_home", "their_home", "our_siege", "their_siege", "our_field", "their_field"):
        out[key] = stats(pooled[key])
        out[key]["per_game"] = round(per_game[key] / n, 2)
        out[key]["per_100_turns"] = round(100 * per_game[key] / total_turns, 2)
    for key in ("our_presence", "their_presence", "our_builder_turns",
                "their_builder_turns"):
        out[key] = round(sum(r[key] for r in records) / n, 1)
    out["our_presence_share"] = round(
        out["our_presence"] / max(1, out["our_builder_turns"]), 4)
    out["their_presence_share"] = round(
        out["their_presence"] / max(1, out["their_builder_turns"]), 4)
    for side in ("our", "their"):
        got = [r[f"{side}_arrival"] for r in records if r[f"{side}_arrival"] is not None]
        out[f"{side}_arrival_median"] = round(statistics.median(got), 1) if got else None
        out[f"{side}_arrival_games"] = round(len(got) / n, 3)
    besiegers = sum(r["besiegers"] for r in records)
    out["besiegers_per_game"] = round(besiegers / n, 2)
    out["answered_share"] = round(
        sum(r["answered"] for r in records) / besiegers, 3
    ) if besiegers else None
    out["our_core_destroyed_rate"] = round(
        sum(r["our_core_destroyed"] for r in records) / n, 3
    )
    out["win_rate"] = round(sum(r["won"] for r in records) / n, 3)
    out["median_turns"] = round(statistics.median([r["turns"] for r in records]), 1)
    out["mean_turns"] = round(statistics.mean([r["turns"] for r in records]), 1)
    return out


def render(title: str, summary: dict[str, Any]) -> str:
    lines = [
        f"{title}  ({summary['games']} games, win rate {summary['win_rate']:.1%}, "
        f"median {summary['median_turns']:.0f} turns)",
        "",
    ]
    lines.append(
        f"{'':<26}{'ours':>10}{'theirs':>10}      {'ours':>10}{'theirs':>10}"
    )
    lines.append(f"{'':<26}{'HOME defence':>20}      {'SIEGE of the other Core':>20}")
    rows = (
        ("planted per game", "per_game", "{:.2f}"),
        ("planted per 100 turns", "per_100_turns", "{:.2f}"),
        ("median lifetime, turns", "median_life", "{:.0f}"),
        ("ever fired a shot", "ever_fired", "{:.1%}"),
        ("mean shots each", "mean_shots", "{:.1f}"),
        ("alive at the end", "survived_to_end", "{:.1%}"),
    )
    for label, key, fmt in rows:
        def cell(group: str) -> str:
            value = summary[group].get(key)
            return "-" if value is None else fmt.format(value)

        lines.append(
            f"{label:<26}{cell('our_home'):>10}{cell('their_home'):>10}      "
            f"{cell('our_siege'):>10}{cell('their_siege'):>10}"
        )
    lines.append("")
    lines.append(f"enemy turrets at our Core   {summary['besiegers_per_game']:.2f}/game")
    share = summary["answered_share"]
    lines.append(
        "answered within "
        f"{RESPONSE_WINDOW} turns   " + ("-" if share is None else f"{share:.1%}")
    )
    lines.append(f"our Core destroyed          {summary['our_core_destroyed_rate']:.1%}")
    lines.append("")
    lines.append("Builder presence at the OTHER side's Core (within 8 tiles)")
    lines.append(f"{'':<26}{'ours':>12}{'theirs':>12}")
    lines.append(f"{'builder-turns spent there':<26}"
                 f"{summary['our_presence']:>12.1f}{summary['their_presence']:>12.1f}")
    lines.append(f"{'as a share of all turns':<26}"
                 f"{summary['our_presence_share']:>11.2%}{summary['their_presence_share']:>12.2%}")
    lines.append(f"{'first arrival, median turn':<26}"
                 f"{str(summary['our_arrival_median']):>12}{str(summary['their_arrival_median']):>12}")
    lines.append(f"{'games with any arrival':<26}"
                 f"{summary['our_arrival_games']:>11.1%}{summary['their_arrival_games']:>12.1%}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--sides", type=Path, required=True)
    parser.add_argument("--min-version", type=int, default=0)
    parser.add_argument("--type", choices=("ladder", "unrated"), default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()

    book = json.loads(args.sides.read_text())
    sides = book["sides"]
    meta = book.get("meta", {})

    replays = sorted(args.root.rglob("*.replay26"))
    records: list[dict[str, Any]] = []
    split: dict[str, list[dict[str, Any]]] = {"won": [], "lost": []}
    seen: set[str] = set()
    for path in replays:
        match_id = path.name.split("_game_")[0]
        if match_id not in sides or path.name in seen:
            continue
        info = meta.get(match_id, {})
        if args.type and info.get("type") != args.type:
            continue
        if info.get("our_version", 0) < args.min_version:
            continue
        game = scan(path)
        if game is None:
            continue
        seen.add(path.name)
        record = classify(game, sides[match_id])
        record["opponent"] = info.get("opponent")
        records.append(record)
        split["won" if record["won"] else "lost"].append(record)
        if args.limit and len(records) >= args.limit:
            break

    if not records:
        print("no replays matched", file=sys.stderr)
        return 1

    overall = aggregate(records)
    print(render("ALL GAMES", overall))
    for key in ("won", "lost"):
        if split[key]:
            print()
            print(render(f"GAMES WE {key.upper()}", aggregate(split[key])))
    if args.json:
        args.json.write_text(json.dumps({
            "overall": overall,
            "won": aggregate(split["won"]) if split["won"] else None,
            "lost": aggregate(split["lost"]) if split["lost"] else None,
        }, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
