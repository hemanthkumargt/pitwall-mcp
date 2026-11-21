# t1-undercut-delta

Compute the exact undercut net pit-stop delta between VER and NOR (tolerance +-0.05 s).

Run `python -m backend.run_task undercut --out /app/output` (MOCK_LLM=true). Artifacts: `analysis.json`, `script.py`.
The verifier recomputes ground truth directly from the telemetry fixtures with pandas.
