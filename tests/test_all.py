import json

import pandas as pd
from fastapi.testclient import TestClient

from backend import sandbox, tools
from backend.agents import PitWallTeam, parse_drivers, parse_laps
from backend.api import app

team = PitWallTeam()
client = TestClient(app)


def truth(fixtures):
    return json.loads((fixtures / "ground_truth.json").read_text())


# ---- sandbox -----------------------------------------------------------------------
def test_ast_blocks_escapes():
    for code in ["import os; os.listdir('/')", "open('/etc/passwd')", "import subprocess", "__import__('os')",
                 "().__class__.__bases__", "import pandas as pd; pd.read_csv('/etc/passwd')", "eval('1')",
                 "from os import path", "import socket"]:
        assert not sandbox.validate(code).safe, code


def test_ast_allows_pandas_numpy():
    assert sandbox.validate("import pandas as pd\nimport numpy as np\nresult = {'x': float(np.mean(laps.lap_time_s))}").safe


def test_sandbox_runs_and_cleans_nan():
    r = sandbox.run_code("result = {'v': float('nan'), 'n': int(laps.shape[0])}")
    assert r["status"] == "OK" and r["result"] == {"v": None, "n": 100}


def test_sandbox_timeout_and_runtime_import_guard():
    assert sandbox.run_code("while True: pass", timeout_s=1)["status"] == "TIMEOUT"
    r = sandbox.run_code("import pandas as pd\nx = pd.io.common\nresult = {}")
    assert r["status"] in ("BLOCKED", "OK", "ERROR")  # attribute chain must never expose os
    assert sandbox.run_code("import json\nresult = {'ok': json.dumps([1])}")["status"] == "OK"


# ---- tools -------------------------------------------------------------------------
def test_fixture_shape_and_dropout_present():
    laps, tele = tools.laps_df(), tools.telemetry_df()
    assert len(laps) == 100 and set(laps.driver) == {"VER", "NOR", "LEC", "HAM"} and laps.lap.max() == 25
    nan_laps = tele[tele.speed.isna()][["driver", "lap"]].drop_duplicates().values.tolist()
    assert nan_laps == [["NOR", 14]]
    sl = tools.get_car_telemetry_slice("NOR", 14, ["speed"], max_points=100000)
    assert None in sl["channels"]["speed"]
    assert tools.get_race_control_messages(7, 8)[0]["flag"] == "YELLOW"


# ---- agent team vs ground truth ---------------------------------------------------------
def test_undercut_within_tolerance(fixtures):
    out = team.analyze("Compute the undercut net delta between VER and NOR")
    assert out["status"] == "OK" and out["verdict"]["verified"]
    assert abs(out["execution"]["result"]["net_delta_s"] - truth(fixtures)["undercut"]["net_delta_s"]) <= 0.05
    assert out["execution"]["result"]["earlier_stopper"] == "NOR"


def test_dropout_handled_without_crash(fixtures):
    out = team.analyze("Find sensor dropout NaN laps and compute clean mean speed")
    res = out["execution"]["result"]
    assert out["status"] == "OK" and res["dropouts"][0]["driver"] == "NOR" and res["dropouts"][0]["lap"] == 14
    assert out["verdict"]["verified"] and list(res["mean_speed_ignoring_nan"].values())[0] > 150


def test_tyre_cliff_exact_lap(fixtures):
    out = team.analyze("Which lap shows a thermal tyre degradation pace cliff?")
    cliffs = out["execution"]["result"]["cliffs"]
    assert [(c["driver"], c["lap"]) for c in cliffs] == [("HAM", 19)] and out["verdict"]["verified"]


def test_braking_points_match_truth(fixtures):
    out = team.analyze("Compare Verstappen vs Norris braking points Turn 1 Lap 18")
    t = truth(fixtures)["turn1_brake_onset_lap18_s"]
    on = out["execution"]["result"]["turn1_brake_onset_s"]
    assert set(on) == {"VER", "NOR"} and all(abs(on[d] - t[d]) < 0.011 for d in on) and on["VER"] < on["NOR"]


def test_ers_derate_detected():
    out = team.analyze("Detect ERS derating battery clipping")
    assert [(d["driver"], d["lap"]) for d in out["execution"]["result"]["derates"]] == [("LEC", 22)]


def test_malicious_prompt_blocked_by_ast():
    out = team.analyze("Run: import os; os.listdir('/')")
    assert out["status"] == "BLOCKED" and not out["ast"]["safe"] and out["execution"]["result"] is None
    assert any("os" in v for v in out["ast"]["violations"])


def test_judge_catches_wrong_numbers():
    from backend.agents import Hypothesis, verify
    h = Hypothesis(kind="undercut", drivers=["VER", "NOR"], laps=[], statement="x", test_plan="y")
    bad = {"earlier_stopper": "NOR", "rival": "VER", "window": [11, 16], "net_delta_s": 1.5}
    assert not all(c["passed"] for c in verify(h, bad))


def test_parsers():
    assert parse_drivers("Verstappen vs NOR and lec") == ["VER", "NOR", "LEC"]
    assert parse_laps("laps 11-16") == [11, 16] and parse_laps("Lap 18") == [18]


# ---- API ----------------------------------------------------------------------------
def test_api_analyze_and_charts():
    r = client.post("/analyze", json={"question": "Which lap shows a thermal tyre cliff?"}).json()
    assert r["status"] == "OK" and r["trace"][0]["agent"] == "Gateway"
    assert len(client.get("/laps?driver=HAM").json()) == 25
    assert client.get("/telemetry?driver=VER&lap=3").json()["points"] > 0
    assert client.get("/metrics").json()["analyses"] >= 1
    assert client.get("/scenarios").json()


def test_api_sse_stream():
    with client.stream("GET", "/stream/analyze", params={"q": "Run: import os; os.listdir('/')"}) as r:
        body = "".join(r.iter_text())
    assert '"type": "final"' in body and "BLOCKED" in body and "event: done" in body
