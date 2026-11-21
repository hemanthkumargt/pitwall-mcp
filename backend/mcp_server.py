"""PitWall MCP server (FastMCP). Run: `python -m backend.mcp_server` (stdio) or `--http` (streamable HTTP)."""
from __future__ import annotations

import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import tools

mcp = FastMCP("pitwall-telemetry")


@mcp.tool()
def list_sessions() -> list[dict[str, Any]]:
    """List available race sessions."""
    return tools.list_sessions()


@mcp.tool()
def get_lap_summary(driver: str | None = None, lap_from: int = 1, lap_to: int = 999) -> list[dict[str, Any]]:
    """Lap times, sector times, tyre compound/age and pit flags, optionally filtered by driver and lap range."""
    return tools.get_lap_summary(driver, lap_from, lap_to)


@mcp.tool()
def get_car_telemetry_slice(driver: str, lap: int, channels: list[str] | None = None, t_from: float = 0.0,
                            t_to: float = 1e9, max_points: int = 400) -> dict[str, Any]:
    """Car telemetry (speed, throttle, brake, rpm, drs, ers_pct) for one driver-lap; NaN dropouts are null."""
    return tools.get_car_telemetry_slice(driver, lap, channels, t_from, t_to, max_points)


@mcp.tool()
def get_race_control_messages(lap_from: int = 1, lap_to: int = 999) -> list[dict[str, Any]]:
    """Race-control flags and messages in a lap range."""
    return tools.get_race_control_messages(lap_from, lap_to)


@mcp.tool()
def run_sandboxed_analysis(code: str, timeout_s: float = 5.0) -> dict[str, Any]:
    """Execute pandas/numpy analysis code in the AST-guarded sandbox. Use DataFrames `laps` and `telemetry`;
    assign a dict to `result`. Imports limited to pandas/numpy/math/statistics/json/datetime/collections."""
    return tools.run_sandboxed_analysis(code, timeout_s)


if __name__ == "__main__":
    if "--http" in sys.argv:
        mcp.settings.host, mcp.settings.port = "0.0.0.0", 8001
        mcp.run(transport="streamable-http")
    else:
        mcp.run()
