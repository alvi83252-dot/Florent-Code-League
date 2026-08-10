#!/usr/bin/env bash
# Bring every opponent in a head-to-head cohort up to N matches for the active
# version, retrying across rate-limit windows.
#
# bench_cohort.sh queues a fixed list once and reports what failed; this closes
# the gap afterwards.  It exists because two things silently cost matches in
# the v40/v46 run: the platform rejects a challenge to an opponent whose
# previous match is still running, and a queue that lands inside a window
# already spent by an earlier command fails all five at once.
#
#     automation/topup_h2h.sh automation/cohort_h2h.txt 2 2026-08-09T01:15:00Z
#
# Counts only matches created after the cutoff, so earlier runs of the same
# version against the same teams are not mistaken for this one.
set -u

COHORT="${1:?cohort file}"
WANT="${2:?matches per opponent}"
SINCE="${3:?ISO cutoff}"

version() { fcode status 2>/dev/null | sed -n 's/.*Active bot: v\([0-9]*\).*/\1/p'; }
ACTIVE="$(version)"
echo "active version v${ACTIVE}, want ${WANT} per opponent since ${SINCE}"

count_for() {
    python3 - "$1" "$SINCE" "$ACTIVE" <<'PY'
import json, subprocess, sys
name, since, active = sys.argv[1], sys.argv[2], int(sys.argv[3])
US = "Powerpuff Girls"
data = json.loads(subprocess.run(
    ["fcode", "match", "list", "--mine", "--type", "unrated", "--json", "--limit", "60"],
    capture_output=True, text=True).stdout)
total = 0
for match in data["matches"]:
    if match["createdAt"] < since:
        continue
    ours = match["teamAVersion"] if match["teamAName"] == US else match["teamBVersion"]
    opponent = match["teamBName"] if match["teamAName"] == US else match["teamAName"]
    if ours == active and opponent.replace(" ", "_") == name.replace(" ", "_"):
        total += 1
print(total)
PY
}

for attempt in $(seq 1 8); do
    missing=0
    queued=0
    while read -r id name _rating; do
        [[ -z "${id:-}" || "$id" == \#* ]] && continue
        have="$(count_for "$name")"
        (( have >= WANT )) && continue
        missing=$((missing + 1))
        if (( queued >= 5 )); then
            continue
        fi
        if fcode match unrated "$id" >/dev/null 2>&1; then
            echo "  queued $name ($((have + 1))/$WANT)"
            queued=$((queued + 1))
        else
            echo "  rate limited on $name" >&2
            queued=5
        fi
    done < <(sort -u "$COHORT")

    if (( missing == 0 )); then
        echo "complete: every opponent has ${WANT} matches"
        exit 0
    fi
    echo "pass ${attempt}: ${missing} still short, waiting 11 minutes"
    sleep 660
done

echo "gave up with matches still missing" >&2
exit 1
