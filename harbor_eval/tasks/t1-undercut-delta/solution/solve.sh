#!/bin/bash
set -euo pipefail
cd /app
python -m backend.run_task undercut --out /app/output
