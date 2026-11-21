# t3-tyre-cliff

Identify the exact lap where thermal tyre degradation caused a >0.4 s/lap pace cliff.

Run `python -m backend.run_task cliff --out /app/output` (MOCK_LLM=true). Artifacts: `analysis.json`, `script.py`.
The verifier recomputes ground truth directly from the telemetry fixtures with pandas.
