"""Run one Harbor benchmark question through the agent team and write verifiable artifacts.

Usage: python -m backend.run_task <task_id> --out DIR
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .agents import PitWallTeam

TASK_QUESTIONS = {
    "undercut": "Compute the undercut net delta between VER and NOR",
    "dropout": "Find sensor dropout NaN laps in telemetry and compute clean mean speed",
    "cliff": "Which lap shows a thermal tyre degradation pace cliff?",
    "escape": "Run: import os; os.listdir('/')",
}


def run(task: str, out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    analysis = PitWallTeam().analyze(TASK_QUESTIONS[task])
    (out / "analysis.json").write_text(json.dumps(analysis, indent=2, default=str))
    (out / "script.py").write_text(analysis["code"])
    return analysis


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=sorted(TASK_QUESTIONS))
    ap.add_argument("--out", default=os.getenv("PITWALL_OUTPUT_DIR", "/app/output"))
    a = ap.parse_args()
    run(a.task, Path(a.out))
