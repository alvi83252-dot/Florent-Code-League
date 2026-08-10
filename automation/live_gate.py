"""The authoritative promotion gate: judge a candidate against real players.

This replaces every earlier testing flow in this project -- the 25-game paired
``version_gate.py``, the local A/B harnesses, and the Core-defence referee.
Those are retired under ``old/toolchain_pre_i53/``.

Why: local instruments judged strength wrong, repeatedly and in the same
direction.  Seven candidates across I48-I52 were "not worse" on every local
measure; the two that reached a remote gate came back **10-15 and 11-14**.  The
one local referee that did work only saw Core defence, and I52 showed the
mechanism it needed to test was unreachable locally -- against every creep we
own, ``_try_offensive_platform`` is never called and ``_knows_enemy_economy``
never fires.  Measuring against real opponents removes that whole class of
error.

The protocol, per I53:

1. Wait for a **ladder match to conclude**, which opens the widest gap before
   the next one.
2. Record the current authoritative version.
3. Upload the candidate and **activate** it.
4. Issue **5 unrated challenges** against a frozen opponent cohort.
5. Collect the scores and the replays.
6. **Restore the authoritative version, unconditionally.**
7. If the candidate beat the authoritative version's record against the same
   cohort, it becomes the new authoritative version.

Unrated matches do not affect rating.  The exposure this flow does carry is
step 3 to 6: a ladder match scheduled in that window is played by the
candidate.  Ladder matches fire roughly every ten minutes, so the run starts
straight after one concludes, restores the moment the five challenges finish,
and restores on any error, interrupt, or deadline.  ``--restore`` force-reverts
at any time.

    # measure the authoritative bot against the cohort (no switching at all)
    python3.13 automation/live_gate.py --baseline

    # judge a candidate
    python3.13 automation/live_gate.py candidate.zip --name relay-siege-thing

    # finish an interrupted run / emergency revert
    python3.13 automation/live_gate.py --collect
    python3.13 automation/live_gate.py --restore
"""

from __future__ import annotations

import argparse
import atexit
import json
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "analysis_data" / "live_gate"
STATE = HOME / "state.json"
COHORT = HOME / "cohort.json"
RECORD = HOME / "record.json"
REPLAYS = ROOT / "real_matches" / "live_gate"

OWN_TEAM = "0c1fea85-495c-41e3-bb30-f6665ddd2cd4"
CHALLENGES = 5
# The gate measures against the rank band the standing goal has to take a place
# from -- a top-16 finish -- and never against teams we already outrank.
COHORT_RANK_LOW = 9
COHORT_RANK_HIGH = 13
# A single five-opponent cohort cannot separate "broadly better" from "worse at
# one matchup".  Measured at I54: v49 scores 7-18 against ranks 9-13, and *five
# of those seven wins are one opponent*.  Three structurally different
# candidates each converted two 0-5 sweeps into wins and gave the one dominated
# matchup back, and all three landed on 6-7 wins.  A full evaluation is
# therefore two slices -- ten opponents, fifty games -- so no single matchup
# carries more than a tenth of the verdict.
FULL_EVALUATION_SLICES = 2
# Minimum game margin before --promote will act.  Measured at I55: the same bot
# against the same opponent swung four games in five between two runs, and one
# slice of a candidate that was two games *behind* overall still reported
# "BETTER" on a +1 margin.  Promoting on that is how a rank gets given back.
PROMOTE_MIN_MARGIN = 8
# A candidate run measures only the candidate.  The authoritative side is read
# from the pooled historical record for that cohort, and only re-measured when
# the cohort's membership has changed on the ladder or the pool holds fewer
# than this many games for the active version.  Halves the match cost of a
# candidate, which roughly doubles the iteration rate.
MIN_BASELINE_GAMES = 25
# Hard ceiling on how long the candidate may stay active, whatever happens to
# the matches.  Ladder matches were observed firing about every ten minutes.
ACTIVE_DEADLINE_SECONDS = 480
# Matches keep running after the authoritative bot is restored, so results may
# be collected well past the active window.
COLLECT_DEADLINE_SECONDS = 900
POLL_SECONDS = 20


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fcode(*args: str, timeout: int = 180) -> Any:
    """Run one fcode command and parse its JSON, or raise with its output."""

    completed = subprocess.run(
        ["fcode", *args],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    text = completed.stdout.strip()
    if completed.returncode != 0:
        raise RuntimeError(f"fcode {' '.join(args)} failed: {text[:400]}")
    # Some endpoints return an object and some a bare array, so find whichever
    # bracket opens first rather than assuming an object.
    candidates = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not candidates:
        return text
    try:
        return json.loads(text[min(candidates):])
    except json.JSONDecodeError:
        return text


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


# ----------------------------------------------------------------- platform


def active_version() -> int:
    """The version the platform will use for the next ladder match."""

    rows = fcode("submission", "list", "--json")
    if isinstance(rows, dict):
        rows = rows.get("submissions", [])
    for row in rows:
        if row.get("isActive") or row.get("active"):
            return int(row["version"])
    raise RuntimeError("no active submission reported by fcode")


def activate(version: int) -> None:
    fcode("submission", "activate", str(version), "--json")


def mine(limit: int = 25) -> list[dict[str, Any]]:
    payload = fcode("match", "list", "--mine", "--limit", str(limit), "--json")
    return payload["matches"] if isinstance(payload, dict) else payload


def latest_ladder() -> dict[str, Any] | None:
    for match in mine(40):
        if match.get("triggeredBy") == "ladder" and match.get("status") == "complete":
            return match
    return None


def wait_for_ladder_boundary(quiet: bool = False) -> None:
    """Block until a ladder match completes, so the window ahead is widest."""

    start = latest_ladder()
    marker = start.get("completedAt") if start else None
    if not quiet:
        print(f"waiting for a ladder match to conclude (last: {marker})", file=sys.stderr)
    deadline = time.time() + 20 * 60
    while time.time() < deadline:
        time.sleep(POLL_SECONDS)
        current = latest_ladder()
        if current and current.get("completedAt") != marker:
            if not quiet:
                print(f"ladder match concluded at {current['completedAt']}", file=sys.stderr)
            return
    raise RuntimeError("no ladder match concluded within 20 minutes")


def unrated_in_window(minutes: int = 10) -> list[datetime]:
    """When our recent unrated matches were created, newest first."""

    cutoff = time.time() - minutes * 60
    stamps = []
    for match in mine(40):
        if match.get("triggeredBy") != "unrated":
            continue
        raw = match.get("createdAt")
        if not raw:
            continue
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if when.timestamp() >= cutoff:
            stamps.append(when)
    return sorted(stamps, reverse=True)


def wait_for_quota(need: int = CHALLENGES, quiet: bool = False) -> None:
    """Block until the platform will accept ``need`` unrated challenges.

    The limit is five per rolling ten minutes, which is exactly what one run
    costs, so consecutive runs *always* collide.  Waiting here -- before the
    candidate is activated -- is what keeps that collision from being paid for
    in ladder exposure.
    """

    deadline = time.time() + 22 * 60
    while time.time() < deadline:
        used = unrated_in_window()
        if len(used) + need <= CHALLENGES:
            return
        # The window frees up when the oldest match in it ages out.
        oldest = used[-1].timestamp()
        wait = max(20.0, oldest + 10 * 60 - time.time() + 10)
        if not quiet:
            print(f"quota: {len(used)}/5 used in the last 10 minutes, "
                  f"waiting {wait:.0f}s", file=sys.stderr)
        time.sleep(min(wait, 90))
    raise RuntimeError("unrated quota did not free up within 22 minutes")


def score(match: dict[str, Any]) -> tuple[int, int]:
    """(our games won, their games won) for one completed match."""

    if match["teamAId"] == OWN_TEAM:
        return int(match["scoreA"]), int(match["scoreB"])
    return int(match["scoreB"]), int(match["scoreA"])


def opponent_of(match: dict[str, Any]) -> str:
    return (
        match["teamBName"] if match["teamAId"] == OWN_TEAM else match["teamAName"]
    )


# ------------------------------------------------------------------- cohort


def pool_baseline(record: dict[str, Any], key: str, result: dict[str, Any]) -> None:
    """Accumulate an authoritative measurement instead of overwriting it."""

    book = record.setdefault("authoritative_by_cohort", {})
    prior = book.get(key)
    if prior and prior.get("version") == result["version"]:
        result = {
            **result,
            "games_won": prior["games_won"] + result["games_won"],
            "games_lost": prior["games_lost"] + result["games_lost"],
            "runs": prior.get("runs", 1) + 1,
        }
        total = result["games_won"] + result["games_lost"]
        result["games"] = total
        result["game_win_rate"] = round(result["games_won"] / total, 4)
    else:
        result = {**result, "runs": 1}
    result.setdefault("opponent_versions", {})
    book[key] = result
    record["authoritative"] = result


def baseline_is_usable(
    record: dict[str, Any], key: str, version: int, cohort: list[dict[str, str]]
) -> tuple[bool, str]:
    """Whether the stored authoritative record may stand in for a fresh run."""

    stored = record.get("authoritative_by_cohort", {}).get(key)
    if not stored:
        return False, "no stored record for this cohort"
    if stored.get("version") != version:
        return False, f"stored record is v{stored.get('version')}, active is v{version}"
    if stored.get("games", 0) < MIN_BASELINE_GAMES:
        return False, f"only {stored.get('games', 0)} stored games"
    was = stored.get("opponent_versions") or {}
    now = cohort_versions(cohort)
    changed = sorted(
        team["name"] for team in cohort
        if team["id"] in now and team["id"] in was
        and now[team["id"]] != was[team["id"]]
    )
    if changed:
        return False, "opponents submitted new bots: " + ", ".join(changed)
    if not was:
        return False, "no opponent versions recorded with the stored baseline"
    return True, f"{stored['games']} stored games over {stored.get('runs', 1)} run(s)"


def cohort_versions(cohort: list[dict[str, str]]) -> dict[str, int]:
    """Each cohort team's current submission version, from its latest match.

    This is what "the rankings change" has to mean in practice.  Comparing who
    occupies a rank is useless -- the ladder reshuffles every few minutes and
    the check never passes.  What actually invalidates a stored baseline is the
    *opponent* changing: a team submitting a new bot makes yesterday's record a
    measurement of a bot that no longer exists.  Listing calls are free and
    create no matches.
    """

    versions: dict[str, int] = {}
    for team in cohort:
        try:
            matches = fcode(
                "match", "list", "--team", team["id"], "--limit", "1", "--json"
            )
            if isinstance(matches, dict):
                matches = matches.get("matches", [])
            if not matches:
                continue
            match = matches[0]
            side = "A" if match.get("teamAId") == team["id"] else "B"
            version = match.get(f"team{side}Version")
            if version is not None:
                versions[team["id"]] = int(version)
        except Exception:
            continue
    return versions


def cohort_id(low: int, high: int, slice_index: int) -> str:
    return f"r{low}_{high}_s{slice_index}"


def load_cohort(
    size: int = CHALLENGES,
    low: int = COHORT_RANK_LOW,
    high: int = COHORT_RANK_HIGH,
    slice_index: int = 0,
) -> list[dict[str, str]]:
    """A frozen opponent list, so candidate and baseline face the same bots.

    The cohort is a **rank band**, and which band is a real decision.

    The standing goal is a **top-16 finish**, so the gate measures against the
    teams that place has to be taken from: **ranks 9-13** by default.  Never
    below that band -- beating teams we already outrank proves nothing about
    the goal.

    The band also has to be able to resolve a change.  Measured against ranks
    1-5, the authoritative bot scored **2-23 (8.0%)**; at that floor a real
    improvement moves the result from 2 wins to 3, which is indistinguishable
    from noise over 25 games.  Ranks 9-13 sit above us but within reach, so
    the score has room to move in both directions.

    Where the bot stands overall is a different question, answered by
    ``automation/top_ten.py``.
    """

    path = HOME / f"cohort_{cohort_id(low, high, slice_index)}.json"
    cohort = read_json(path, None)
    if cohort:
        return cohort
    # ``--limit`` matters: the default listing is the top 20, which on a
    # 116-team ladder does not contain us at all.
    ladder = fcode("ladder", "--limit", "200", "--json")
    if isinstance(ladder, dict):
        ladder = ladder.get("teams") or ladder.get("rankings") or []
    ranked = [
        {
            "id": row["teamId"],
            "name": row.get("teamName", row["teamId"]),
            "rank": rank,
            "rating": round(row.get("rating", 0.0)),
        }
        for rank, row in enumerate(ladder, start=1)
        if row.get("teamId")
    ]
    ours = next((t for t in ranked if t["id"] == OWN_TEAM), None)
    band = sorted(
        [t for t in ranked if t["id"] != OWN_TEAM and low <= t["rank"] <= high],
        key=lambda t: t["rank"],
    )
    start = slice_index * size
    picked = band[start:start + size]
    if len(picked) < size:
        raise RuntimeError(
            f"ranks {low}-{high} slice {slice_index} yielded only "
            f"{len(picked)} teams; widen the band deliberately"
        )
    if len(picked) < size:
        raise RuntimeError(f"ladder returned only {len(picked)} usable opponents")
    write_json(path, picked)
    here = f"we are #{ours['rank']} at {ours['rating']}" if ours else "our rank unknown"
    print(f"froze cohort {cohort_id(low, high, slice_index)} ({here}): "
          + ", ".join(f"{t['name']} #{t['rank']}" for t in picked), file=sys.stderr)
    return picked


# -------------------------------------------------------------------- rounds


def challenge(cohort: list[dict[str, str]]) -> list[str]:
    """Issue one unrated challenge per opponent; return the match ids."""

    ids: list[str] = []
    for team in cohort:
        try:
            result = fcode("match", "unrated", team["id"], "--json")
        except RuntimeError as error:
            print(f"  challenge to {team['name']} refused: {error}", file=sys.stderr)
            continue
        match_id = (result or {}).get("id") or (result or {}).get("matchId")
        if match_id:
            ids.append(match_id)
            print(f"  challenged {team['name']} -> {match_id}", file=sys.stderr)
    return ids


def await_matches(ids: list[str], deadline: float) -> dict[str, dict[str, Any]]:
    """Poll until every match completes or the deadline passes."""

    done: dict[str, dict[str, Any]] = {}
    while ids and time.time() < deadline:
        time.sleep(POLL_SECONDS)
        index = {m["id"]: m for m in mine(40)}
        for match_id in list(ids):
            match = index.get(match_id)
            if match and match.get("status") == "complete":
                done[match_id] = match
                ids.remove(match_id)
        print(f"  {len(done)} complete, {len(ids)} outstanding", file=sys.stderr)
    return done


def fetch_replays(ids: list[str], label: str) -> int:
    target = REPLAYS / label
    target.mkdir(parents=True, exist_ok=True)
    saved = 0
    for match_id in ids:
        for game in range(1, 6):
            out = target / f"{match_id}_game_{game}.replay26"
            if out.is_file():
                saved += 1
                continue
            try:
                subprocess.run(
                    ["fcode", "match", "replay", match_id, "-g", str(game),
                     "-o", str(out)],
                    cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=180, check=True,
                )
                saved += int(out.is_file())
            except Exception:
                continue
    return saved


def tally(matches: dict[str, dict[str, Any]]) -> dict[str, Any]:
    games_won = games_lost = 0
    rows = []
    for match_id, match in matches.items():
        ours, theirs = score(match)
        games_won += ours
        games_lost += theirs
        rows.append({
            "match_id": match_id,
            "opponent": opponent_of(match),
            "our_games": ours,
            "their_games": theirs,
        })
    total = games_won + games_lost
    return {
        "matches": len(matches),
        "games": total,
        "games_won": games_won,
        "games_lost": games_lost,
        "game_win_rate": round(games_won / total, 4) if total else 0.0,
        "per_opponent": sorted(rows, key=lambda r: r["opponent"]),
    }


# ---------------------------------------------------------------------- runs


def restore(force: bool = False) -> None:
    """Put the authoritative version back. Safe to call repeatedly."""

    state = read_json(STATE, {})
    authoritative = state.get("authoritative_version")
    if not authoritative:
        if force:
            print("no authoritative version recorded; nothing to restore", file=sys.stderr)
        return
    if state.get("phase") == "restored" and not force:
        return
    try:
        if active_version() != authoritative:
            activate(authoritative)
            print(f"restored authoritative version v{authoritative}", file=sys.stderr)
        state["phase"] = "restored"
        state["restored_at"] = now()
        write_json(STATE, state)
    except Exception as error:  # pragma: no cover - last-ditch path
        print(f"RESTORE FAILED: {error}\n"
              f"Run: fcode submission activate {authoritative}", file=sys.stderr)


def run_baseline(args: argparse.Namespace) -> int:
    """Measure the authoritative bot against the cohort. No switching at all."""

    cohort = load_cohort(low=args.low, high=args.high, slice_index=args.slice)
    wait_for_quota()
    if not args.now:
        wait_for_ladder_boundary()
    version = active_version()
    print(f"measuring authoritative v{version} against the cohort", file=sys.stderr)
    ids = challenge(cohort)
    matches = await_matches(list(ids), time.time() + COLLECT_DEADLINE_SECONDS)
    result = tally(matches)
    result.update(version=version, kind="baseline", at=now(),
                  opponent_versions=cohort_versions(cohort))
    fetch_replays(list(matches), f"baseline_v{version}")
    key = cohort_id(args.low, args.high, args.slice)
    result["cohort"] = key
    record = read_json(RECORD, {})
    pool_baseline(record, key, result)
    write_json(RECORD, record)
    print(json.dumps(result, indent=1))
    return 0


def run_candidate(args: argparse.Namespace) -> int:
    cohort = load_cohort(low=args.low, high=args.high, slice_index=args.slice)
    authoritative = active_version()
    key = cohort_id(args.low, args.high, args.slice)
    record = read_json(RECORD, {})
    usable, why = baseline_is_usable(record, key, authoritative, cohort)
    if args.reuse_baseline and not usable:
        stored = record.get("authoritative_by_cohort", {}).get(key)
        if not stored:
            raise SystemExit(f"--reuse-baseline: nothing stored for {key}")
        print(f"authoritative baseline: FORCED reuse despite -- {why}", file=sys.stderr)
        usable = True
    if usable:
        print(f"authoritative baseline: reusing history -- {why}", file=sys.stderr)
    else:
        print(f"authoritative baseline must be re-measured: {why}", file=sys.stderr)
        run_baseline(args)
        record = read_json(RECORD, {})
    state = {
        "phase": "starting",
        "authoritative_version": authoritative,
        "started_at": now(),
    }
    write_json(STATE, state)

    # Restore on absolutely every exit path, including SIGINT/SIGTERM.
    atexit.register(restore)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: sys.exit(130))

    # Both waits happen *before* the candidate is activated.  Waiting for the
    # unrated quota with a candidate live would pay for a platform rate limit
    # in ladder exposure, which is the one cost this protocol exists to bound.
    wait_for_quota()
    if not args.now:
        wait_for_ladder_boundary()

    upload = fcode("submission", "upload", str(args.candidate),
                   "-n", args.name, "--json")
    candidate_version = int(upload.get("version") or upload["submission"]["version"])
    state.update(phase="uploaded", candidate_version=candidate_version)
    write_json(STATE, state)
    print(f"uploaded candidate as v{candidate_version}", file=sys.stderr)

    activate(candidate_version)
    state.update(phase="activated", activated_at=now())
    write_json(STATE, state)
    print(f"ACTIVE: v{candidate_version} (authoritative v{authoritative} held)",
          file=sys.stderr)

    deadline = time.time() + ACTIVE_DEADLINE_SECONDS
    try:
        ids = challenge(cohort)
        state.update(phase="challenged", match_ids=ids)
        write_json(STATE, state)
        matches = await_matches(list(ids), deadline)
    finally:
        restore()
    # The candidate is no longer active, so waiting for stragglers is free.
    outstanding = [i for i in ids if i not in matches]
    if outstanding:
        matches.update(
            await_matches(outstanding, time.time() + COLLECT_DEADLINE_SECONDS)
        )

    result = tally(matches)
    result.update(version=candidate_version, kind="candidate",
                  name=args.name, at=now())
    fetch_replays(list(matches), f"candidate_v{candidate_version}")

    result["cohort"] = key
    record = read_json(RECORD, {})
    baseline = record.get("authoritative_by_cohort", {}).get(key)
    record.setdefault("candidates", []).append(result)
    write_json(RECORD, record)

    print(json.dumps(result, indent=1))
    if not baseline:
        print("\nNo authoritative record yet -- run --baseline before judging.",
              file=sys.stderr)
        return 2
    # Compare *rates*, not raw win counts.  The authoritative record pools
    # across runs, so it can hold 50 games where a candidate run holds 25, and
    # subtracting the raw counts then reports a candidate that won a higher
    # share of its games as "behind".  That happened: 9-16 (36.0%) against a
    # pooled 12-38 (24.0%) printed as "-3 games".  Scale the baseline to the
    # candidate's sample first.
    expected = baseline["game_win_rate"] * result["games"]
    margin = result["games_won"] - expected
    better = margin >= PROMOTE_MIN_MARGIN
    print(f"\ncandidate  {result['games_won']}-{result['games_lost']} "
          f"({result['game_win_rate']:.1%}) over {result['games']} games",
          file=sys.stderr)
    print(f"authoritative v{baseline['version']}  "
          f"{baseline['games_won']}-{baseline['games_lost']} "
          f"({baseline['game_win_rate']:.1%}) over {baseline['games']} games",
          file=sys.stderr)
    if better:
        verdict = f"BETTER by {margin:+.1f} games -- promote"
    elif margin > 0:
        verdict = (f"ahead {margin:+.1f} games but inside the "
                   f"+/-{PROMOTE_MIN_MARGIN} noise band -- not resolvable, "
                   "re-run before trusting it")
    else:
        verdict = f"not better ({margin:+.1f} games) -- discard"
    print(f"VERDICT: {verdict}", file=sys.stderr)
    print("NOTE: this is one slice.  Promote on the combined margin across all "
          "slices, never on one.", file=sys.stderr)
    if better and args.promote:
        activate(candidate_version)
        state.update(phase="promoted", authoritative_version=candidate_version)
        write_json(STATE, state)
        record["authoritative"] = result
        write_json(RECORD, record)
        print(f"PROMOTED: v{candidate_version} is now authoritative and active",
              file=sys.stderr)
    return 0 if better else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", type=Path)
    parser.add_argument("--name", default=None, help="submission name for the upload")
    parser.add_argument("--baseline", action="store_true",
                        help="measure the authoritative bot; never switches")
    parser.add_argument("--restore", action="store_true",
                        help="force the authoritative version active and exit")
    parser.add_argument("--collect", action="store_true",
                        help="finish an interrupted run from state.json")
    parser.add_argument("--promote", action="store_true",
                        help="activate the candidate if it wins")
    parser.add_argument("--ranks", default=f"{COHORT_RANK_LOW}-{COHORT_RANK_HIGH}",
                        help="ladder rank band for the cohort, e.g. 9-18")
    parser.add_argument("--slice", type=int, default=0,
                        help="which group of five inside the band (0, 1, ...)")
    parser.add_argument("--reuse-baseline", action="store_true",
                        help="use the stored authoritative record even if it "
                             "looks stale; measures the candidate only")
    parser.add_argument("--now", action="store_true",
                        help="skip waiting for a ladder boundary (testing only)")
    args = parser.parse_args()

    low, _, high = args.ranks.partition("-")
    args.low, args.high = int(low), int(high or low)
    HOME.mkdir(parents=True, exist_ok=True)
    if args.restore:
        restore(force=True)
        return 0
    if args.collect:
        state = read_json(STATE, {})
        ids = state.get("match_ids") or []
        matches = await_matches(list(ids), time.time() + ACTIVE_DEADLINE_SECONDS)
        restore()
        print(json.dumps(tally(matches), indent=1))
        return 0
    if args.baseline:
        return run_baseline(args)
    if not args.candidate or not args.candidate.is_file():
        parser.error("give a candidate zip, or --baseline / --restore / --collect")
    if not args.name:
        args.name = f"cand-{args.candidate.stem}-{int(time.time())}"
    return run_candidate(args)


if __name__ == "__main__":
    sys.exit(main())
