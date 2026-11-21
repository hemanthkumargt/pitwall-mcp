"""Offline Harbor-equivalent runner (no Docker). Writes harbor_eval/results.json for the HUD scorecard."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "harbor_eval" / "tasks"


def run_task(task_dir: Path) -> dict:
    task = re.search(r"backend.run_task (\S+)", (task_dir / "solution" / "solve.sh").read_text()).group(1)
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "fixtures"
        env = {**os.environ, "MOCK_LLM": "true", "PYTHONPATH": str(ROOT), "PITWALL_DATA_DIR": str(data),
               "PITWALL_OUTPUT_DIR": f"{tmp}/out"}
        t0 = time.time()
        subprocess.run([sys.executable, str(ROOT / "data" / "generate_fixtures.py"), "--out", str(data)],
                       env=env, cwd=ROOT, capture_output=True, check=True)
        agent = subprocess.run([sys.executable, "-m", "backend.run_task", task, "--out", f"{tmp}/out"],
                               env=env, cwd=ROOT, capture_output=True, text=True)
        if agent.returncode != 0:
            return {"task": task_dir.name, "passed": False, "assertions": [], "error": agent.stderr[-500:]}
        ver = subprocess.run([sys.executable, "-m", "pytest", str(task_dir / "tests" / "test_outputs.py"), "-v",
                              "--no-header", "-p", "no:cacheprovider"], env=env, cwd=ROOT, capture_output=True, text=True)
    assertions = [{"name": n, "passed": s == "PASSED"} for n, s in
                  re.findall(r"test_outputs\.py::(\w+) (PASSED|FAILED|ERROR)", ver.stdout)]
    return {"task": task_dir.name, "scenario": task, "passed": ver.returncode == 0, "assertions": assertions,
            "tolerance_s": 0.05 if task == "undercut" else None, "seconds": round(time.time() - t0, 2)}


def main() -> int:
    results = [run_task(d) for d in sorted(TASKS.iterdir()) if d.is_dir()]
    score = sum(r["passed"] for r in results) / max(len(results), 1)
    (ROOT / "harbor_eval" / "results.json").write_text(json.dumps({"runner": "local", "score": score, "tasks": results}, indent=2))
    for r in results:
        print(("PASS " if r["passed"] else "FAIL ") + r["task"])
    print(f"score={score:.2f}")
    return 0 if score == 1.0 else 1


if __name__ == "__main__":
    sys.exit(main())
