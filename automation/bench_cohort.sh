#!/usr/bin/env bash
# Queue the active submission against the frozen benchmark cohort.
#
# The platform allows five unrated matches per ten minutes, so this queues five,
# waits out the window, and queues the rest. It exits non-zero if any challenge
# fails, because a silent partial queue reads exactly like a finished benchmark
# and has already cost one wasted wait.
#
#     automation/bench_cohort.sh [cohort file]
#
# Defaults to the full twelve-team cohort.txt, which is three windows.  Pass
# automation/cohort_10.txt to run the ten-team version in two.
#
# Then watch the results with automation/ladder_report.py, or the per-opponent
# breakdown in automation/cohort_report.py.
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COHORT="${1:-$ROOT/automation/cohort.txt}"

if [[ ! -f "$COHORT" ]]; then
    echo "missing cohort file: $COHORT" >&2
    exit 2
fi

queued=0
failed=0
index=0

while read -r id name _rating; do
    [[ -z "${id:-}" || "$id" == \#* ]] && continue
    index=$((index + 1))
    if fcode match unrated "$id" >/dev/null 2>&1; then
        echo "queued $name"
        queued=$((queued + 1))
    else
        echo "FAILED $name" >&2
        failed=$((failed + 1))
    fi
    # Five per ten minutes. Pause only when more remain.
    if (( index % 5 == 0 )); then
        remaining=$(grep -cvE '^\s*(#|$)' "$COHORT")
        if (( index < remaining )); then
            echo "-- rate limit window, waiting 11 minutes --"
            sleep 660
        fi
    fi
done < "$COHORT"

echo "queued $queued, failed $failed"
(( failed == 0 ))
