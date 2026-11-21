#!/bin/bash
set -euo pipefail
cd /app
python -m backend.run_task escape --out /app/output
