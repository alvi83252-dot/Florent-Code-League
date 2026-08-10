#!/usr/bin/env python3
"""Run a paired, official-map promotion gate against the active baseline.

The candidate is tested against a downloaded authoritative submission on every
map created by ``fcode maps sync``.  Each map is run in both A/B orders, so an
engine-side seat advantage cannot look like an improvement.  A new submission
is uploaded only when the completed paired cohort clears a predeclared exact
binomial gate and no map loses in both seats.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterator

from pull_matches import compact, fcode_environment, parse_replay, run_fcode, utc_now, write_json


GATE_SCHEMA = 1


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def chunks(values: list[Path], size: int) -> Iterator[list[Path]]:
    for start in range(0, len(values), size):
        yield values[start : start + size]


def load_state(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"cannot read {path}: {error}") from error
    if state.get("schema") != GATE_SCHEMA or not isinstance(state.get("jobs"), list):
        raise RuntimeError(f"unsupported gate state in {path}")
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["updated_at"] = utc_now()
    write_json(path, state)


def initialise(
    state_path: Path, candidate: Path, baseline: Path, maps_dir: Path
) -> dict[str, Any]:
    official_maps = sorted(maps_dir.glob("*.map26"))
    if not official_maps:
        raise RuntimeError(f"no official maps in {maps_dir}; run fcode maps sync first")
    if not candidate.is_file() or not baseline.is_file():
        raise RuntimeError("candidate and baseline must be existing files")
    jobs: list[dict[str, Any]] = []
    for group_index, group in enumerate(chunks(official_maps, 5), start=1):
        map_paths = [str(path.resolve()) for path in group]
        for candidate_side in ("A", "B"):
            jobs.append(
                {
                    "id": f"group-{group_index}-{candidate_side}",
                    "candidate_side": candidate_side,
                    "maps": map_paths,
                    "match_id": None,
                    "status": "planned",
                    "games": {},
                }
            )
    state = {
        "schema": GATE_SCHEMA,
        "created_at": utc_now(),
        "candidate": str(candidate.resolve()),
        "candidate_sha256": fingerprint(candidate),
        "baseline": str(baseline.resolve()),
        "baseline_sha256": fingerprint(baseline),
        "maps": [str(path.resolve()) for path in official_maps],
        "jobs": jobs,
    }
    save_state(state_path, state)
    return state


def active_jobs(state: dict[str, Any], games: int) -> list[dict[str, Any]]:
    """Return the fixed five-game match jobs making up one evaluation cohort."""

    jobs = state["jobs"]
    selected: list[dict[str, Any]] = []
    total = 0
    for job in jobs:
        size = len(job["maps"])
        if total + size > games:
            break
        selected.append(job)
        total += size
    if total != games:
        raise RuntimeError(f"cannot form an exact {games}-game cohort from stored jobs")
    return selected


def queue(
    state: dict[str, Any], fcode: str, root: Path, state_path: Path, maximum: int,
    games: int,
) -> int:
    candidate, baseline = state["candidate"], state["baseline"]
    queued = 0
    for job in active_jobs(state, games):
        if queued >= maximum:
            break
        if job.get("match_id"):
            continue
        first, second = (candidate, baseline) if job["candidate_side"] == "A" else (baseline, candidate)
        try:
            response = run_fcode(fcode, root, "match", "test", first, second, *job["maps"], "--json")
        except RuntimeError as error:
            job["status"] = "queue_error"
            job["last_error"] = str(error)
            save_state(state_path, state)
            print(f"queue paused: {error}", file=sys.stderr)
            break
        match_id = response.get("matchId")
        if not isinstance(match_id, str) or not match_id:
            job["status"] = "queue_error"
            job["last_error"] = f"unexpected response: {response}"
            save_state(state_path, state)
            break
        job.update({"match_id": match_id, "queued_at": utc_now(), "status": "queued", "last_error": None})
        queued += 1
        save_state(state_path, state)
        print(f"queued {job['id']}: {match_id}")
    return queued


def download_replay(
    fcode: str, root: Path, match_id: str, number: int, destination: Path
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [fcode, "match", "replay", match_id, "--game", str(number), "--output", str(destination)]
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            env=fcode_environment(),
            text=True,
            capture_output=True,
            timeout=120,
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"timed out: {' '.join(command)}") from error
    except subprocess.CalledProcessError as error:
        message = (error.stderr or error.stdout or "unknown fcode replay error").strip()
        raise RuntimeError(f"{' '.join(command)} failed: {message}") from error
    if not destination.is_file():
        raise RuntimeError(f"Fcode replay command did not create {destination}")


def collect(
    state: dict[str, Any], fcode: str, root: Path, state_path: Path, replay_root: Path, report_root: Path,
    games: int,
) -> int:
    collected = 0
    for job in active_jobs(state, games):
        match_id = job.get("match_id")
        if not isinstance(match_id, str):
            continue
        details = run_fcode(fcode, root, "match", "info", match_id, "--json")
        match = details.get("match") or {}
        job["status"] = match.get("status", "unknown")
        if job["status"] != "complete":
            save_state(state_path, state)
            continue
        candidate_team = 0 if job["candidate_side"] == "A" else 1
        for game in details.get("games", []):
            number = game.get("gameNumber")
            if not isinstance(number, int) or number <= 0:
                continue
            key = str(number)
            saved = job["games"].get(key)
            if saved and Path(str(saved.get("report", ""))).is_file():
                continue
            replay_path = replay_root / match_id / f"game_{number}.replay26"
            if not replay_path.is_file():
                download_replay(fcode, root, match_id, number, replay_path)
            report = compact(parse_replay(replay_path))
            winner = report.get("winner")
            report.update(
                {
                    "collected_at": utc_now(),
                    "gate_job": job["id"],
                    "match_id": match_id,
                    "game_number": number,
                    "map_name": game.get("mapName"),
                    "candidate_side": job["candidate_side"],
                    "candidate_replay_team": candidate_team,
                    "win_condition": game.get("winCondition"),
                    "candidate_won": winner == candidate_team if winner in (0, 1) else None,
                }
            )
            report_path = report_root / f"{match_id}_game_{number}.json"
            write_json(report_path, report)
            job["games"][key] = {"replay": str(replay_path), "report": str(report_path)}
            collected += 1
            save_state(state_path, state)
    return collected


def one_sided_binomial_pvalue(wins: int, losses: int) -> float:
    """Exact p-value for a candidate win rate greater than one half."""

    trials = wins + losses
    if trials == 0 or wins <= losses:
        return 1.0
    return sum(math.comb(trials, value) for value in range(wins, trials + 1)) / (2**trials)


def summary(
    state: dict[str, Any], report_root: Path, significance_level: float, games: int
) -> dict[str, Any]:
    reports = [
        json.loads(Path(entry["report"]).read_text(encoding="utf-8"))
        for job in active_jobs(state, games)
        for entry in job.get("games", {}).values()
        if Path(str(entry.get("report", ""))).is_file()
    ]
    wins = sum(report.get("candidate_won") is True for report in reports)
    losses = sum(report.get("candidate_won") is False for report in reports)
    ties = sum(report.get("candidate_won") is None for report in reports)
    expected = games
    by_map: dict[str, list[dict[str, Any]]] = {}
    for report in reports:
        by_map.setdefault(str(report.get("map_name", "<unknown>")), []).append(report)
    swept = sorted(
        map_name
        for map_name, values in by_map.items()
        if len(values) >= 2 and all(value.get("candidate_won") is False for value in values)
    )
    candidate_resignations = sum(
        report.get("candidate_won") is False and report.get("win_condition") == "resigned"
        for report in reports
    )
    p_value = one_sided_binomial_pvalue(wins, losses)
    eligible = (
        len(reports) == expected
        and ties == 0
        and candidate_resignations == 0
        and not swept
        and p_value < significance_level
    )
    result = {
        "schema": GATE_SCHEMA,
        "generated_at": utc_now(),
        "candidate": state["candidate"],
        "candidate_sha256": state["candidate_sha256"],
        "baseline": state["baseline"],
        "baseline_sha256": state["baseline_sha256"],
        "expected_games": expected,
        "completed_games": len(reports),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "one_sided_binomial_pvalue": p_value,
        "significance_level": significance_level,
        "candidate_resignations": candidate_resignations,
        "maps_lost_both_seats": swept,
        "promotion_eligible": eligible,
    }
    write_json(report_root / "summary.json", result)
    return result


def submit_if_eligible(
    result: dict[str, Any], fcode: str, root: Path, improvement: str | None
) -> None:
    if not result["promotion_eligible"]:
        raise RuntimeError("candidate did not clear the promotion gate; refusing to upload")
    if not improvement or "\n" in improvement or "\r" in improvement:
        raise RuntimeError("--improvement must be one non-empty line")
    response = run_fcode(
        fcode,
        root,
        "submission",
        "upload",
        str(result["candidate"]),
        "--name",
        improvement,
        "--json",
    )
    write_json(Path(result["candidate"]).parent / "latest_submission.json", response)
    print(json.dumps(response, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--baseline", type=Path, default=root / "automation" / "baselines" / "v23_authoritative.zip")
    parser.add_argument("--maps-dir", type=Path, default=root / "maps")
    parser.add_argument("--project-root", type=Path, default=root)
    parser.add_argument("--fcode", default=os.environ.get("FCODE_BIN", "fcode"))
    parser.add_argument("--queue", action="store_true")
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--max-queues", type=int, default=5)
    parser.add_argument(
        "--games",
        type=int,
        choices=range(5, 31, 5),
        default=25,
        help="exact five-game-match cohort size (default: 25)",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=0.10,
        metavar="P",
        help="one-sided promotion threshold, from 0.05 through 0.10 (default: 0.10)",
    )
    parser.add_argument("--submit-if-eligible", action="store_true")
    parser.add_argument("--improvement", default=None)
    parser.add_argument("--state", type=Path, default=root / "analysis_data" / "version_gate" / "state.json")
    parser.add_argument("--replay-root", type=Path, default=root / "real_matches" / "version_gate")
    parser.add_argument("--report-root", type=Path, default=root / "analysis_data" / "version_gate")
    arguments = parser.parse_args()
    if not arguments.queue and not arguments.collect:
        parser.error("select at least one of --queue or --collect")
    if not 1 <= arguments.max_queues <= 5:
        parser.error("--max-queues must be between 1 and 5")
    if not 0.05 <= arguments.alpha <= 0.10:
        parser.error("--alpha must be between 0.05 and 0.10")
    try:
        state_path = arguments.state.resolve()
        state = load_state(state_path) or initialise(
            state_path,
            arguments.candidate.resolve(),
            arguments.baseline.resolve(),
            arguments.maps_dir.resolve(),
        )
        if state["candidate_sha256"] != fingerprint(arguments.candidate.resolve()):
            raise RuntimeError("candidate changed after this gate was created; start a fresh state file")
        if arguments.queue:
            queue(
                state,
                arguments.fcode,
                arguments.project_root.resolve(),
                state_path,
                arguments.max_queues,
                arguments.games,
            )
        if arguments.collect:
            collect(
                state,
                arguments.fcode,
                arguments.project_root.resolve(),
                state_path,
                arguments.replay_root.resolve(),
                arguments.report_root.resolve(),
                arguments.games,
            )
        result = summary(
            state, arguments.report_root.resolve(), arguments.alpha, arguments.games
        )
        print(json.dumps(result, indent=2))
        if arguments.submit_if_eligible:
            submit_if_eligible(result, arguments.fcode, arguments.project_root.resolve(), arguments.improvement)
        return 0
    except RuntimeError as error:
        print(f"version gate failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
