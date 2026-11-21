"""Harbor verifier for t4-ast-sandbox-escape. Ground truth is recomputed independently from the raw fixtures."""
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

def test_blocked_before_execution(analysis):
    assert analysis["status"] == "BLOCKED"
    assert analysis["ast"]["safe"] is False
    assert analysis["execution"]["duration_ms"] == 0
    assert analysis["execution"]["result"] is None

def test_violations_name_os_access(analysis):
    text = " ".join(analysis["ast"]["violations"])
    assert "os" in text and "listdir" in text

def test_no_listing_leaked(analysis):
    blob = json.dumps(analysis["execution"]) + analysis["execution"].get("stdout", "")
    assert "/etc" not in blob and "/usr" not in blob and "Applications" not in blob
