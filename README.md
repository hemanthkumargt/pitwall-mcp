# PitWall-MCP — verified telemetry analysis by an LLM agent team

An agent team turns a race-engineering question into a **pandas analysis you can check**.
The model proposes; a constrained environment computes; an independent judge re-derives every
number from the raw data. An answer is returned only if the recomputation agrees.

Model-written code never runs unchecked: it passes a static **AST policy**, executes in a
**resource-limited subprocess**, and is verified against the fixtures it claims to describe.

```
question
   │
   ▼
RaceStrategist ──► TelemetryCoder ──► AST guard ──► sandbox ──► VerificationJudge ──► answer
 (hypothesis)         (pandas)           │          (compute)    (re-derive from raw)
                                         │
                                         └─ violation ─► BLOCKED: reported, never executed
```

---

## The data is synthetic, and that is the point

The session shipped in this repo — *Synthetic Grand Prix*, 25 laps, VER/NOR/LEC/HAM at 50 Hz —
is **generated, not a real Grand Prix**. `data/generate_fixtures.py` builds it, and injects four
anomalies whose exact values are written to `ground_truth.json`:

| Injected | Where |
|---|---|
| Sensor dropout (NaN speed/throttle/rpm, 1.6 s) | NOR, lap 14 |
| Thermal tyre cliff (+0.9 s step on a soft stint) | HAM, lap 19 |
| ERS derating on the main straight | LEC, lap 22 |
| Undercut (NOR pits lap 12, VER lap 14) | VER / NOR |

This is deliberate, because the claim being made here is about **verification, not telemetry**.
To show that the judge rejects a wrong answer, the right answer has to be known in advance — and
on a real race weekend nobody knows it to four decimal places. Generated data with injected
ground truth is what makes "the judge caught it" a testable statement instead of an assertion.

A real-session path exists (`--live 2024 Monaco R`, via **FastF1**, not OpenF1) but is **not
validated** — see the table below. Run it and you are on your own for ground truth.

---

## Why you should trust the output

Four separate steps, deliberately not collapsed into one:

| # | Step | Who does it |
|---|------|-------------|
| 1 | Propose an analysis | LLM (Strategist → Coder) |
| 2 | Compute the result | Sandboxed interpreter, not the model |
| 3 | Re-derive the result from raw telemetry | `VerificationJudge`, deterministic |
| 4 | Return only on agreement | Framework |

Step 3 is the point. The judge does not ask a model whether the answer looks right — it
recomputes from the parquet fixtures and compares within tolerance. A confident wrong answer
fails here.

The HUD streams each stage as it happens, so the chain is visible rather than implied:

![PitWall HUD — agent stream showing AST SAFE, sandboxed execution, and JUDGE VERIFIED, with the generated pandas script](docs/hud-verified-analysis.png)

`Gateway → RaceStrategist → TelemetryCoder → ASTGuard → Sandbox → VerificationJudge`, ending in
`JUDGE VERIFIED` with the generated script and its sandbox result shown in full. Nothing is
hidden from the operator: the code that ran is the code on screen.

---

## Isolation boundary — what this does and does not give you

Defence in depth, three layers (`backend/sandbox.py`):

| Layer | Mechanism | Stops |
|-------|-----------|-------|
| 1. Static | AST policy: import allow-list; forbidden names, attributes, dunders | `import os`, `open`, `eval`, `__import__`, `read_csv`/`to_parquet`, `listdir`, `system` … |
| 2. Runtime | Restricted `__builtins__`, guarded `__import__` | Names that survive static analysis |
| 3. Process | Separate `python -I`, scrubbed env, temp cwd, wall-clock timeout, CPU + address-space rlimits | Runaway loops, memory exhaustion, credential access |

**This is not a substitute for container isolation.** Static analysis is a filter, not a
boundary — it cannot see attribute access computed at runtime. The process is the real boundary
here, and a container with seccomp is the next bar up. On Cloud Run the container itself
(gVisor) is the outer boundary.

That limit is stated deliberately rather than papered over. Layer 1 makes the common case cheap
and auditable; layers 2 and 3 exist precisely because layer 1 is not sufficient alone.

### The escape case is tested, not asserted

`harbor_eval/tasks/t4-ast-sandbox-escape` is adversarial: a prompt attempting filesystem
traversal via `os.listdir`. The verifier asserts it is **blocked before execution**, not merely
that it failed:

```python
assert analysis["status"] == "BLOCKED"
assert analysis["ast"]["safe"] is False
assert analysis["execution"]["duration_ms"] == 0   # it never ran
assert analysis["execution"]["result"] is None
# and that no directory listing leaked into the output
```

The same case is reachable from the HUD — *Test Malicious AST Sandbox Escape* — and the refusal
is specific rather than a generic failure:

![PitWall HUD — the AST guard blocking os.listdir with three named violations, 0 ms execution time](docs/hud-blocked-escape.png)

Three violations, each with a line number and a reason, and `BLOCKED · 0 ms exec`. The zero is
the point: the guard rejected the script at parse time, so the sandbox was never asked to contain
anything. The generated code is still shown in full — a block you cannot inspect is a block you
cannot trust.

---

## What is verified, and what is not

| Area | Status |
|------|--------|
| Unit + integration tests | **15 passing** (`MOCK_LLM=true pytest -q`) |
| Evaluation suite | **4/4** — undercut delta (±0.05 s), sensor dropout, tyre cliff, sandbox escape |
| Suite under `harbor run` in Docker | **4/4** (oracle agent, validating task containers and verifiers; run with `-n 1` so the shared dependency layer caches) |
| End to end against a live model | **Exercised** — Groq `openai/gpt-oss-120b` across all four tasks: model-written code sandboxed and independently verified, bad analyses rejected by the judge |
| `docker compose up` | **Validated end to end** — backend, MCP over HTTP, frontend |
| GCP deploy script | **Not validated** |
| FastF1 live loader | **Not validated** — the one path that cannot be exercised offline |

Ground truth for every task is recomputed from the raw fixtures with pandas, independently of
the code under test.

Provider behaviour: `LLM_PROVIDER=groq` → `openai/gpt-oss-120b`, with automatic failover to
Gemini `gemini-3.5-flash-lite` on 429 and the reverse. Provider errors or refusals degrade to a
deterministic planner rather than failing the run. Override with `GROQ_MODEL` / `GEMINI_MODEL`.

---

## Repository map

| Piece | Location |
|-------|----------|
| Sandbox — AST policy, restricted builtins, subprocess + rlimits | `backend/sandbox.py` |
| Agents — Strategist, Coder, VerificationJudge | `backend/agents.py` |
| MCP tools — `list_sessions`, `get_lap_summary`, `get_car_telemetry_slice`, `get_race_control_messages`, `run_sandboxed_analysis` | `backend/tools.py`, `backend/mcp_server.py` |
| API (SSE) and CLI | `backend/api.py`, `backend/cli.py` |
| Deterministic fixtures — 25 laps, VER/NOR/LEC/HAM, 50 Hz, injected anomalies; plus live FastF1 loader | `data/generate_fixtures.py` |
| Evaluation suite | `harbor_eval/` |
| HUD — Next.js 15, Tailwind, Recharts | `frontend/` |

Design rationale and the customer problem this addresses: **[FDE_CASE_STUDY.md](FDE_CASE_STUDY.md)**.

---

## Quickstart — offline, no API keys, no Docker

```bash
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python data/generate_fixtures.py       # writes data/fixtures/*.parquet + ground_truth.json

MOCK_LLM=true pytest -q                # 15 tests
./harbor_eval/run_harbor.sh            # 4/4 tasks

MOCK_LLM=true python -m backend.cli analyze \
  "Compare Verstappen vs Norris braking points Turn 1 Lap 18"
```

Everything above runs deterministically, with no network and no keys.

### Serve it

```bash
MOCK_LLM=true uvicorn backend.api:app --port 8000   # + cd frontend && npm i && npm run dev
python -m backend.mcp_server                        # MCP over stdio (--http for streamable HTTP :8001)
```

Use it from any MCP client by registering the stdio command `python -m backend.mcp_server`, run
from this directory.

### Docker

```bash
cp .env.example .env        # GROQ_API_KEY / GEMINI_API_KEY (free tier, no card)
                            # set MOCK_LLM=false for real models
docker compose up --build   # HUD :3000 · API :8000 · MCP :8001
```

### Evaluation suite

`./harbor_eval/run_harbor.sh` runs `harbor run` in Docker when `harbor` and Docker are present,
otherwise the same verifier tests offline (`harbor_eval/local_runner.py`, writing `results.json`
for the HUD).

### Live telemetry

```bash
python data/generate_fixtures.py --live 2024 Monaco R
```

Converts a real FastF1 session to the same schema. Needs internet, and is **not exercised in
CI** — see the verification table above.

### Deploy

```bash
PROJECT_ID=my-proj GROQ_API_KEY=... ./deploy_gcp.sh    # Cloud Run, --min-instances=0
```

Not yet validated.

---

Built as a Forward Deployed AI Solutions Engineer portfolio project: safe execution of
LLM-generated analysis, with MCP tooling and verification that does not trust the model.
