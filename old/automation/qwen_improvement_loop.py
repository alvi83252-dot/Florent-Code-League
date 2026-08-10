#!/usr/bin/env python3
"""Run a Qwen-led analyst → implementer → critic loop on Fcode evidence.

The local model is the strategy decision-maker: it receives the current bot,
official map geometry, ranker replay behaviour, and measured local games.  It
then proposes a single patch, and a separate Qwen critic rejects or accepts it.
This script deliberately does *not* apply a patch or submit a bot.  Those
irreversible steps remain behind syntax checks, local Fcode games, and the
existing 25-game remote promotion gate.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from local_model_review import DEFAULT_BASE_URL, available_models, review


ROOT = Path(__file__).resolve().parents[1]
SUPPORT_ROOT = ROOT / "test_support"
if str(SUPPORT_ROOT) not in sys.path:
    sys.path.insert(0, str(SUPPORT_ROOT))

from replay_report import fields, message, parse_replay, position, scalar  # noqa: E402


CELL = {0: ".", 1: "#", 2: "O"}


def parse_map(path: Path) -> dict[str, Any]:
    """Decode the official map protobuf without inventing any test map."""

    data = path.read_bytes()
    rows: list[str] = []
    cores: list[tuple[int, int] | None] = []
    for number, wire, value in fields(data):
        if number == 3 and wire == 2:
            raw_row = message(bytes(value), 1) or b""
            rows.append("".join(CELL.get(cell, "?") for cell in raw_row))
        elif number == 4 and wire == 2:
            cores.append(position(message(bytes(value), 3)))
    return {
        "name": path.stem,
        "width": scalar(data, 1),
        "height": scalar(data, 2),
        "cores": cores,
        "ore": sum(row.count("O") for row in rows),
        "walls": sum(row.count("#") for row in rows),
        "layout": rows,
    }


def ranker_examples(directory: Path, limit: int = 12) -> list[dict[str, Any]]:
    """Extract observable elite behaviour; no rival source is read."""

    samples: list[dict[str, Any]] = []
    for replay_path in sorted(directory.rglob("*.replay26"))[:limit]:
        report = parse_replay(replay_path)
        samples.append(
            {
                "file": replay_path.name,
                "map": report["map"],
                "winner": report["winner"],
                "turns": report["turns"],
                "sides": [
                    {
                        "first": {
                            key: report["first_placement"][team].get(key)
                            for key in ("harvester", "conveyor", "gunner")
                        },
                        "collected": report["players"][team]["titanium_collected"],
                        "fires": report["fires"][team],
                        "final": {
                            key: report["final_counts"][team].get(key, 0)
                            for key in ("builder", "harvester", "conveyor", "gunner", "sentinel")
                        },
                    }
                    for team in (0, 1)
                ],
            }
        )
    return samples


def parse_run_result(output: str) -> dict[str, Any]:
    for line in reversed(output.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                loaded = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(loaded, dict):
                return loaded
    return {"error": "Fcode run emitted no JSON", "tail": output[-1000:]}


def benchmark(candidate: Path, baseline: Path, maps: list[Path], fcode: str) -> dict[str, Any]:
    """Run both seats on every supplied official map with fixed, recorded seeds."""

    games: list[dict[str, Any]] = []
    for index, map_path in enumerate(maps):
        seed = 10_000 + index
        for side, first, second in (("A", candidate, baseline), ("B", baseline, candidate)):
            command = [fcode, "run", str(first), str(second), str(map_path), "--seed", str(seed), "--tle", "10", "--json"]
            completed = subprocess.run(
                command,
                cwd=ROOT,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=180,
                check=False,
            )
            result = parse_run_result(completed.stdout)
            candidate_team = 0 if side == "A" else 1
            games.append(
                {
                    "map": map_path.stem,
                    "seed": seed,
                    "candidate_side": side,
                    "exit_code": completed.returncode,
                    "result": result,
                    "candidate_won": result.get("winner") == ("A" if candidate_team == 0 else "B"),
                    "candidate_collected": result.get("a_titanium_collected")
                    if candidate_team == 0
                    else result.get("b_titanium_collected"),
                    "opponent_collected": result.get("b_titanium_collected")
                    if candidate_team == 0
                    else result.get("a_titanium_collected"),
                }
            )
    wins = sum(game["candidate_won"] is True for game in games)
    losses = sum(game["candidate_won"] is False for game in games)
    margins = [
        int(game["candidate_collected"]) - int(game["opponent_collected"])
        for game in games
        if isinstance(game.get("candidate_collected"), int) and isinstance(game.get("opponent_collected"), int)
    ]
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "candidate": str(candidate),
        "baseline": str(baseline),
        "maps": [path.stem for path in maps],
        "wins": wins,
        "losses": losses,
        "mean_collection_margin": round(sum(margins) / len(margins), 2) if margins else None,
        "games": games,
    }


def ask(model: str, prompt: str, timeout: int, max_tokens: int) -> str:
    return review(DEFAULT_BASE_URL, model, prompt, timeout, max_tokens)


def analyst_prompt(source: str, maps: list[dict[str, Any]], profile: Any, examples: Any, local: Any) -> str:
    return f"""You are the principal strategist for a Relay Siege competition bot.
You must make the next improvement decision from real evidence, not intuition.

Engine constraints:
- Terrain access is limited to the acting entity's vision. Hidden-map queries fail.
- Builders move cardinally, build only orthogonally adjacent, and cannot enter their core.
- The shared 16-slot store is delayed one round and concurrent increments are lossy.
- Do not hard-code a map name, size, coordinates, or an opponent's source.
- The archived baseline is a black-box execution benchmark only.

Current source follows:
```python
{source}
```

Official map catalog (these are the actual synced Fcode maps):
```json
{json.dumps(maps, separators=(",", ":"))}
```

Observed top-ranker profile and real replay samples:
```json
{json.dumps({"profile": profile, "samples": examples}, separators=(",", ":"))}
```

Current candidate local benchmark against the black-box baseline:
```json
{json.dumps(local, separators=(",", ":"))}
```

Return a concise decision memo with exactly one primary hypothesis. State the
causal mechanism, why it explains the evidence, the smallest strategy change,
and objective reject criteria. Do not output code yet."""


def implementer_prompt(source: str, memo: str, prior_critique: str | None) -> str:
    critique = prior_critique or "No prior critique; make the smallest coherent patch."
    return f"""You are the implementation half of a Qwen-led Relay Siege bot loop.

Hard constraints: hidden terrain queries are forbidden; builders cannot enter
the core; do not read/copy the archived baseline; code must adapt to arbitrary
official map dimensions/layouts; use standard library plus fcode only.

Strategist memo:
{memo}

Prior critic feedback:
{critique}

Current `submission/main.py`:
```python
{source}
```

Output exactly one minimal unified diff for `submission/main.py`, enclosed in
```diff fences. Change no other file. If the memo cannot be safely implemented,
output `NO_SAFE_PATCH` and explain why in one sentence."""


def critic_prompt(source: str, memo: str, proposal: str, maps: list[dict[str, Any]], local: Any) -> str:
    return f"""You are the independent verification/criticism half of a Qwen-led
Relay Siege bot loop. Be adversarial and evidence-based.

Constraints: local vision only; no core traversal; delayed lossy store; no
map-specific constants; archived baseline remains black-box-only.

Strategist memo:
{memo}

Candidate proposal:
{proposal}

Current source:
```python
{source}
```

Actual official maps and baseline benchmark summary:
```json
{json.dumps({"maps": maps, "benchmark": local}, separators=(",", ":"))}
```

Return exactly this format:
VERDICT: ACCEPT or REJECT
RISKS: <specific engine/strategy risks>
REQUIRED_TESTS: <specific both-seat official maps and metrics>
If rejecting, state the smallest correction the implementer must make.  Accept
only if the patch is coherent, generalizes across map dimensions, and directly
tests the primary hypothesis."""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "submission" / "main.py")
    parser.add_argument("--baseline", type=Path, default=ROOT / "old" / "submission_v26_main.py")
    parser.add_argument("--maps-dir", type=Path, default=ROOT / "maps")
    parser.add_argument("--fcode", default="fcode")
    parser.add_argument("--skip-benchmark", action="store_true")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=55)
    parser.add_argument("--max-tokens", type=int, default=2_000)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "analysis_data" / "qwen_loop" / "latest")
    args = parser.parse_args()
    if not 1 <= args.rounds <= 5:
        parser.error("--rounds must be from 1 through 5")
    if not 1 <= args.timeout <= 55:
        parser.error("--timeout must be from 1 through 55")
    if not 512 <= args.max_tokens <= 6_000:
        parser.error("--max-tokens must be from 512 through 6000")
    if not args.source.is_file() or not args.baseline.is_file():
        parser.error("source and black-box baseline must exist")

    try:
        models = available_models(DEFAULT_BASE_URL, args.timeout)
    except Exception as error:  # local endpoint diagnostics are user-facing
        parser.error(f"local llama.cpp endpoint unavailable: {error}")
    if not models:
        parser.error("no local model is currently loaded")
    model = models[0]
    maps = sorted(args.maps_dir.glob("*.map26"))
    if not maps:
        parser.error("no official maps found; run fcode maps sync")
    map_catalog = [parse_map(path) for path in maps]
    profile_path = ROOT / "analysis_data" / "ranker_profile_latest.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.is_file() else {}
    examples = ranker_examples(ROOT / "real_matches" / "top_rankers")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    local_path = args.output_dir / "local_benchmark.json"
    if args.skip_benchmark and local_path.is_file():
        local = json.loads(local_path.read_text(encoding="utf-8"))
    elif args.skip_benchmark:
        parser.error("--skip-benchmark requires an existing local_benchmark.json in --output-dir")
    else:
        local = benchmark(args.source, args.baseline, maps, args.fcode)
        local_path.write_text(json.dumps(local, indent=2) + "\n", encoding="utf-8")

    source = args.source.read_text(encoding="utf-8")
    memo = ask(model, analyst_prompt(source, map_catalog, profile, examples, local), args.timeout, args.max_tokens)
    (args.output_dir / "analyst.md").write_text(memo + "\n", encoding="utf-8")
    critique: str | None = None
    accepted: str | None = None
    for round_number in range(1, args.rounds + 1):
        proposal = ask(model, implementer_prompt(source, memo, critique), args.timeout, args.max_tokens)
        (args.output_dir / f"proposal_{round_number}.md").write_text(proposal + "\n", encoding="utf-8")
        critique = ask(model, critic_prompt(source, memo, proposal, map_catalog, local), args.timeout, args.max_tokens)
        (args.output_dir / f"critic_{round_number}.md").write_text(critique + "\n", encoding="utf-8")
        if "VERDICT: ACCEPT" in critique.upper() and "NO_SAFE_PATCH" not in proposal:
            accepted = proposal
            break
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": model,
        "source": str(args.source),
        "baseline": str(args.baseline),
        "maps": [path.name for path in maps],
        "benchmark": str(local_path),
        "analyst": "analyst.md",
        "accepted_proposal": "accepted.patch" if accepted else None,
        "rounds": args.rounds,
    }
    if accepted:
        (args.output_dir / "accepted.patch").write_text(accepted + "\n", encoding="utf-8")
    (args.output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
