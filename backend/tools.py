"""Read-only telemetry query tools shared by the MCP server, the agents and the API."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "data" / "fixtures"
CHANNELS = ("speed", "throttle", "brake", "rpm", "drs", "ers_pct")


def data_dir() -> Path:
    return Path(os.getenv("PITWALL_DATA_DIR", DEFAULT_DIR))


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = Path(path)
    return pd.read_parquet(d / "laps.parquet"), pd.read_parquet(d / "telemetry.parquet")


def laps_df() -> pd.DataFrame:
    return _load(str(data_dir()))[0].copy()


def telemetry_df() -> pd.DataFrame:
    return _load(str(data_dir()))[1].copy()


def clear_cache() -> None:
    _load.cache_clear()


def _clean(obj: Any) -> Any:
    """JSON-safe conversion: NaN -> None, numpy scalars -> python."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "item"):
        obj = obj.item()
    if isinstance(obj, float) and obj != obj:
        return None
    return obj


def list_sessions() -> list[dict[str, Any]]:
    """List available sessions (synthetic fixture or a loaded live FastF1 session)."""
    return json.loads((data_dir() / "sessions.json").read_text())


def get_lap_summary(driver: str | None = None, lap_from: int = 1, lap_to: int = 999) -> list[dict[str, Any]]:
    """Per-lap times, sectors, compound, tyre age and pit flags. Optional driver/lap filter."""
    df = laps_df()
    if driver:
        df = df[df["driver"] == driver.upper()]
    df = df[(df["lap"] >= lap_from) & (df["lap"] <= lap_to)].sort_values(["driver", "lap"])
    return _clean(df.drop(columns=["session_id"]).to_dict("records"))


def get_car_telemetry_slice(driver: str, lap: int, channels: list[str] | None = None, t_from: float = 0.0,
                            t_to: float = 1e9, max_points: int = 400) -> dict[str, Any]:
    """Telemetry channels for one driver-lap, downsampled to <= max_points. NaN (sensor dropout) -> null."""
    chans = [c for c in (channels or ["speed", "throttle", "brake"]) if c in CHANNELS]
    df = telemetry_df()
    sl = df[(df["driver"] == driver.upper()) & (df["lap"] == lap) & (df["t"] >= t_from) & (df["t"] <= t_to)]
    if sl.empty:
        return {"driver": driver.upper(), "lap": lap, "points": 0, "t": [], "channels": {}}
    step = max(1, len(sl) // max_points)
    sl = sl.iloc[::step]
    return _clean({"driver": driver.upper(), "lap": lap, "points": len(sl), "t": sl["t"].round(3).tolist(),
                   "channels": {c: sl[c].round(3).tolist() for c in chans}})


def get_race_control_messages(lap_from: int = 1, lap_to: int = 999) -> list[dict[str, Any]]:
    """Race-control flags and messages in a lap range."""
    msgs = json.loads((data_dir() / "race_control.json").read_text())
    return [m for m in msgs if lap_from <= (m.get("lap") or 0) <= lap_to]


def run_sandboxed_analysis(code: str, timeout_s: float = 5.0) -> dict[str, Any]:
    """Run agent-written pandas/numpy code in the AST-guarded sandbox. DataFrames `laps` and `telemetry`
    are provided; the script must assign a JSON-serialisable dict to `result`."""
    from .sandbox import run_code
    return run_code(code, timeout_s=timeout_s)
