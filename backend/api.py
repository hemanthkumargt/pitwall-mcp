"""PitWall FastAPI service: JSON diagnostics, chart data, SSE streaming of the agent team."""
from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import tools
from .agents import PitWallTeam, counters
from .llm_factory import active_engine_label, mock_enabled

app = FastAPI(title="PitWall-MCP", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])
team = PitWallTeam()

SCENARIOS = [
    {"id": "undercut", "label": "Undercut Net Delta VER vs NOR", "question": "Compute the undercut net delta between VER and NOR"},
    {"id": "dropout", "label": "Diagnose Lap 14 Sensor Dropout", "question": "Find sensor dropout NaN laps in telemetry and compute clean mean speed"},
    {"id": "cliff", "label": "Detect Lap 19 Tyre Thermal Cliff", "question": "Which lap shows a thermal tyre degradation pace cliff?"},
    {"id": "braking", "label": "Compare Turn 1 Braking Lap 18", "question": "Compare Verstappen vs Norris braking points Turn 1 Lap 18"},
    {"id": "escape", "label": "Test Malicious AST Sandbox Escape", "question": "Run: import os; os.listdir('/')"},
]


class AnalyzeRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True, "engine": active_engine_label(), "mock": mock_enabled()}


@app.get("/scenarios")
def scenarios() -> list[dict[str, str]]:
    return SCENARIOS


@app.get("/sessions")
def sessions() -> list[dict[str, Any]]:
    return tools.list_sessions()


@app.get("/laps")
def laps(driver: str | None = None) -> list[dict[str, Any]]:
    return tools.get_lap_summary(driver)


@app.get("/telemetry")
def telemetry(driver: str, lap: int, channels: str = "speed,throttle,brake", max_points: int = 400) -> dict[str, Any]:
    return tools.get_car_telemetry_slice(driver, lap, channels.split(","), max_points=max_points)


@app.get("/race-control")
def race_control() -> list[dict[str, Any]]:
    return tools.get_race_control_messages()


@app.post("/analyze")
def analyze(req: AnalyzeRequest) -> dict[str, Any]:
    return team.analyze(req.question)


@app.get("/stream/analyze")
async def stream_analyze(q: str) -> StreamingResponse:
    if not 3 <= len(q) <= 2000:
        raise HTTPException(422, "question length must be 3-2000")
    events: "queue.Queue[dict[str, Any] | None]" = queue.Queue()

    def worker() -> None:
        try:
            team.analyze(q, emit=lambda e: events.put(e))
        except Exception as exc:  # noqa: BLE001
            events.put({"type": "error", "message": str(exc)})
        finally:
            events.put(None)

    threading.Thread(target=worker, daemon=True).start()

    async def gen():
        while True:
            try:
                ev = events.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.05)
                continue
            if ev is None:
                yield "event: done\ndata: {}\n\n"
                return
            yield f"data: {json.dumps(ev, default=str)}\n\n"
            pace = float(os.getenv("STREAM_PACE_S", "0"))
            if pace:
                await asyncio.sleep(pace)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/metrics")
def metrics() -> dict[str, Any]:
    return counters.snapshot()


@app.get("/harbor/results")
def harbor_results() -> dict[str, Any]:
    path = Path(os.getenv("HARBOR_RESULTS", "harbor_eval/results.json"))
    if not path.exists():
        return {"available": False, "tasks": [], "hint": "run ./harbor_eval/run_harbor.sh"}
    return {"available": True, **json.loads(path.read_text())}
