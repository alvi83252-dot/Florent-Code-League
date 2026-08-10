#!/usr/bin/env python3
"""Synchronise completed Florent Code League matches through the official CLI.

This is deliberately an ingestion and analysis tool, not an unattended
submission bot.  It uses ``fcode`` for authentication and replay downloads,
keeps its own incremental state, and writes compact replay reports that are
safe to review before changing a strategy.

Run ``fcode login`` interactively once before using this program.  No Discord
password, browser cookie, or token is read by this script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


SUPPORT_ROOT = Path(__file__).resolve().parents[1] / "test_support"
if str(SUPPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(SUPPORT_ROOT))

from replay_report import compact, parse_replay  # noqa: E402


SCHEMA_VERSION = 1


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def load_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"cannot read {path}: {error}") from error


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


def bounded_int(low: int, high: int):
    """Return an argparse converter with a compact, useful range error."""

    def convert(value: str) -> int:
        try:
            number = int(value)
        except ValueError as error:
            raise argparse.ArgumentTypeError(f"{value!r} is not an integer") from error
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return number

    return convert


def fcode_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["FCODE_NO_UPDATE_CHECK"] = "1"
    return environment


@contextmanager
def sync_lock(path: Path):
    """Prevent a manual run and a timer run from corrupting incremental state."""

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            # The intended timer target is Linux.  On platforms without
            # fcntl, atomic state writes still make a single scheduled run safe.
            pass
        except BlockingIOError as error:
            raise RuntimeError("another replay sync is already running") from error
        yield


def run_fcode(fcode: str, project_root: Path, *arguments: str) -> Any:
    """Run an official JSON CLI command without exposing authentication data."""

    command = [fcode, *arguments]
    try:
        completed = subprocess.run(
            command,
            cwd=project_root,
            env=fcode_environment(),
            text=True,
            capture_output=True,
            timeout=90,
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"timed out: {' '.join(command)}") from error
    except subprocess.CalledProcessError as error:
        message = (error.stderr or error.stdout or "unknown fcode error").strip()
        raise RuntimeError(f"{' '.join(command)} failed: {message}") from error
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"{' '.join(command)} did not return JSON: {completed.stdout.strip()}"
        ) from error


def run_fcode_text(fcode: str, project_root: Path, *arguments: str) -> str:
    """Run a non-JSON official CLI command, preserving its normal output."""

    command = [fcode, *arguments]
    try:
        completed = subprocess.run(
            command,
            cwd=project_root,
            env=fcode_environment(),
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"timed out: {' '.join(command)}") from error
    except subprocess.CalledProcessError as error:
        message = (error.stderr or error.stdout or "unknown fcode error").strip()
        raise RuntimeError(f"{' '.join(command)} failed: {message}") from error
    if completed.stdout:
        print(completed.stdout, end="")
    return completed.stdout


def completed_matches(
    fcode: str, project_root: Path, limit: int, max_pages: int
) -> list[dict[str, Any]]:
    """Read recent own matches, following cursors so a busy period is not lost."""

    cursor: str | None = None
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _ in range(max_pages):
        arguments = ["match", "list", "--mine", "--limit", str(limit), "--json"]
        if cursor:
            arguments.extend(("--cursor", cursor))
        page = run_fcode(fcode, project_root, *arguments)
        for match in page.get("matches", []):
            match_id = str(match.get("id", ""))
            if match_id and match_id not in seen:
                seen.add(match_id)
                result.append(match)
        cursor = page.get("next_cursor")
        if not cursor:
            break
    return result


def replay_destination(replay_root: Path, match_id: str, game: int) -> Path:
    """Keep downloaded replays grouped by calendar month and match ID."""

    month = datetime.now(UTC).strftime("%Y-%m")
    return replay_root / month / match_id / f"game_{game}.replay26"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def report_metrics(report: dict[str, Any]) -> dict[str, Any]:
    """Extract side-aware aggregate features without guessing missing data."""

    own_team = report.get("own_replay_team")
    players = report.get("players")
    core_damage = report.get("first_core_damage")
    own_collected: int | None = None
    foe_collected: int | None = None
    own_core_hit = False
    if isinstance(own_team, int) and own_team in (0, 1) and isinstance(players, list) and len(players) == 2:
        own_player, foe_player = players[own_team], players[1 - own_team]
        if isinstance(own_player, dict) and isinstance(foe_player, dict):
            own_value = own_player.get("titanium_collected")
            foe_value = foe_player.get("titanium_collected")
            if isinstance(own_value, int):
                own_collected = own_value
            if isinstance(foe_value, int):
                foe_collected = foe_value
        if isinstance(core_damage, list) and len(core_damage) == 2:
            own_core_hit = core_damage[own_team] is not None
    return {
        "own_collected": own_collected,
        "foe_collected": foe_collected,
        "own_core_hit": own_core_hit,
        "turns": report.get("turns") if isinstance(report.get("turns"), int) else None,
    }


def aggregate_reports(reports: list[dict[str, Any]], key: str | None = None) -> dict[str, Any]:
    """Summarise completed replay reports by an optional stable field."""

    buckets: dict[str, list[dict[str, Any]]] = {}
    for report in reports:
        if key is None:
            bucket = "all"
        else:
            raw = report.get(key)
            bucket = str(raw) if raw not in (None, "") else "<unknown>"
        buckets.setdefault(bucket, []).append(report)

    result: dict[str, Any] = {}
    for bucket, values in sorted(buckets.items()):
        metrics = [report_metrics(value) for value in values]
        turns = [value["turns"] for value in metrics if isinstance(value["turns"], int)]
        margins = [
            value["own_collected"] - value["foe_collected"]
            for value in metrics
            if isinstance(value["own_collected"], int) and isinstance(value["foe_collected"], int)
        ]
        result[bucket] = {
            "games": len(values),
            "wins": sum(value.get("won") is True for value in values),
            "losses": sum(value.get("won") is False for value in values),
            "unresolved": sum(value.get("won") is None for value in values),
            "mean_turns": round(sum(turns) / len(turns), 2) if turns else None,
            "mean_collected_margin": round(sum(margins) / len(margins), 2) if margins else None,
            "own_core_hit_games": sum(value["own_core_hit"] for value in metrics),
        }
    return result


def dimensions(report: dict[str, Any]) -> str:
    map_info = report.get("map")
    if not isinstance(map_info, dict):
        return "<unknown>"
    width, height = map_info.get("width"), map_info.get("height")
    return f"{width}x{height}" if isinstance(width, int) and isinstance(height, int) else "<unknown>"


def synchronise(arguments: argparse.Namespace) -> int:
    project_root = arguments.project_root.resolve()
    fcode = arguments.fcode
    if Path(fcode).name == fcode and shutil.which(fcode) is None:
        raise RuntimeError(
            f"cannot find {fcode!r}; install the official CLI, activate its virtual environment, "
            "or pass --fcode /absolute/path/to/fcode"
        )

    analysis_root = arguments.analysis_root.resolve()
    replay_root = arguments.replay_root.resolve()
    state_path = analysis_root / "state.json"
    state = load_json(state_path, {"schema": SCHEMA_VERSION, "games": {}})
    if state.get("schema") != SCHEMA_VERSION or not isinstance(state.get("games"), dict):
        raise RuntimeError(f"unsupported state schema in {state_path}; move it aside and retry")

    # This verifies that the browser-based CLI token is still valid and lets
    # reports identify the account's own side without reading ~/.fcode itself.
    status = run_fcode(fcode, project_root, "status", "--json")
    team = status.get("team") or {}
    own_team_id = team.get("id")
    if not own_team_id:
        raise RuntimeError("the logged-in account is not on a team; create or join one first")

    if not arguments.skip_map_sync:
        if arguments.dry_run:
            print("would sync the official map pool")
        else:
            run_fcode_text(fcode, project_root, "maps", "sync")

    matches = completed_matches(fcode, project_root, arguments.limit, arguments.max_pages)
    new_reports: list[dict[str, Any]] = []
    downloaded = 0
    for listing in matches:
        if listing.get("status") != "complete":
            continue
        match_id = str(listing.get("id", ""))
        if not match_id:
            continue
        details = run_fcode(fcode, project_root, "match", "info", match_id, "--json")
        match = details.get("match") or listing
        if match.get("status") != "complete":
            continue
        for game_info in details.get("games", []):
            game = int(game_info.get("gameNumber", 0))
            if game <= 0:
                continue
            game_key = f"{match_id}:{game}"
            target = replay_destination(replay_root, match_id, game)
            existing = state["games"].get(game_key)
            if (
                existing
                and Path(str(existing.get("replay", ""))).is_file()
                and Path(str(existing.get("report", ""))).is_file()
            ):
                continue
            if arguments.dry_run:
                print(f"would download {game_key} -> {target}")
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [fcode, "match", "replay", match_id, "--game", str(game), "--output", str(target)],
                cwd=project_root,
                env=fcode_environment(),
                text=True,
                check=True,
                timeout=120,
            )
            if not target.is_file():
                raise RuntimeError(f"fcode reported success but did not create {target}")
            report = compact(parse_replay(target))
            replay_team = (
                0
                if match.get("teamAId") == own_team_id
                else 1
                if match.get("teamBId") == own_team_id
                else None
            )
            winner_team_id = game_info.get("winnerId")
            report.update(
                {
                    "synced_at": utc_now(),
                    "match_id": match_id,
                    "game_number": game,
                    "match_type": match.get("triggeredBy"),
                    "map_name": game_info.get("mapName"),
                    "own_team_id": own_team_id,
                    "own_replay_team": replay_team,
                    "winner_team_id": winner_team_id,
                    "won": winner_team_id == own_team_id if winner_team_id else None,
                    "replay_sha256": sha256(target),
                }
            )
            report_path = analysis_root / "reports" / f"{match_id}_game_{game}.json"
            write_json(report_path, report)
            state["games"][game_key] = {
                "replay": str(target),
                "report": str(report_path),
                "synced_at": report["synced_at"],
                "replay_sha256": report["replay_sha256"],
            }
            new_reports.append(report)
            downloaded += 1

    if not arguments.dry_run:
        state["last_sync_at"] = utc_now()
        state["team_id"] = own_team_id
        write_json(state_path, state)
        recent = sorted(
            (load_json(Path(entry["report"]), {}) for entry in state["games"].values()),
            key=lambda report: str(report.get("synced_at", "")),
            reverse=True,
        )[:100]
        summary = {
            "generated_at": utc_now(),
            "team_id": own_team_id,
            "new_game_reports": len(new_reports),
            "tracked_game_reports": len(state["games"]),
            "recent_wins": sum(1 for report in recent if report.get("won") is True),
            "recent_losses": sum(1 for report in recent if report.get("won") is False),
            "overall": aggregate_reports(recent),
            "by_map": aggregate_reports(recent, "map_name"),
            "by_dimensions": aggregate_reports(
                [{**report, "dimensions": dimensions(report)} for report in recent], "dimensions"
            ),
            "reports": recent,
        }
        write_json(analysis_root / "latest.json", summary)

    print(f"synced {downloaded} new game replay(s); tracking {len(state['games'])} game(s)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("--project-root", type=Path, default=root)
    parser.add_argument("--fcode", default=os.environ.get("FCODE_BIN", "fcode"))
    parser.add_argument("--replay-root", type=Path, default=root / "real_matches" / "automated")
    parser.add_argument("--analysis-root", type=Path, default=root / "analysis_data" / "fcode_sync")
    parser.add_argument("--limit", type=bounded_int(1, 100), default=100, metavar="N")
    parser.add_argument("--max-pages", type=bounded_int(1, 20), default=5, metavar="N")
    parser.add_argument("--skip-map-sync", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args()
    try:
        with sync_lock(arguments.analysis_root.resolve() / ".sync.lock"):
            return synchronise(arguments)
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"sync failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
