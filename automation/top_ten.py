#!/usr/bin/env python3
"""Queue and analyse official unrated matches against a frozen top-ten cohort.

The script deliberately uses only the authenticated ``fcode`` CLI.  It freezes
the top-ten selection at the first run, queues a bounded number of five-game
unrated matches (the platform rate limit is respected by repeated invocations),
downloads completed replays, and writes side-aware reports.  It never uploads
or activates a submission.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from pull_matches import (
    bounded_int,
    compact,
    fcode_environment,
    parse_replay,
    report_metrics,
    run_fcode,
    sha256,
    utc_now,
    write_json,
)


TOP_TEN_SCHEMA = 1


def read_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema": TOP_TEN_SCHEMA, "opponents": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"cannot read {path}: {error}") from error
    if state.get("schema") != TOP_TEN_SCHEMA or not isinstance(state.get("opponents"), list):
        raise RuntimeError(f"unsupported state in {path}; move it aside and retry")
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = utc_now()
    write_json(path, state)


def own_team(fcode: str, project_root: Path) -> str:
    status = run_fcode(fcode, project_root, "status", "--json")
    team = status.get("team") or {}
    team_id = team.get("id")
    if not isinstance(team_id, str) or not team_id:
        raise RuntimeError("the logged-in account is not on an active Fcode team")
    return team_id


def initialise_selection(
    state: dict[str, Any], fcode: str, project_root: Path, team_id: str, count: int
) -> None:
    if state["opponents"]:
        return
    ladder = run_fcode(fcode, project_root, "ladder", "--limit", str(max(25, count + 5)), "--json")
    opponents: list[dict[str, Any]] = []
    for entry in ladder:
        opponent_id = entry.get("teamId")
        if (
            not isinstance(opponent_id, str)
            or opponent_id == team_id
            or entry.get("ladderBanned")
        ):
            continue
        opponents.append(
            {
                "rank": entry.get("_rank"),
                "team_id": opponent_id,
                "team_name": entry.get("teamName", opponent_id),
                "rating": entry.get("rating"),
                "queued_match_id": None,
                "status": "selected",
                "games": {},
            }
        )
        if len(opponents) == count:
            break
    if len(opponents) != count:
        raise RuntimeError(f"only found {len(opponents)} eligible teams for requested top {count}")
    state.update(
        {
            "selected_at": utc_now(),
            "own_team_id": team_id,
            "opponents": opponents,
        }
    )


def queue_matches(
    state: dict[str, Any], fcode: str, project_root: Path, state_path: Path, maximum: int
) -> int:
    """Queue at most ``maximum`` matches, leaving rate-limit pacing external."""

    queued = 0
    for opponent in state["opponents"]:
        if queued >= maximum:
            break
        if opponent.get("queued_match_id"):
            continue
        try:
            response = run_fcode(
                fcode,
                project_root,
                "match",
                "unrated",
                str(opponent["team_id"]),
                "--json",
            )
        except RuntimeError as error:
            opponent["last_error"] = str(error)
            opponent["status"] = "queue_error"
            save_state(state_path, state)
            # A rate limit applies to the account, so do not waste calls on
            # lower-ranked opponents after the first rejected request.
            print(f"queue paused: {error}", file=sys.stderr)
            break
        match_id = response.get("matchId")
        if not isinstance(match_id, str) or not match_id:
            opponent["last_error"] = f"unexpected response: {response}"
            opponent["status"] = "queue_error"
            save_state(state_path, state)
            break
        opponent.update(
            {
                "queued_match_id": match_id,
                "queued_at": utc_now(),
                "status": "queued",
                "last_error": None,
            }
        )
        queued += 1
        save_state(state_path, state)
        print(f"queued rank {opponent['rank']} {opponent['team_name']}: {match_id}")
    return queued


def download_game(
    fcode: str, project_root: Path, match_id: str, game_number: int, destination: Path
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        fcode,
        "match",
        "replay",
        match_id,
        "--game",
        str(game_number),
        "--output",
        str(destination),
    ]
    try:
        subprocess.run(
            command,
            cwd=project_root,
            env=fcode_environment(),
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
    except subprocess.CalledProcessError as error:
        message = (error.stderr or error.stdout or "unknown fcode replay error").strip()
        raise RuntimeError(f"{' '.join(command)} failed: {message}") from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"timed out: {' '.join(command)}") from error
    if not destination.is_file():
        raise RuntimeError(f"Fcode replay command did not create {destination}")


def collect_matches(
    state: dict[str, Any],
    fcode: str,
    project_root: Path,
    state_path: Path,
    replay_root: Path,
    report_root: Path,
) -> int:
    collected = 0
    own_id = str(state["own_team_id"])
    for opponent in state["opponents"]:
        match_id = opponent.get("queued_match_id")
        if not isinstance(match_id, str):
            continue
        details = run_fcode(fcode, project_root, "match", "info", match_id, "--json")
        match = details.get("match") or {}
        opponent["status"] = match.get("status", "unknown")
        if match.get("status") != "complete":
            save_state(state_path, state)
            continue
        replay_team = (
            0
            if match.get("teamAId") == own_id
            else 1
            if match.get("teamBId") == own_id
            else None
        )
        for game in details.get("games", []):
            number = game.get("gameNumber")
            if not isinstance(number, int) or number <= 0:
                continue
            game_key = str(number)
            saved = opponent["games"].get(game_key)
            if saved and Path(str(saved.get("report", ""))).is_file():
                continue
            replay_path = replay_root / match_id / f"game_{number}.replay26"
            if not replay_path.is_file():
                download_game(fcode, project_root, match_id, number, replay_path)
            winner_id = game.get("winnerId")
            report = compact(parse_replay(replay_path))
            report.update(
                {
                    "collected_at": utc_now(),
                    "match_id": match_id,
                    "game_number": number,
                    "opponent_rank": opponent.get("rank"),
                    "opponent_team_id": opponent["team_id"],
                    "opponent_team_name": opponent["team_name"],
                    "map_name": game.get("mapName"),
                    "own_team_id": own_id,
                    "own_replay_team": replay_team,
                    "winner_team_id": winner_id,
                    "won": winner_id == own_id if winner_id else None,
                    "replay_sha256": sha256(replay_path),
                }
            )
            report_path = report_root / f"{match_id}_game_{number}.json"
            write_json(report_path, report)
            opponent["games"][game_key] = {
                "replay": str(replay_path),
                "report": str(report_path),
                "collected_at": report["collected_at"],
            }
            collected += 1
            save_state(state_path, state)
    return collected


def mean(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def cohort_diagnostics(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarise strategic signals without treating a missing event as zero."""

    own_harvesters: list[int] = []
    foe_harvesters: list[int] = []
    own_conveyors: list[int] = []
    foe_conveyors: list[int] = []
    own_gunners: list[int] = []
    foe_gunners: list[int] = []
    own_builders: list[int] = []
    foe_builders: list[int] = []
    own_placed_harvesters: list[int] = []
    foe_placed_harvesters: list[int] = []
    own_placed_conveyors: list[int] = []
    foe_placed_conveyors: list[int] = []
    own_placed_gunners: list[int] = []
    foe_placed_gunners: list[int] = []
    own_sentinels: list[int] = []
    foe_sentinels: list[int] = []
    own_final_harvesters: list[int] = []
    foe_final_harvesters: list[int] = []
    own_final_conveyors: list[int] = []
    foe_final_conveyors: list[int] = []
    own_final_gunners: list[int] = []
    foe_final_gunners: list[int] = []
    collection_margins: list[int] = []
    fire_margins: list[int] = []
    premature_gunners = 0
    own_core_hits = 0
    for report in reports:
        team = report.get("own_replay_team")
        first = report.get("first_placement")
        fires = report.get("fires")
        if not isinstance(team, int) or team not in (0, 1):
            continue
        foe = 1 - team
        if isinstance(first, list) and len(first) == 2:
            own_first, foe_first = first[team], first[foe]
            if isinstance(own_first, dict) and isinstance(foe_first, dict):
                for values, source, key in (
                    (own_harvesters, own_first, "harvester"),
                    (foe_harvesters, foe_first, "harvester"),
                    (own_conveyors, own_first, "conveyor"),
                    (foe_conveyors, foe_first, "conveyor"),
                    (own_gunners, own_first, "gunner"),
                    (foe_gunners, foe_first, "gunner"),
                ):
                    value = source.get(key)
                    if isinstance(value, int):
                        values.append(value)
                own_gunner = own_first.get("gunner")
                own_harvester = own_first.get("harvester")
                if isinstance(own_gunner, int) and (
                    not isinstance(own_harvester, int) or own_gunner < own_harvester
                ):
                    premature_gunners += 1
        placements = report.get("placements")
        if isinstance(placements, list) and len(placements) == 2:
            own_placed, foe_placed = placements[team], placements[foe]
            if isinstance(own_placed, dict) and isinstance(foe_placed, dict):
                for values, source, key in (
                    (own_builders, own_placed, "builder"),
                    (foe_builders, foe_placed, "builder"),
                    (own_placed_harvesters, own_placed, "harvester"),
                    (foe_placed_harvesters, foe_placed, "harvester"),
                    (own_placed_conveyors, own_placed, "conveyor"),
                    (foe_placed_conveyors, foe_placed, "conveyor"),
                    (own_placed_gunners, own_placed, "gunner"),
                    (foe_placed_gunners, foe_placed, "gunner"),
                    (own_sentinels, own_placed, "sentinel"),
                    (foe_sentinels, foe_placed, "sentinel"),
                ):
                    value = source.get(key, 0)
                    if isinstance(value, int):
                        values.append(value)
        final_counts = report.get("final_counts")
        if isinstance(final_counts, list) and len(final_counts) == 2:
            own_final, foe_final = final_counts[team], final_counts[foe]
            if isinstance(own_final, dict) and isinstance(foe_final, dict):
                for values, source, key in (
                    (own_final_harvesters, own_final, "harvester"),
                    (foe_final_harvesters, foe_final, "harvester"),
                    (own_final_conveyors, own_final, "conveyor"),
                    (foe_final_conveyors, foe_final, "conveyor"),
                    (own_final_gunners, own_final, "gunner"),
                    (foe_final_gunners, foe_final, "gunner"),
                ):
                    value = source.get(key, 0)
                    if isinstance(value, int):
                        values.append(value)
        metrics = report_metrics(report)
        if isinstance(metrics["own_collected"], int) and isinstance(metrics["foe_collected"], int):
            collection_margins.append(metrics["own_collected"] - metrics["foe_collected"])
        if isinstance(fires, list) and len(fires) == 2 and all(isinstance(value, int) for value in fires):
            fire_margins.append(fires[team] - fires[foe])
        own_core_hits += int(metrics["own_core_hit"])
    return {
        "mean_first_harvester": {"own": mean(own_harvesters), "opponent": mean(foe_harvesters)},
        "mean_first_conveyor": {"own": mean(own_conveyors), "opponent": mean(foe_conveyors)},
        "mean_first_gunner": {"own": mean(own_gunners), "opponent": mean(foe_gunners)},
        "mean_placements": {
            "builders": {"own": mean(own_builders), "opponent": mean(foe_builders)},
            "harvesters": {"own": mean(own_placed_harvesters), "opponent": mean(foe_placed_harvesters)},
            "conveyors": {"own": mean(own_placed_conveyors), "opponent": mean(foe_placed_conveyors)},
            "gunners": {"own": mean(own_placed_gunners), "opponent": mean(foe_placed_gunners)},
            "sentinels": {"own": mean(own_sentinels), "opponent": mean(foe_sentinels)},
        },
        "mean_final_assets": {
            "harvesters": {"own": mean(own_final_harvesters), "opponent": mean(foe_final_harvesters)},
            "conveyors": {"own": mean(own_final_conveyors), "opponent": mean(foe_final_conveyors)},
            "gunners": {"own": mean(own_final_gunners), "opponent": mean(foe_final_gunners)},
        },
        "mean_collected_margin": mean(collection_margins),
        "mean_turret_fire_margin": mean(fire_margins),
        "premature_gunner_games": premature_gunners,
        "own_core_hit_games": own_core_hits,
    }


def write_summary(state: dict[str, Any], report_root: Path) -> dict[str, Any]:
    opponents: list[dict[str, Any]] = []
    all_reports: list[dict[str, Any]] = []
    for opponent in state["opponents"]:
        reports = [
            json.loads(Path(entry["report"]).read_text(encoding="utf-8"))
            for entry in opponent.get("games", {}).values()
            if Path(str(entry.get("report", ""))).is_file()
        ]
        all_reports.extend(reports)
        metrics = [report_metrics(report) for report in reports]
        margins = [
            value["own_collected"] - value["foe_collected"]
            for value in metrics
            if isinstance(value["own_collected"], int) and isinstance(value["foe_collected"], int)
        ]
        opponents.append(
            {
                "rank": opponent.get("rank"),
                "team": opponent.get("team_name"),
                "match_id": opponent.get("queued_match_id"),
                "status": opponent.get("status"),
                "games": len(reports),
                "wins": sum(report.get("won") is True for report in reports),
                "losses": sum(report.get("won") is False for report in reports),
                "mean_collected_margin": round(sum(margins) / len(margins), 2) if margins else None,
                "core_hit_games": sum(value["own_core_hit"] for value in metrics),
            }
        )
    summary = {
        "schema": TOP_TEN_SCHEMA,
        "generated_at": utc_now(),
        "selection_at": state.get("selected_at"),
        "own_team_id": state.get("own_team_id"),
        "scheduled_opponents": len(state["opponents"]),
        "completed_games": len(all_reports),
        "wins": sum(report.get("won") is True for report in all_reports),
        "losses": sum(report.get("won") is False for report in all_reports),
        "unresolved": sum(report.get("won") is None for report in all_reports),
        "diagnostics": cohort_diagnostics(all_reports),
        "by_map": map_breakdown(all_reports),
        "opponents": opponents,
    }
    write_json(report_root / "summary.json", summary)
    return summary


def map_breakdown(reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return side-aware outcomes by official map without assuming its shape."""

    grouped: dict[str, list[dict[str, Any]]] = {}
    for report in reports:
        grouped.setdefault(str(report.get("map_name", "<unknown>")), []).append(report)
    result: list[dict[str, Any]] = []
    for map_name in sorted(grouped):
        values = grouped[map_name]
        margins = []
        for report in values:
            metrics = report_metrics(report)
            own, foe = metrics["own_collected"], metrics["foe_collected"]
            if isinstance(own, int) and isinstance(foe, int):
                margins.append(own - foe)
        result.append(
            {
                "map": map_name,
                "games": len(values),
                "wins": sum(value.get("won") is True for value in values),
                "losses": sum(value.get("won") is False for value in values),
                "mean_collected_margin": mean(margins),
            }
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--project-root", type=Path, default=root)
    parser.add_argument("--fcode", default=os.environ.get("FCODE_BIN", "fcode"))
    parser.add_argument("--top", type=bounded_int(1, 20), default=10, metavar="N")
    parser.add_argument("--queue", action="store_true")
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--max-queues", type=bounded_int(1, 5), default=5, metavar="N")
    parser.add_argument("--state", type=Path, default=root / "analysis_data" / "top_ten" / "state.json")
    parser.add_argument("--replay-root", type=Path, default=root / "real_matches" / "official_top10")
    parser.add_argument("--report-root", type=Path, default=root / "analysis_data" / "top_ten")
    arguments = parser.parse_args()
    if not arguments.queue and not arguments.collect:
        parser.error("select at least one of --queue or --collect")
    try:
        root_path = arguments.project_root.resolve()
        state_path = arguments.state.resolve()
        state = read_state(state_path)
        team_id = own_team(arguments.fcode, root_path)
        initialise_selection(state, arguments.fcode, root_path, team_id, arguments.top)
        save_state(state_path, state)
        if arguments.queue:
            queue_matches(state, arguments.fcode, root_path, state_path, arguments.max_queues)
        if arguments.collect:
            collect_matches(
                state,
                arguments.fcode,
                root_path,
                state_path,
                arguments.replay_root.resolve(),
                arguments.report_root.resolve(),
            )
        summary = write_summary(state, arguments.report_root.resolve())
        print(json.dumps(summary, indent=2))
        return 0
    except RuntimeError as error:
        print(f"top-ten evaluation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
