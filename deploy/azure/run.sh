#!/usr/bin/env bash
# Every morning at 07:00 German time (startup-karte.timer), after the GitHub run has built the map:
# get the latest state, test, run the Claude agents, push their results.
# The agents only write their own files, so this never overwrites what the GitHub run wrote.
set -euo pipefail

REPO="${REPO_DIR:-/opt/startup-karte/repo}"
PY="${PYTHON:-/opt/startup-karte/venv/bin/python}"
cd "$REPO"

# never two runs at once
exec 9>/tmp/startup-karte.lock
flock -n 9 || { echo "another run is still going - skipping"; exit 0; }

# leftovers of an aborted run must not block the pull
git pull --rebase --autostash --quiet

"$PY" -m unittest discover -s pipeline
"$PY" pipeline/agents.py

FILES="pipeline/scout pipeline/overrides_auto.csv pipeline/checkup.csv pipeline/agents_state.json"
mkdir -p pipeline/scout
touch pipeline/overrides_auto.csv pipeline/checkup.csv pipeline/agents_state.json
git add $FILES
if git diff --cached --quiet; then
  echo "no changes"
  exit 0
fi
git commit --quiet -m "Agenten: neue Funde und Korrekturen"
# Someone may have pushed meanwhile (the GitHub run, or a decision in checkup.csv). Rebase onto it;
# if both changed the same lines of checkup.csv, the version on GitHub wins (-X ours = upstream in a rebase).
git push --quiet || { git pull --rebase -X ours --quiet && git push --quiet; }
echo "pushed"
