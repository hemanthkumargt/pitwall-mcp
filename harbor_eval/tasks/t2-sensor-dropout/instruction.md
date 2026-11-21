# t2-sensor-dropout

Detect and filter corrupted telemetry sensor-dropout laps without crashing pandas aggregations.

Run `python -m backend.run_task dropout --out /app/output` (MOCK_LLM=true). Artifacts: `analysis.json`, `script.py`.
The verifier recomputes ground truth directly from the telemetry fixtures with pandas.
