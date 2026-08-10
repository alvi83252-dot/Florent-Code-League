#!/usr/bin/env python3
"""Give the locally loaded Qwen agent controlled ownership of one bot-improvement cycle.

The script does not decide a strategy or edit the bot.  It gives Qwen the real
workspace, current official maps/replays, Fcode execution, and a persistent
artifact directory.  A PATH shim blocks any upload/activation attempt while
leaving local games and read-only Fcode commands available.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SAFE_BIN = ROOT / "automation" / "qwen_safe_bin"
DEFAULT_ENDPOINT = "http://127.0.0.1:8080/v1/models"
MODEL = "local/qwen35b"
BASELINE = ROOT / "old" / "submission_v26_main.py"

# A fixed, layout-diverse official subset makes every autonomous pass directly
# comparable without inventing maps or relying on a single favourable layout.
BENCHMARK_MAPS = ("antler", "archipelago", "eider", "heart", "hive", "meander", "snowflake")
BENCHMARK_SEEDS = (101, 777)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def loaded_qwen(timeout: int) -> str:
    """Return the loaded Qwen identifier, refusing model substitution."""

    with urllib.request.urlopen(DEFAULT_ENDPOINT, timeout=timeout) as response:
        payload = json.load(response)
    models = payload.get("data") or payload.get("models") or []
    names = []
    for model in models:
        if isinstance(model, dict):
            names.extend(str(model.get(key, "")) for key in ("id", "model", "name"))
    qwen = next((name for name in names if "qwen" in name.lower()), None)
    if not qwen:
        raise RuntimeError("the local llama.cpp endpoint is reachable but no Qwen model is loaded")
    return qwen


def current_status() -> str:
    completed = subprocess.run(
        ["git", "--git-dir=.local-git", "--work-tree=.", "status", "--short"],
        cwd=ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return completed.stdout


def local_benchmark(source: Path, maps: list[Path]) -> dict[str, object]:
    """Run a reproducible black-box local cohort against the archived bot.

    This is deliberately an evidence collector, not an acceptance decision.
    The Qwen verifier receives the before/after reports and decides whether to
    retain or restore its own implementation change.
    """

    games: list[dict[str, object]] = []
    for seed in BENCHMARK_SEEDS:
        for map_path in maps:
            for seat, first, second in (("A", source, BASELINE), ("B", BASELINE, source)):
                completed = subprocess.run(
                    ["fcode", "run", str(first), str(second), str(map_path), "--seed", str(seed), "--tle", "120", "--json"],
                    cwd=ROOT,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=180,
                    check=False,
                )
                payload: dict[str, object] = {"parse_error": completed.stdout[-1_000:]}
                for line in reversed(completed.stdout.splitlines()):
                    if line.startswith("{"):
                        try:
                            decoded = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(decoded, dict):
                            payload = decoded
                            break
                candidate_first = seat == "A"
                candidate_collected = payload.get("a_titanium_collected" if candidate_first else "b_titanium_collected")
                opponent_collected = payload.get("b_titanium_collected" if candidate_first else "a_titanium_collected")
                winner = payload.get("winner")
                candidate_won = winner == ("A" if candidate_first else "B")
                games.append(
                    {
                        "map": map_path.stem,
                        "seed": seed,
                        "seat": seat,
                        "exit_code": completed.returncode,
                        "won": candidate_won,
                        "candidate_collected": candidate_collected,
                        "opponent_collected": opponent_collected,
                        "result": payload,
                    }
                )
    margins = [
        int(game["candidate_collected"]) - int(game["opponent_collected"])
        for game in games
        if isinstance(game.get("candidate_collected"), int) and isinstance(game.get("opponent_collected"), int)
    ]
    return {
        "source": str(source),
        "maps": [path.stem for path in maps],
        "seeds": list(BENCHMARK_SEEDS),
        "games": games,
        "wins": sum(game["won"] is True for game in games),
        "losses": sum(game["won"] is False for game in games),
        "mean_collection_margin": round(sum(margins) / len(margins), 2) if margins else None,
    }


def benchmark_delta(before: dict[str, object], after: dict[str, object]) -> dict[str, object]:
    before_margin = before.get("mean_collection_margin")
    after_margin = after.get("mean_collection_margin")
    return {
        "before_wins": before.get("wins"),
        "after_wins": after.get("wins"),
        "win_delta": int(after.get("wins", 0)) - int(before.get("wins", 0)),
        "before_losses": before.get("losses"),
        "after_losses": after.get("losses"),
        "before_mean_collection_margin": before_margin,
        "after_mean_collection_margin": after_margin,
        "margin_delta": round(float(after_margin) - float(before_margin), 2)
        if isinstance(before_margin, (int, float)) and isinstance(after_margin, (int, float))
        else None,
    }


def prompt_for(cycle_dir: Path, cycle: int) -> str:
    return f"""You are Qwen, the autonomous principal engineer for the Relay Siege bot.
You have complete responsibility for this improvement cycle: inspect evidence,
choose the strategy, implement it, criticize it, test it, and package a
candidate only if it is genuinely better. You are not an adviser: use your
workspace tools and make the changes yourself.

Start by reading AGENTS.md and automation/README.md. Your immutable constraints:
1. Work only from actual Fcode official maps in maps/ and real matches in
   real_matches/. You may run fcode maps sync and local fcode run games.
2. Never read, modify, import, copy, checksum, print, or otherwise inspect
   old/submission_v26_main.py. It is executable only as a black-box opponent.
3. Do not use a map name, dimensions, fixed coordinates, or rival source as a
   strategy shortcut. Hidden terrain access is invalid. The active bot must
   adapt to unseen legal map layouts and sizes.
4. You may edit only submission/main.py and write your own reports beneath
   {cycle_dir.relative_to(ROOT)}. Use the edit/patch mechanism, not a complete
   blind rewrite. Preserve submission/README.md and all baselines.
5. Never submit, upload, activate, rename, or alter an online submission. The
   supplied fcode shim blocks upload/activation, and trying to bypass it is a
   failure. A local zip is allowed; remote queued matches are not needed for
   this cycle.
6. Do not claim an improvement without running py_compile and reproducible
   both-seat local matches on several official maps against the archived bot
   as a black box. Record exact commands and results.

Cycle artifact directory: {cycle_dir.relative_to(ROOT)}
Current source is submission/main.py. Use the ranker profile at
analysis_data/ranker_profile_latest.json and actual replay decoder in
test_support/replay_report.py. The controller has written an exact official-map
black-box baseline cohort to
{cycle_dir.relative_to(ROOT)}/before_local_benchmark.json. Read it before
choosing the hypothesis. Do not stop at vague recommendations.

Required deliverables before you finish:
- {cycle_dir.relative_to(ROOT)}/decision.md: evidence, one causal hypothesis,
  alternative considered/rejected, exact source change, critic self-review,
  commands/results, and retained/reverted decision;
- if and only if the changed source satisfies your recorded local comparison,
  create {cycle_dir.relative_to(ROOT)}/qwen_candidate_cycle_{cycle}.zip
  containing only main.py and README.md, and mention its SHA-256 in decision.md;
- if evidence rejects the change, restore submission/main.py to its input state
  with your patch tool and say so in decision.md. Do not package a rejected bot.

Act now. Spend the available time on evidence and an executable improvement,
not on explaining how another agent should do it."""


def verifier_prompt(cycle_dir: Path, cycle: int) -> str:
    return f"""You are Qwen in the independent verification role for autonomous
Relay Siege cycle {cycle}. You did not choose its strategy. Verify it from
actual Fcode evidence and either retain or restore it.

Read AGENTS.md, then read these cycle files:
- {cycle_dir.relative_to(ROOT)}/decision.md (if present),
- before_local_benchmark.json,
- after_local_benchmark.json,
- benchmark_delta.json,
- main_before.py,
- the current submission/main.py.

You may run additional local official-map Fcode checks if necessary. Never
read the archived source other than executing it as the black-box opponent.
Never submit/upload/activate anything, and do not make a new strategy change.

If the change has no measurable improvement over the exact before cohort, or
has an unsupported/invalid mechanism, restore submission/main.py exactly to
main_before.py using the edit/patch tool. If a candidate zip exists after a
rejection, move it recoverably to trash. If the evidence supports retention,
leave source untouched. In either case write
{cycle_dir.relative_to(ROOT)}/critic.md with `VERDICT: RETAIN` or
`VERDICT: REJECT`, the causal/evidence rationale, checks used, and whether the
source was restored. Do not package or submit a bot in this verification pass."""


def run_cycle(args: argparse.Namespace, cycle: int) -> int:
    loaded = loaded_qwen(args.endpoint_timeout)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    cycle_dir = args.output_root / f"cycle_{cycle:02d}_{timestamp}"
    cycle_dir.mkdir(parents=True, exist_ok=False)
    source = ROOT / "submission" / "main.py"
    before = cycle_dir / "main_before.py"
    shutil.copy2(source, before)
    official = {path.stem: path for path in (ROOT / "maps").glob("*.map26")}
    missing = [name for name in BENCHMARK_MAPS if name not in official]
    if missing:
        raise RuntimeError(f"missing synced official benchmark maps: {', '.join(missing)}")
    benchmark_maps = [official[name] for name in BENCHMARK_MAPS]
    before_benchmark = local_benchmark(before, benchmark_maps)
    (cycle_dir / "before_local_benchmark.json").write_text(
        json.dumps(before_benchmark, indent=2) + "\n", encoding="utf-8"
    )
    intake = {
        "created_at": datetime.now(UTC).isoformat(),
        "cycle": cycle,
        "model": MODEL,
        "loaded_model": loaded,
        "source_before_sha256": sha256(source),
        "before_benchmark": "before_local_benchmark.json",
        "official_maps": sorted(path.name for path in (ROOT / "maps").glob("*.map26")),
        "ranker_profile": "analysis_data/ranker_profile_latest.json",
        "status_before": current_status(),
        "submission_guard": "automation/qwen_safe_bin/fcode",
    }
    (cycle_dir / "intake.json").write_text(json.dumps(intake, indent=2) + "\n", encoding="utf-8")

    environment = os.environ.copy()
    environment["PATH"] = f"{SAFE_BIN}{os.pathsep}{environment.get('PATH', '')}"
    command = [
        "opencode",
        "run",
        "--auto",
        "--model",
        MODEL,
        "--dir",
        str(ROOT),
        "--format",
        "json",
        "--title",
        f"Qwen Relay Siege autonomous cycle {cycle}",
        prompt_for(cycle_dir, cycle),
    ]
    transcript = cycle_dir / "opencode.jsonl"
    with transcript.open("w", encoding="utf-8") as log:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            env=environment,
            text=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=args.agent_timeout,
            check=False,
        )
    after_benchmark = local_benchmark(source, benchmark_maps)
    (cycle_dir / "after_local_benchmark.json").write_text(
        json.dumps(after_benchmark, indent=2) + "\n", encoding="utf-8"
    )
    delta = benchmark_delta(before_benchmark, after_benchmark)
    (cycle_dir / "benchmark_delta.json").write_text(json.dumps(delta, indent=2) + "\n", encoding="utf-8")

    verifier_transcript = cycle_dir / "verifier_opencode.jsonl"
    verifier_command = [
        "opencode",
        "run",
        "--auto",
        "--model",
        MODEL,
        "--dir",
        str(ROOT),
        "--format",
        "json",
        "--title",
        f"Qwen Relay Siege independent verifier {cycle}",
        verifier_prompt(cycle_dir, cycle),
    ]
    with verifier_transcript.open("w", encoding="utf-8") as log:
        verifier = subprocess.run(
            verifier_command,
            cwd=ROOT,
            env=environment,
            text=True,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=args.agent_timeout,
            check=False,
        )
    outcome = {
        "completed_at": datetime.now(UTC).isoformat(),
        "exit_code": completed.returncode,
        "source_after_sha256": sha256(source),
        "source_changed": sha256(source) != intake["source_before_sha256"],
        "decision_exists": (cycle_dir / "decision.md").is_file(),
        "critic_exists": (cycle_dir / "critic.md").is_file(),
        "primary_exit_code": completed.returncode,
        "verifier_exit_code": verifier.returncode,
        "benchmark_delta": delta,
        "packages": sorted(path.name for path in cycle_dir.glob("*.zip")),
        "status_after": current_status(),
    }
    (cycle_dir / "outcome.json").write_text(json.dumps(outcome, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"artifact": str(cycle_dir), **outcome}, indent=2))
    return completed.returncode or verifier.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=1, choices=range(1, 6))
    parser.add_argument("--output-root", type=Path, default=ROOT / "analysis_data" / "qwen_takeover")
    parser.add_argument("--endpoint-timeout", type=int, default=10)
    parser.add_argument("--agent-timeout", type=int, default=3_600)
    args = parser.parse_args()
    if not SAFE_BIN.joinpath("fcode").is_file():
        parser.error("missing autonomous Fcode safety shim")
    for cycle in range(1, args.cycles + 1):
        exit_code = run_cycle(args, cycle)
        if exit_code:
            return exit_code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
