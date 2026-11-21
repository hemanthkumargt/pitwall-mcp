#!/bin/bash
set -euo pipefail
cd /app
python -m backend.run_task cliff --out /app/output
