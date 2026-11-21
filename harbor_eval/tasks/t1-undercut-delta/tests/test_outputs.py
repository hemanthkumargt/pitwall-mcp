"""Harbor verifier for t1-undercut-delta. Ground truth is recomputed independently from the raw fixtures."""
import json
import os
from pathlib import Path

import pandas as pd
import pytest

OUT = Path(os.getenv("PITWALL_OUTPUT_DIR", "/app/output"))
DATA = Path(os.getenv("PITWALL_DATA_DIR", "/app/data/fixtures"))


@pytest.fixture(scope="module")
def analysis():
    return json.loads((OUT / "analysis.json").read_text())


@pytest.fixture(scope="module")
def laps():
    return pd.read_parquet(DATA / "laps.parquet")


@pytest.fixture(scope="module")
def tele():
    return pd.read_parquet(DATA / "telemetry.parquet")

def test_executed_ok_and_verified(analysis):
    assert analysis["status"] == "OK"
    assert analysis["verdict"]["verified"] is True

def test_delta_within_tolerance(analysis, laps):
    w = laps[laps.lap.between(11, 16)]
    expected = w[w.driver == "NOR"].lap_time_s.sum() - w[w.driver == "VER"].lap_time_s.sum()
    got = analysis["execution"]["result"]["net_delta_s"]
    assert abs(got - expected) <= 0.05, (got, expected)

def test_identifies_undercutter(analysis):
    assert analysis["execution"]["result"]["earlier_stopper"] == "NOR"
