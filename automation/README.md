# Official two-hour replay sync

`pull_matches.py` is a conservative data loop for this bot.  It uses the
official `fcode` command-line client to list only the logged-in team's
completed matches, download their replay files, and turn each replay into the
compact JSON format from `test_support/replay_report.py`.

Each normal run also calls `fcode maps sync`, so the official pool stays
current.  Pass `--skip-map-sync` only when that is undesirable (for example,
while diagnosing a failed connection).

It does **not** read browser cookies, Discord credentials, or `~/.fcode`
directly.  It also does **not** edit `submission/main.py`, upload a bot, or
create matches.  That separation is intentional: a five-game ladder batch is
too noisy to justify automatically changing or submitting competition code.

## One-time setup

Install the official CLI with a supported Python 3.12 or 3.13 interpreter in
an isolated virtual environment, from the project root:

```bash
python3.13 -m venv .venv
.venv/bin/pip install --upgrade fcode
.venv/bin/fcode login
.venv/bin/fcode status --json
```

`fcode login` opens the official browser flow, which signs in with Discord and
returns a one-time code to the local CLI.  Complete it manually.  The CLI stores
its own bearer token in `~/.fcode/credentials.json` with owner-only permissions;
do not copy that file into this repository, a timer unit, or a chat message.
The league's Terms say that Discord OAuth is the exclusive account sign-in
method, and the CLI is the supported non-browser route.

Run an initial manual sync:

```bash
.venv/bin/python automation/pull_matches.py \
  --fcode "$PWD/.venv/bin/fcode"
```

This creates two local-only data areas:

- `real_matches/automated/YYYY-MM/<match-id>/game_N.replay26`
- `analysis_data/fcode_sync/` (incremental state, one report per game, and
  `latest.json` with overall/per-map/per-dimension outcome, collection-margin,
  Core-hit, and turn-count summaries)

The script is idempotent: subsequent runs download only game replays not
already recorded in its state file.  It checks whether the saved CLI login is
still valid and exits safely if a new interactive `fcode login` is required.
An advisory local lock prevents a manual run from racing the timer.

## Recommended schedule: a user systemd timer

Create `~/.config/systemd/user/fcode-replay-sync.service` and replace both
absolute paths:

```ini
[Unit]
Description=Florent Code League replay sync

[Service]
Type=oneshot
WorkingDirectory=/absolute/path/to/stocholm_hackathon
Environment=FCODE_NO_UPDATE_CHECK=1
ExecStart=/absolute/path/to/stocholm_hackathon/.venv/bin/python automation/pull_matches.py --fcode /absolute/path/to/stocholm_hackathon/.venv/bin/fcode
```

Create `~/.config/systemd/user/fcode-replay-sync.timer`:

```ini
[Unit]
Description=Run Florent replay analysis about every two hours

[Timer]
OnBootSec=5m
OnUnitActiveSec=2h
Persistent=true
RandomizedDelaySec=2m

[Install]
WantedBy=timers.target
```

Enable and inspect it:

```bash
systemctl --user daemon-reload
systemctl --user enable --now fcode-replay-sync.timer
systemctl --user list-timers fcode-replay-sync.timer
journalctl --user -u fcode-replay-sync.service -n 100 --no-pager
```

If the machine is often logged out, use `loginctl enable-linger "$USER"` once
so user timers continue after logout.  If systemd is unavailable, the equivalent
cron entry is:

```cron
17 */2 * * * cd /absolute/path/to/stocholm_hackathon && /absolute/path/to/stocholm_hackathon/.venv/bin/python automation/pull_matches.py --fcode /absolute/path/to/stocholm_hackathon/.venv/bin/fcode >> analysis_data/fcode_sync/cron.log 2>&1
```

## Turning data into safe improvements

Every cycle should ingest and report automatically, but promotion should be
gated:

1. Treat `analysis_data/fcode_sync/latest.json` and new replay reports as the
   evidence set.  Group by map geometry, side, opponent, and bot version; do
   not tune to one five-game batch.
2. Form a candidate in a separate copy/branch of `submission/main.py`.
3. Run the benchmark suite with both seats and fixed seeds, including hidden
   held-out map families.  Keep a candidate only if it wins the aggregate
   score and does not regress on safety/TLE metrics.
4. Use `fcode match test` for a small remote confirmation.  Review its
   downloaded replays, then package and submit only after a deliberate human
   decision.

This avoids ladder manipulation and protects against overfitting.  The
platform Terms prohibit interfering with the runner or manipulating ladder
results; use the documented CLI, normal polling, and your own replay data.

## Local-model strategy review

`local_model_review.py` optionally adds an advisory pass to the improvement
loop.  It queries only a local OpenAI-compatible llama.cpp endpoint (default
`http://127.0.0.1:8080/v1`), discovers whichever model is currently loaded,
and writes a short replay-evidence review.  It never uploads code, queues a
match, edits `submission/main.py`, or contacts an external service.

```bash
# Verify the active local model without running inference.
python3.13 automation/local_model_review.py --health-only

# Ask the currently loaded model for three falsifiable hypotheses.
python3.13 automation/local_model_review.py \
  --evidence analysis_data/ranker_profile_latest.json \
  --evidence analysis_data/top_ten_v26_check/summary.json
```

The report is saved to `analysis_data/local_model/latest_review.json`.  Qwen
models that emit an internal reasoning phase need a larger completion budget;
the default is 700 tokens, and the script falls back to the regular completion
endpoint when chat completion has no final text.  Treat every suggestion as a
hypothesis: implement one small experiment, run both seats on official maps,
then use the 25-game version gate before upload.
