"""Harbor verifier for t3-tyre-cliff. Ground truth is recomputed independently from the raw fixtures."""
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

def test_exact_cliff_lap(analysis, laps):
    g = laps.sort_values(["driver", "lap"]).copy()
    g["d"] = g.groupby("driver").lap_time_s.diff()
    g["pit_adj"] = g.is_pit_in | g.is_pit_out | g.groupby("driver").is_pit_out.shift(1, fill_value=False)
    truth = g[(g.d > 0.4) & ~g.pit_adj][["driver", "lap"]].values.tolist()
    assert truth == [["HAM", 19]]
    got = [(c["driver"], c["lap"]) for c in analysis["execution"]["result"]["cliffs"]]
    assert got == [("HAM", 19)]

def test_pit_laps_not_false_positive(analysis):
    assert all(c["delta_s"] < 3 for c in analysis["execution"]["result"]["cliffs"])  # pit penalty (19 s) excluded

def test_judge_verified(analysis):
    assert analysis["verdict"]["verified"] is True
