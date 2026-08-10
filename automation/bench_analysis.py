"""Deep-analyse a ranker cohort: what we do, what they do, and where it diverges.

Takes the report directories written by ``top_ten.py``/``ladder_bench.py``,
re-parses the matching replays in full (the stored reports are compacted and
drop the per-turn timeline), and emits both a JSON dump and a readable summary.

    python3.13 automation/bench_analysis.py analysis_data/bench_v26_p1 \
        analysis_data/bench_v26_p2 --json analysis_data/bench_v26/analysis.json

Everything is reported as *ours vs theirs* on the same game, so map and seat
effects cancel.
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

from replay_report import parse_replay  # noqa: E402

MILESTONES = (25, 50, 75, 100, 150, 200, 300, 500)
KINDS = ("builder", "harvester", "conveyor", "splitter", "barrier", "gunner", "sentinel", "launcher")


def median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def load_games(report_roots: list[Path]) -> list[dict[str, Any]]:
    games = []
    for root in report_roots:
        for report_path in sorted(root.glob("*_game_*.json")):
            try:
                meta = json.loads(report_path.read_text())
            except json.JSONDecodeError:
                continue
            replay = meta.get("replay_path")
            if not replay:
                # top_ten stores the replay beside the match id; recover it.
                match_id = meta.get("match_id")
                number = meta.get("game_number")
                candidates = list(
                    (ROOT / "real_matches").glob(f"**/{match_id}/game_{number}.replay26")
                )
                replay = str(candidates[0]) if candidates else None
            if not replay or not Path(replay).is_file():
                continue
            try:
                full = parse_replay(Path(replay))
            except Exception:
                continue
            ours = meta.get("own_replay_team")
            if ours not in (0, 1):
                continue
            games.append({"meta": meta, "full": full, "ours": ours, "theirs": 1 - ours})
    return games


def side_counts(full: dict[str, Any], key: str, team: int) -> dict[str, int]:
    value = full.get(key) or [{}, {}]
    return value[team] if team < len(value) else {}


def analyse(games: list[dict[str, Any]]) -> dict[str, Any]:
    overall = {"games": len(games), "wins": 0, "losses": 0}
    per_opponent: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"games": 0, "wins": 0, "rank": None, "maps": Counter(), "their_style": Counter()}
    )
    per_map: dict[str, dict[str, int]] = defaultdict(lambda: {"games": 0, "wins": 0})
    firsts: dict[str, dict[str, list[int]]] = {"ours": defaultdict(list), "theirs": defaultdict(list)}
    placed: dict[str, Counter] = {"ours": Counter(), "theirs": Counter()}
    removed: dict[str, Counter] = {"ours": Counter(), "theirs": Counter()}
    final: dict[str, Counter] = {"ours": Counter(), "theirs": Counter()}
    fires = {"ours": [], "theirs": []}
    collected = {"ours": [], "theirs": []}
    curves: dict[str, dict[int, list[int]]] = {
        "ours": defaultdict(list),
        "theirs": defaultdict(list),
    }
    entities_at: dict[str, dict[int, list[int]]] = {
        "ours": defaultdict(list),
        "theirs": defaultdict(list),
    }
    distances: dict[str, dict[str, list[int]]] = {
        "ours": defaultdict(list),
        "theirs": defaultdict(list),
    }
    lifetimes: dict[str, dict[str, list[int]]] = {
        "ours": defaultdict(list),
        "theirs": defaultdict(list),
    }
    death_turn: dict[str, dict[str, list[int]]] = {
        "ours": defaultdict(list),
        "theirs": defaultdict(list),
    }
    turns: list[int] = []
    core_damage = {"ours": [], "theirs": []}
    win_turns: list[int] = []
    loss_turns: list[int] = []

    for game in games:
        meta, full, ours, theirs = game["meta"], game["full"], game["ours"], game["theirs"]
        won = full.get("winner") == ours
        overall["wins" if won else "losses"] += 1
        turns.append(full.get("turns") or 0)
        (win_turns if won else loss_turns).append(full.get("turns") or 0)

        name = meta.get("opponent_team_name") or "unknown"
        bucket = per_opponent[name]
        bucket["games"] += 1
        bucket["wins"] += int(won)
        bucket["rank"] = meta.get("opponent_rank") or bucket["rank"]
        map_name = meta.get("map_name") or (full.get("map") or {}).get("name") or "?"
        bucket["maps"][map_name] += 1
        per_map[map_name]["games"] += 1
        per_map[map_name]["wins"] += int(won)

        for label, team in (("ours", ours), ("theirs", theirs)):
            for kind, turn in side_counts(full, "first_placement", team).items():
                firsts[label][kind].append(turn)
            placed[label].update(side_counts(full, "placements", team))
            removed[label].update(side_counts(full, "removals", team))
            final[label].update(side_counts(full, "final_counts", team))
            shots = full.get("fires") or [0, 0]
            fires[label].append(shots[team] if team < len(shots) else 0)
            players = full.get("players") or [{}, {}]
            collected[label].append((players[team] or {}).get("titanium_collected", 0))
            damage = full.get("first_core_damage") or [None, None]
            if damage[team] is not None:
                core_damage[label].append(damage[team])

        for entry in full.get("timeline") or []:
            turn = entry.get("turn")
            if turn not in MILESTONES:
                continue
            for label, team in (("ours", ours), ("theirs", theirs)):
                players = entry.get("players") or []
                counts = entry.get("counts") or []
                if team < len(players):
                    curves[label][turn].append((players[team] or {}).get("titanium_collected", 0))
                if team < len(counts):
                    entities_at[label][turn].append(sum((counts[team] or {}).values()))

        # Where each side puts its structures. A turret built far from home is
        # an offensive platform; one built close is a garrison. This separates
        # "we built turrets" from "our turrets lived long enough to shoot".
        cores = {c.get("team"): c.get("position") for c in (full.get("map") or {}).get("cores", [])}
        for label, team in (("ours", ours), ("theirs", theirs)):
            home = cores.get(team)
            if not home:
                continue
            for event in full.get("placement_events") or []:
                if event.get("team") != team:
                    continue
                spot = event.get("position")
                if not spot:
                    continue
                gap = abs(spot[0] - home[0]) + abs(spot[1] - home[1])
                distances[label][event.get("type", "?")].append(gap)

        # How long a structure lasts once built, and when it dies. A short
        # lifetime means it was built into a losing position, not that too
        # few were built.
        born = {
            event.get("id"): (event.get("turn"), event.get("team"), event.get("type"))
            for event in full.get("placement_events") or []
        }
        for event in full.get("removal_events") or []:
            start = born.get(event.get("id"))
            if not start or start[1] != event.get("team"):
                continue
            label = "ours" if event.get("team") == ours else "theirs"
            kind = event.get("type", "?")
            lifetimes[label][kind].append((event.get("turn") or 0) - (start[0] or 0))
            death_turn[label][kind].append(event.get("turn") or 0)

        # Style fingerprint: what share of their build was military.
        their_placed = side_counts(full, "placements", theirs)
        military = sum(their_placed.get(k, 0) for k in ("gunner", "sentinel", "launcher"))
        economy = sum(their_placed.get(k, 0) for k in ("harvester", "conveyor", "splitter"))
        bucket["their_style"]["military"] += military
        bucket["their_style"]["economy"] += economy
        bucket["their_style"]["barrier"] += their_placed.get("barrier", 0)

    def per_game(counter: Counter) -> dict[str, float]:
        return {k: round(v / max(1, len(games)), 2) for k, v in sorted(counter.items())}

    opponents = []
    for name, bucket in sorted(per_opponent.items(), key=lambda kv: (kv[1]["rank"] or 99, kv[0])):
        style = bucket["their_style"]
        opponents.append(
            {
                "team": name,
                "rank": bucket["rank"],
                "games": bucket["games"],
                "wins": bucket["wins"],
                "win_rate": round(bucket["wins"] / bucket["games"], 2) if bucket["games"] else 0,
                "their_military_per_game": round(style["military"] / max(1, bucket["games"]), 1),
                "their_economy_per_game": round(style["economy"] / max(1, bucket["games"]), 1),
                "their_barriers_per_game": round(style["barrier"] / max(1, bucket["games"]), 1),
            }
        )

    return {
        "overall": {
            **overall,
            "win_rate": round(overall["wins"] / len(games), 3) if games else 0,
            "median_turns": median([float(t) for t in turns]),
            "median_turns_won": median([float(t) for t in win_turns]),
            "median_turns_lost": median([float(t) for t in loss_turns]),
        },
        "titanium": {
            "ours": median([float(v) for v in collected["ours"]]),
            "theirs": median([float(v) for v in collected["theirs"]]),
        },
        "collected_curve": {
            str(turn): {
                "ours": median([float(v) for v in curves["ours"].get(turn, [])]),
                "theirs": median([float(v) for v in curves["theirs"].get(turn, [])]),
            }
            for turn in MILESTONES
        },
        "entities_curve": {
            str(turn): {
                "ours": median([float(v) for v in entities_at["ours"].get(turn, [])]),
                "theirs": median([float(v) for v in entities_at["theirs"].get(turn, [])]),
            }
            for turn in MILESTONES
        },
        "first_placement_median": {
            label: {kind: median([float(v) for v in values]) for kind, values in sorted(side.items())}
            for label, side in firsts.items()
        },
        "placed_per_game": {label: per_game(counter) for label, counter in placed.items()},
        "removed_per_game": {label: per_game(counter) for label, counter in removed.items()},
        "final_per_game": {label: per_game(counter) for label, counter in final.items()},
        "retention": {
            label: {
                kind: round(
                    1 - removed[label].get(kind, 0) / placed[label][kind], 2
                )
                for kind in KINDS
                if placed[label].get(kind)
            }
            for label in ("ours", "theirs")
        },
        "lifetime_median": {
            label: {kind: median([float(v) for v in vals]) for kind, vals in sorted(side.items())}
            for label, side in lifetimes.items()
        },
        "death_turn_median": {
            label: {kind: median([float(v) for v in vals]) for kind, vals in sorted(side.items())}
            for label, side in death_turn.items()
        },
        "placement_distance_median": {
            label: {
                kind: median([float(v) for v in values])
                for kind, values in sorted(side.items())
            }
            for label, side in distances.items()
        },
        "fires_median": {label: median([float(v) for v in values]) for label, values in fires.items()},
        "first_core_damage_median": {
            label: median([float(v) for v in values]) for label, values in core_damage.items()
        },
        "per_opponent": opponents,
        "per_map": {
            name: {**stats, "win_rate": round(stats["wins"] / stats["games"], 2)}
            for name, stats in sorted(per_map.items())
        },
    }


def render(report: dict[str, Any]) -> str:
    out = []
    o = report["overall"]
    out.append(
        f"games {o['games']}  W{o['wins']} L{o['losses']}  ({o['win_rate']:.1%})  "
        f"median turns {o['median_turns']} (won {o['median_turns_won']}, lost {o['median_turns_lost']})"
    )
    out.append(f"titanium collected  ours {report['titanium']['ours']}  theirs {report['titanium']['theirs']}")
    out.append("")
    out.append("collected by turn      " + "  ".join(f"{t:>7}" for t in MILESTONES))
    for label in ("ours", "theirs"):
        row = "  ".join(
            f"{(report['collected_curve'][str(t)][label] or 0):>7.0f}" for t in MILESTONES
        )
        out.append(f"  {label:<20} {row}")
    out.append("entities by turn       " + "  ".join(f"{t:>7}" for t in MILESTONES))
    for label in ("ours", "theirs"):
        row = "  ".join(f"{(report['entities_curve'][str(t)][label] or 0):>7.1f}" for t in MILESTONES)
        out.append(f"  {label:<20} {row}")
    out.append("")
    out.append("first placement (median turn)")
    kinds = sorted(
        set(report["first_placement_median"]["ours"]) | set(report["first_placement_median"]["theirs"])
    )
    out.append("  kind        ours  theirs")
    for kind in kinds:
        a = report["first_placement_median"]["ours"].get(kind)
        b = report["first_placement_median"]["theirs"].get(kind)
        out.append(f"  {kind:<11} {str(a):>5} {str(b):>7}")
    out.append("")
    out.append("per game: placed / removed / final, and retention")
    out.append("  kind         ours placed  removed  final  keep | theirs placed  removed  final  keep")
    for kind in KINDS:
        op = report["placed_per_game"]["ours"].get(kind, 0)
        orm = report["removed_per_game"]["ours"].get(kind, 0)
        of = report["final_per_game"]["ours"].get(kind, 0)
        ok = report["retention"]["ours"].get(kind)
        tp = report["placed_per_game"]["theirs"].get(kind, 0)
        trm = report["removed_per_game"]["theirs"].get(kind, 0)
        tf = report["final_per_game"]["theirs"].get(kind, 0)
        tk = report["retention"]["theirs"].get(kind)
        if not op and not tp:
            continue
        out.append(
            f"  {kind:<11} {op:>11.1f} {orm:>8.1f} {of:>6.1f} {str(ok):>5} |"
            f" {tp:>13.1f} {trm:>8.1f} {tf:>6.1f} {str(tk):>5}"
        )
    out.append("")
    out.append("median lifetime once built (turns), and median turn of death")
    out.append("  kind        ours life  died | theirs life  died")
    for kind in KINDS:
        a = report["lifetime_median"]["ours"].get(kind)
        ad = report["death_turn_median"]["ours"].get(kind)
        b = report["lifetime_median"]["theirs"].get(kind)
        bd = report["death_turn_median"]["theirs"].get(kind)
        if a is None and b is None:
            continue
        out.append(f"  {kind:<11} {str(a):>9} {str(ad):>5} | {str(b):>10} {str(bd):>5}")
    out.append("")
    out.append("median distance from own core when placed")
    out.append("  kind        ours  theirs")
    for kind in KINDS:
        a = report["placement_distance_median"]["ours"].get(kind)
        b = report["placement_distance_median"]["theirs"].get(kind)
        if a is None and b is None:
            continue
        out.append(f"  {kind:<11} {str(a):>5} {str(b):>7}")
    out.append("")
    out.append(f"turret fires (median)  ours {report['fires_median']['ours']}  theirs {report['fires_median']['theirs']}")
    out.append(
        f"first core damage      ours {report['first_core_damage_median']['ours']}"
        f"  theirs {report['first_core_damage_median']['theirs']}"
    )
    out.append("")
    out.append("per opponent")
    out.append("  rank team                             games  W  rate | their mil / eco / barriers per game")
    for entry in report["per_opponent"]:
        out.append(
            f"  {str(entry['rank']):>4} {entry['team'][:32]:<32} {entry['games']:>5} {entry['wins']:>2}"
            f"  {entry['win_rate']:.0%} | {entry['their_military_per_game']:>5.1f}"
            f" / {entry['their_economy_per_game']:>5.1f} / {entry['their_barriers_per_game']:>5.1f}"
        )
    out.append("")
    out.append("per map")
    for name, stats in report["per_map"].items():
        out.append(f"  {name:<16} {stats['wins']:>2}/{stats['games']:<3} {stats['win_rate']:.0%}")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report_roots", nargs="+", type=Path)
    parser.add_argument("--json", type=Path)
    arguments = parser.parse_args()
    games = load_games([p.resolve() for p in arguments.report_roots])
    if not games:
        print("no games found", file=sys.stderr)
        return 1
    report = analyse(games)
    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps(report, indent=1) + "\n")
    print(render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
