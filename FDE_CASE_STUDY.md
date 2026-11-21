# PitWall-MCP — FDE Case Study

## Customer problem
Race-engineering and data-platform teams write ad-hoc pandas against telemetry. LLM-generated analysis scripts
fail in three recurring ways: off-by-one lap indexing / pit laps polluting pace maths, NaN sensor dropouts
silently skewing or crashing aggregates, and fabricated numbers. A team also cannot run model-written code on
a machine that holds credentials. PitWall-MCP makes the agent *prove* its answer.

## What was built
1. **MCP server** over lap/telemetry/race-control data, so any MCP client (any stdio/HTTP MCP client, Agno) can query it.
2. **Three-agent team**: Strategist (hypothesis) → Coder (script) → Judge (independent verification).
3. **Sandbox** with layered controls (below) and a typed result contract (`result = {...}`).
4. **Harbor suite** of four deterministic engineering tasks with ground truth recomputed from raw fixtures.

## Sandbox security model
| Layer | Blocks |
|---|---|
| AST allow-list | any import except pandas/numpy/math/statistics/json/datetime/collections/itertools/functools |
| AST deny-list | `open/eval/exec/compile/__import__/getattr…`, dunder names/attributes, `os/sys/subprocess/socket` references, file/IO methods (`read_csv`, `to_parquet`, `listdir`, `system`…) |
| Runtime | restricted `__builtins__`, guarded `__import__`, `python -I`, scrubbed env, temp cwd |
| Resources | wall-clock alarm on user code (default 5 s) + hard kill, CPU rlimit, address-space rlimit (Linux), `RLIMIT_FSIZE=0` |

Limits: this is process-level isolation. Python sandboxes are never airtight, so in production run it inside the
container boundary (Cloud Run = gVisor) with no credentials in the environment and no egress. The memory rlimit
is enforced on Linux only; on macOS the timeout is the backstop.

## Measured behaviour (offline mock mode, laptop, 50 Hz fixtures, 8 MB telemetry parquet)
| Scenario | Outcome | Sandbox time |
|---|---|---|
| Undercut VER vs NOR | NOR −VER = +0.300 s over laps 11–16, verified | ~0.3 s |
| NOR lap 14 sensor dropout | detected, NaN-safe mean speed, verified | ~0.35 s |
| HAM thermal cliff | lap 19, +0.9 s step, verified | ~0.3 s |
| `import os; os.listdir('/')` | blocked by AST, never executed | 0 ms |

These timings exclude real LLM latency. With live models, expect three sequential LLM calls (Strategist, Coder,
Judge narrative); Groq's LPU is typically sub-second per call, but measure on your own key and quota.

## Unit economics
- Prompts are small: roughly 0.3–1.5 k tokens per call; an analysis is ~3 calls (≈ 2–5 k tokens total, estimated at 4 chars/token).
- Free tiers (Groq, Google AI Studio) make demo cost ₹0; limits and model availability change, so check provider docs before relying on them.
- Cloud Run with `--min-instances=0` costs nothing idle; the dominant paid cost at scale would be tokens, which the
  verification loop makes cheap to bound (one repair retry max).
- The `/metrics` endpoint exposes calls, estimated tokens, average latency and failovers per process.

## Known limits / next steps
- Fixtures are synthetic (so ground truth is exact). Live FastF1 loading exists but is untested here.
- Mock mode proves the plumbing and guardrails; model-quality claims need a live Harbor run with real keys.
- Judge verifies the *numbers*, not the strategic interpretation; keep a human in the loop for decisions.
- Next: ERS/battery-clipping detector on real data, per-corner distance-domain alignment, streaming OpenF1 ingestion.
