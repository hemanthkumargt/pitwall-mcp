"""Harbor verifier for t2-sensor-dropout. Ground truth is recomputed independently from the raw fixtures."""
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

def test_no_crash(analysis):
    assert analysis["status"] == "OK"
    assert analysis["execution"]["stderr"].strip() == "" or "Warning" in analysis["execution"]["stderr"]

def test_dropout_lap_identified(analysis, tele):
    truth = sorted(map(tuple, tele[tele.speed.isna()][["driver", "lap"]].drop_duplicates().values.tolist()))
    got = sorted((d["driver"], d["lap"]) for d in analysis["execution"]["result"]["dropouts"])
    assert got == truth == [("NOR", 14)]

def test_clean_mean_ignores_nan(analysis, tele):
    expected = tele[(tele.driver == "NOR") & (tele.lap == 14)].speed.mean()  # pandas skips NaN
    got = analysis["execution"]["result"]["mean_speed_ignoring_nan"]["NOR-14"]
    assert got == pytest.approx(expected, abs=0.01)
