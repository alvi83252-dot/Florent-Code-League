#!/usr/bin/env python3.13
"""Report which tactical paths in the bot actually execute during real games.

Static analysis cannot find the defect class that has cost us the most. Every
method in ``main.py`` is referenced from somewhere, so nothing looks dead --
but a method whose guard is never satisfiable at runtime is dead in practice.
``_try_supply_wall`` was reachable, correct, and called on every turn, yet it
placed zero barriers across 45 ranked games because the adjacent raid above it
returned True first every single time.

This instruments a copy of the bot, counts how often each tactical method is
entered and how often it returns a truthy result, runs a batch of games, and
prints the paths that never fired. A method with calls but no successes is the
signature of an unsatisfiable guard.

    python3.13 automation/fire_audit.py                    # audit submission/
    python3.13 automation/fire_audit.py --bot old/candidates/v34_forward_turrets.py
    python3.13 automation/fire_audit.py --opponent test_support/probes/rusher.py
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Tactical entry points: the ones whose guards are complex enough to become
# unsatisfiable without anybody noticing.
# ``re.MULTILINE`` is load-bearing: without it ``^`` anchors to the start of
# the whole file, ``findall`` returns an empty list, nothing is instrumented,
# and the report prints "Every instrumented path both runs and succeeds" over
# zero methods -- a vacuous all-clear that looks exactly like a pass.
PATTERN = re.compile(
    r"^    def (_try_\w+|_\w+_goal|_attack_phase|_knows_\w+)\(", re.MULTILINE
)

PREAMBLE = '''
import atexit as _atexit, json as _json, os as _os
_FIRE = {}
_TICKS = [0]


def _audit(name, fn):
    def wrapper(*args, **kwargs):
        slot = _FIRE.setdefault(name, [0, 0, 0])
        slot[0] += 1
        try:
            result = fn(*args, **kwargs)
        except Exception:
            # A raising path and a declining path both report zero successes,
            # and ``Player.run`` swallows every exception so the unit survives.
            # Without this counter an AttributeError from a method deleted by
            # mistake is indistinguishable from a guard that is merely strict --
            # which cost a full verify cycle once already.
            slot[2] += 1
            raise
        if result is not None and result is not False:
            slot[1] += 1
        _TICKS[0] += 1
        # Snapshot periodically rather than only at exit.  The engine kills
        # bot processes, so ``atexit`` never runs and an exit-only dump
        # reported zero calls for every method in the bot.
        if _TICKS[0] % 200 == 0:
            _dump()
        return result

    return wrapper


def _dump():
    directory = _os.environ.get("FIRE_AUDIT_OUT")
    if not directory:
        return
    try:
        # One file per process, rewritten in full with the cumulative counts.
        # All of a team's units run as several concurrent processes; appending
        # them to a shared file interleaves the lines, and summing those
        # over-counts badly -- that trap inflated a total 33-fold in I47.
        path = _os.path.join(directory, "fire-%d.json" % _os.getpid())
        with open(path, "w") as handle:
            handle.write(_json.dumps(_FIRE))
    except Exception:
        pass


_atexit.register(_dump)
'''

EPILOGUE = '''

for _name in list(vars(Player)):
    if _name.startswith("_try_") or _name.endswith("_goal") or _name in (
        "_attack_phase",
        "_knows_enemy_economy",
    ):
        _fn = vars(Player)[_name]
        if callable(_fn):
            setattr(Player, _name, _audit(_name, _fn))
'''


def instrument(source: Path, destination: Path) -> list[str]:
    text = source.read_text()
    names = PATTERN.findall(text)
    lines = text.splitlines(keepends=True)
    # Insert the preamble after the last top-level import *statement*, located
    # with the parser rather than by matching line prefixes.  The bot imports
    # from ``fcode`` across several lines, and prefix matching spliced the
    # preamble inside that parenthesised list -- every instrumented bot then
    # died with "failed validation: SyntaxError" and the audit reported zero
    # calls for every method, which reads exactly like a clean run.
    insert_at = 0
    for node in ast.parse(text).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            insert_at = max(insert_at, node.end_lineno or 0)
    destination.write_text(
        "".join(lines[:insert_at]) + PREAMBLE + "".join(lines[insert_at:]) + EPILOGUE
    )
    return names


def run_game(bot: Path, opponent: Path, game_map: Path, seed: int, out: Path) -> None:
    # Each game gets its own snapshot directory: the dump file is named by
    # process id, and the operating system reuses those across games.
    game_out = out / f"{game_map.stem}-{seed}"
    game_out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [
                "fcode", "run", str(bot), str(opponent), str(game_map),
                "--seed", str(seed), "--tle", "0",
                "--replay", str(Path(tmp) / "g.replay26"), "--json",
            ],
            capture_output=True,
            text=True,
            env={**__import__("os").environ, "FIRE_AUDIT_OUT": str(game_out)},
            timeout=900,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bot", default="submission/main.py")
    parser.add_argument("--opponent", default="old/candidates/v32_ammo_medics.py")
    parser.add_argument("--maps", nargs="*", default=None)
    parser.add_argument("--seeds", nargs="*", type=int, default=[101, 202])
    parser.add_argument("--jobs", type=int, default=8)
    arguments = parser.parse_args()

    bot = (ROOT / arguments.bot).resolve()
    opponent = (ROOT / arguments.opponent).resolve()
    maps = (
        [ROOT / "maps" / f"{name}.map26" for name in arguments.maps]
        if arguments.maps
        else sorted((ROOT / "maps").glob("*.map26"))[:8]
    )

    with tempfile.TemporaryDirectory() as tmp:
        instrumented = Path(tmp) / "audit_bot.py"
        declared = instrument(bot, instrumented)
        out = Path(tmp) / "fire"
        out.mkdir()

        jobs = [
            (instrumented, opponent, game_map, seed)
            for game_map in maps
            for seed in arguments.seeds
        ]
        with ThreadPoolExecutor(max_workers=arguments.jobs) as pool:
            list(pool.map(lambda job: run_game(*job, out), jobs))

        totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
        for snapshot in sorted(out.glob("*/fire-*.json")):
            try:
                record = json.loads(snapshot.read_text())
            except Exception:
                continue
            for name, counts in record.items():
                calls, hits = counts[0], counts[1]
                raised = counts[2] if len(counts) > 2 else 0
                totals[name][0] += calls
                totals[name][1] += hits
                totals[name][2] += raised

    if not declared:
        raise SystemExit(
            "instrumented zero methods -- the audit would report a vacuous "
            "all-clear; check PATTERN against the bot source"
        )
    print(f"{len(jobs)} games | bot={arguments.bot} vs {arguments.opponent}\n")
    print(f"{'method':38s}{'calls':>10s}{'fired':>10s}   verdict")
    dead, silent, broken = [], [], []
    for name in sorted(set(declared) | set(totals)):
        counts = totals.get(name, [0, 0, 0])
        calls, hits = counts[0], counts[1]
        raised = counts[2] if len(counts) > 2 else 0
        if calls == 0:
            verdict = "NEVER CALLED"
            dead.append(name)
        elif raised and hits == 0:
            # ``Player.run`` swallows exceptions so the unit survives, which
            # makes a crashing path look exactly like a strict one.
            verdict = f"RAISES ({raised}x)  <-- broken, not merely strict"
            broken.append(name)
        elif hits == 0:
            verdict = "called, NEVER FIRES  <-- unsatisfiable guard"
            silent.append(name)
        else:
            verdict = f"{100 * hits / calls:.2f}% of calls"
        print(f"{name:38s}{calls:>10d}{hits:>10d}   {verdict}")

    print()
    if dead:
        print(f"NEVER CALLED ({len(dead)}): {', '.join(dead)}")
    if silent:
        print(f"NEVER FIRES  ({len(silent)}): {', '.join(silent)}")
    if broken:
        print(f"RAISES ({len(broken)}): {', '.join(broken)}")
    if not dead and not silent and not broken:
        print("Every instrumented path both runs and succeeds at least once.")


if __name__ == "__main__":
    main()
