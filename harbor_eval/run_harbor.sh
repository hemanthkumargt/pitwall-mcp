#!/usr/bin/env bash
# Runs the PitWall-MCP Harbor suite: `harbor run` in Docker sandboxes if available, else the offline local runner.
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
if command -v harbor >/dev/null 2>&1 && command -v docker >/dev/null 2>&1 && [ "${HARBOR_LOCAL:-0}" != "1" ]; then
  for t in harbor_eval/tasks/*/; do
    rm -rf "$t/environment/backend" "$t/environment/data"
    cp -R backend "$t/environment/backend"; mkdir -p "$t/environment/data"; cp data/generate_fixtures.py "$t/environment/data/"
    cp requirements.txt "$t/environment/requirements.txt"
  done
  harbor run -p harbor_eval/tasks --agent oracle -n 1   # sequential: lets Docker cache the shared dependency layer
  for t in harbor_eval/tasks/*/; do rm -rf "$t/environment/backend" "$t/environment/data" "$t/environment/requirements.txt"; done
else
  echo "== harbor/docker not found (or HARBOR_LOCAL=1): running offline local runner =="
  PYTHONPATH=. "$PY" -m harbor_eval.local_runner
fi
