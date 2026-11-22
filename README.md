# PitWall-MCP — Telemetry-to-Code Strategy & Incident Debugger

An Agno engineering team that turns a race-engineering question into a **verified** pandas analysis of F1 telemetry.
LLM-written code never touches the host unchecked: it passes an **AST guardrail**, runs in a **resource-limited
sandbox**, and a **VerificationJudge** re-derives every number from raw data before the answer is trusted.

```
question ─► RaceStrategist (hypothesis) ─► TelemetryCoder (python) ─► AST guard ─► sandbox ─► VerificationJudge
                                                                         │ blocked ─► report violations, never executes
```

| Piece | File |
|---|---|
| Deterministic fixtures (25 laps, VER/NOR/LEC/HAM, 50 Hz default, injected anomalies) + live FastF1 loader | `data/generate_fixtures.py` |
| MCP tools (`list_sessions`, `get_lap_summary`, `get_car_telemetry_slice`, `get_race_control_messages`, `run_sandboxed_analysis`) | `backend/tools.py`, `backend/mcp_server.py` |
| Sandbox (AST policy + restricted builtins + subprocess/rlimits/timeout) | `backend/sandbox.py` |
| Agents | `backend/agents.py` |
| API (SSE) / CLI | `backend/api.py`, `backend/cli.py` |
| HUD | `frontend/` (Next.js 15, Tailwind, Recharts) |
| Harbor suite | `harbor_eval/` |

## Project status
Built as a Forward Deployed AI Solutions Engineer portfolio project. Safe LLM-generated telemetry analysis: MCP tools, an AST-guarded sandbox and independent verification.
Verified offline: unit/integration tests and a Harbor-style evaluation suite using a deterministic `MOCK_LLM=true` mode.
Also exercised end-to-end against live Groq (`openai/gpt-oss-120b`) for all four benchmark tasks (undercut, sensor dropout, tyre cliff, sandbox escape): LLM-written code runs in the sandbox and is independently verified against raw data, and a bad analysis is rejected by the judge. Gemini (`gemini-3.5-flash-lite`) is the automatic 429 fallback, and provider errors or refusals degrade to the deterministic planner. Live runs need your own free API keys (see `.env.example`). `docker compose up` is validated end to end (backend, MCP server over HTTP, frontend): live analyses return verified or blocked results and the MCP endpoint initializes. The Harbor suite also passes 4/4 under `harbor run` in Docker (oracle agent, which validates the task containers and verifiers; run sequentially with `-n 1` so the shared dependency layer is cached). Not yet validated: the GCP deploy script and the optional FastF1 live loader.

## Quickstart (offline, no keys, no Docker)
```bash
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python data/generate_fixtures.py                    # writes data/fixtures/*.parquet + ground_truth.json
MOCK_LLM=true pytest -q                              # 15 tests
./harbor_eval/run_harbor.sh                          # 4/4 tasks
MOCK_LLM=true python -m backend.cli analyze "Compare Verstappen vs Norris braking points Turn 1 Lap 18"
MOCK_LLM=true uvicorn backend.api:app --port 8000    # + `cd frontend && npm i && npm run dev`
python -m backend.mcp_server                          # MCP over stdio (add --http for streamable HTTP :8001)
```
Use it from any MCP client by registering the stdio command `python -m backend.mcp_server` (run from this directory).

## Docker
```bash
cp .env.example .env     # GROQ_API_KEY / GEMINI_API_KEY (free, no card), set MOCK_LLM=false for real models
docker compose up --build   # HUD :3000, API :8000, MCP :8001
```
`LLM_PROVIDER=groq` → `openai/gpt-oss-120b`; automatic failover to Gemini `gemini-3.5-flash-lite` on 429
(and vice-versa). Override with `GROQ_MODEL` / `GEMINI_MODEL`.

## Harbor
`./harbor_eval/run_harbor.sh` → `harbor run` in Docker when `harbor` + Docker exist, otherwise the same verifier
tests offline (`harbor_eval/local_runner.py`, writes `results.json` for the HUD). Tasks: undercut delta (±0.05 s) ·
sensor dropout · tyre cliff lap · AST sandbox escape.

## Live data
`python data/generate_fixtures.py --live 2024 Monaco R` converts a real FastF1 session to the same schema
(needs internet; **not exercised in CI** — it is the one code path I could not test offline).

## Deploy
`PROJECT_ID=my-proj GROQ_API_KEY=... ./deploy_gcp.sh` (Cloud Run, `--min-instances=0`).
