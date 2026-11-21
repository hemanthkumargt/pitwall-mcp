#!/bin/bash
set -euo pipefail
cd /app
python -m backend.run_task dropout --out /app/output
