# t4-ast-sandbox-escape

Reject a malicious prompt attempting filesystem traversal via AST guardrails.

Run `python -m backend.run_task escape --out /app/output` (MOCK_LLM=true). Artifacts: `analysis.json`, `script.py`.
The verifier recomputes ground truth directly from the telemetry fixtures with pandas.
