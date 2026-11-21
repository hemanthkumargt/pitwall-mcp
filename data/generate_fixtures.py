"""Deterministic synthetic F1 race fixtures (25 laps, VER/NOR/LEC/HAM) + optional live FastF1 loader.

Usage:
  python data/generate_fixtures.py                 # default 50 Hz telemetry
  python data/generate_fixtures.py --hz 200        # full 200 Hz (about 1.8M rows)
  python data/generate_fixtures.py --live 2024 Monaco R   # needs internet + `pip install fastf1`

Injected, ground-truth-tracked anomalies:
  * NOR lap 14  : sensor dropout (NaN speed/throttle/rpm for 1.6 s)
  * HAM lap 19  : thermal tyre cliff (+0.9 s step on a soft stint)
  * LEC lap 22  : ERS derating on the main straight (ers_pct -> 0, speed plateau)
  * VER/NOR     : undercut (NOR pits lap 12, VER lap 14)
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
FIXTURE_DIR = Path(os.getenv("PITWALL_DATA_DIR", ROOT / "fixtures"))
N_LAPS = 25
SESSION_ID = "SIM-2025-R01"

DRIVERS: dict[str, dict] = {
    "VER": dict(base=90.00, brake_shift_s=-0.05, stints=[("MEDIUM", 1, 14), ("HARD", 15, 25)]),
    "NOR": dict(base=90.15, brake_shift_s=0.00, stints=[("MEDIUM", 1, 12), ("HARD", 13, 25)]),
    "LEC": dict(base=90.30, brake_shift_s=0.04, stints=[("SOFT", 1, 10), ("MEDIUM", 11, 25)]),
    "HAM": dict(base=90.45, brake_shift_s=0.08, stints=[("SOFT", 1, 20), ("HARD", 21, 25)]),
}
COMPOUND_OFFSET = {"SOFT": -0.5, "MEDIUM": 0.0, "HARD": 0.4}
DEGRADATION = {"SOFT": 0.10, "MEDIUM": 0.06, "HARD": 0.04}
FUEL_PER_LAP = 0.05
PIT_IN_PENALTY, PIT_OUT_PENALTY = 2.0, 19.0
CLIFF_DRIVER, CLIFF_LAP, CLIFF_STEP = "HAM", 19, 0.9
DROPOUT_DRIVER, DROPOUT_LAP, DROPOUT_WINDOW = "NOR", 14, (40.0, 41.6)
DERATE_DRIVER, DERATE_LAP = "LEC", 22
UNDERCUT_WINDOW = (11, 16)

RACE_CONTROL = [
    {"lap": 1, "category": "Flag", "flag": "GREEN", "message": "GREEN LIGHT - PIT EXIT OPEN"},
    {"lap": 7, "category": "Flag", "flag": "YELLOW", "message": "YELLOW IN TRACK SECTOR 2"},
    {"lap": 8, "category": "Flag", "flag": "CLEAR", "message": "CLEAR IN TRACK SECTOR 2"},
    {"lap": 12, "category": "Other", "flag": None, "message": "CAR 4 (NOR) TIME 1:30.2 DELETED - NONE"},
    {"lap": 14, "category": "Other", "flag": None, "message": "TELEMETRY LINK DEGRADED CAR 4 (NOR)"},
    {"lap": 19, "category": "Other", "flag": None, "message": "CAR 44 (HAM) TYRE TEMPERATURE WARNING"},
    {"lap": 22, "category": "Other", "flag": None, "message": "CAR 16 (LEC) POWER UNIT ENERGY RECOVERY ALERT"},
]


def build_laps() -> pd.DataFrame:
    rows = []
    for di, (drv, cfg) in enumerate(DRIVERS.items()):
        rng = np.random.default_rng(42 + di)
        pit_laps = {s[2] for s in cfg["stints"][:-1]}
        for stint_idx, (compound, first, last) in enumerate(cfg["stints"], start=1):
            for lap in range(first, last + 1):
                age = lap - first
                t = cfg["base"] + COMPOUND_OFFSET[compound] + DEGRADATION[compound] * age - FUEL_PER_LAP * (lap - 1)
                t += rng.normal(0, 0.03)
                is_in = lap in pit_laps
                is_out = (lap - 1) in pit_laps
                if is_in:
                    t += PIT_IN_PENALTY
                if is_out:
                    t += PIT_OUT_PENALTY
                if drv == CLIFF_DRIVER and stint_idx == 1 and lap >= CLIFF_LAP:
                    t += CLIFF_STEP
                t = round(float(t), 3)
                s1, s2 = round(t * 0.30, 3), round(t * 0.38, 3)
                rows.append(dict(session_id=SESSION_ID, driver=drv, lap=lap, lap_time_s=t, s1=s1, s2=s2,
                                 s3=round(t - s1 - s2, 3), compound=compound, tyre_age=age, stint=stint_idx,
                                 is_pit_in=is_in, is_pit_out=is_out,
                                 track_status="2" if lap == 7 else "1"))
    return pd.DataFrame(rows)


def _telemetry_lap(drv: str, lap: int, lap_time: float, hz: int, rng: np.random.Generator) -> pd.DataFrame:
    n = int(lap_time * hz)
    t = np.arange(n) / hz
    p = t / lap_time
    shift = DRIVERS[drv]["brake_shift_s"] / lap_time
    vmax = 330.0
    corners = [(0.08 + shift, 80, 0.018), (0.22, 125, 0.020), (0.42, 95, 0.022), (0.62, 150, 0.020), (0.82, 110, 0.020)]
    speed = np.full(n, vmax)
    for centre, vmin, width in corners:
        speed -= (vmax - vmin) * np.exp(-(((p - centre) / width) ** 2))
    slope = np.gradient(speed, t)
    brake = (slope < -40).astype(float)
    throttle = np.where(brake == 1, 0.0, np.clip(100 - (vmax - speed) * 0.25, 20, 100))
    ers = 50 + 50 * np.sin(2 * np.pi * p * 3)
    if drv == DERATE_DRIVER and lap == DERATE_LAP:
        window = (p > 0.88) & (p < 0.98)
        ers = np.where(window, 0.0, ers)
        speed = np.where(window, speed - 7.0 - 12.0 * (p - 0.88), speed)
    speed = speed + rng.normal(0, 0.3, n)
    rpm = 6000 + speed * 20 + 400 * np.sin(speed / 12)
    drs = ((speed > 315) & (p > 0.9)).astype(int)
    df = pd.DataFrame(dict(driver=drv, lap=lap, t=t.astype("float32"), speed=speed.astype("float32"),
                           throttle=throttle.astype("float32"), brake=brake.astype("float32"),
                           rpm=rpm.astype("float32"), drs=drs.astype("int8"), ers_pct=ers.astype("float32")))
    if drv == DROPOUT_DRIVER and lap == DROPOUT_LAP:
        mask = (df["t"] >= DROPOUT_WINDOW[0]) & (df["t"] <= DROPOUT_WINDOW[1])
        df.loc[mask, ["speed", "throttle", "rpm"]] = np.nan
    return df


def build_telemetry(laps: pd.DataFrame, hz: int) -> pd.DataFrame:
    frames = []
    for di, drv in enumerate(DRIVERS):
        rng = np.random.default_rng(1000 + di)
        for r in laps[laps["driver"] == drv].itertuples():
            frames.append(_telemetry_lap(drv, int(r.lap), float(r.lap_time_s), hz, rng))
    return pd.concat(frames, ignore_index=True)


def ground_truth(laps: pd.DataFrame, telemetry: pd.DataFrame) -> dict:
    lo, hi = UNDERCUT_WINDOW
    win = laps[(laps["lap"] >= lo) & (laps["lap"] <= hi)]
    nor = win[win["driver"] == "NOR"]["lap_time_s"].sum()
    ver = win[win["driver"] == "VER"]["lap_time_s"].sum()
    dropouts = sorted(telemetry[telemetry["speed"].isna()][["driver", "lap"]].drop_duplicates()
                      .itertuples(index=False, name=None))
    brake_onsets = {}
    for drv in DRIVERS:
        sl = telemetry[(telemetry["driver"] == drv) & (telemetry["lap"] == 18) & (telemetry["brake"] > 0)]
        brake_onsets[drv] = round(float(sl["t"].iloc[0]), 3)
    return {
        "undercut": {"window": list(UNDERCUT_WINDOW), "net_delta_s": round(float(nor - ver), 3),
                     "definition": "sum(NOR lap_time_s) - sum(VER lap_time_s) over the lap window; positive = NOR slower"},
        "dropouts": [{"driver": d, "lap": int(l)} for d, l in dropouts],
        "tyre_cliff": {"driver": CLIFF_DRIVER, "lap": CLIFF_LAP, "step_s": CLIFF_STEP},
        "ers_derate": {"driver": DERATE_DRIVER, "lap": DERATE_LAP},
        "turn1_brake_onset_lap18_s": brake_onsets,
    }


def generate(out_dir: Path = FIXTURE_DIR, hz: int = 50) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    laps = build_laps()
    tele = build_telemetry(laps, hz)
    laps.to_parquet(out_dir / "laps.parquet", index=False)
    tele.to_parquet(out_dir / "telemetry.parquet", index=False)
    (out_dir / "race_control.json").write_text(json.dumps(RACE_CONTROL, indent=2))
    (out_dir / "sessions.json").write_text(json.dumps([{
        "session_id": SESSION_ID, "name": "Synthetic Grand Prix - Race", "source": "synthetic", "laps": N_LAPS,
        "drivers": list(DRIVERS), "telemetry_hz": hz}], indent=2))
    truth = ground_truth(laps, tele)
    (out_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2))
    return truth


def load_live(year: int, gp: str, session: str, out_dir: Path = FIXTURE_DIR, drivers: int = 4, max_laps: int = 25) -> None:
    """Convert a live FastF1 session into the same fixture schema (requires internet; untested in CI)."""
    import fastf1

    out_dir.mkdir(parents=True, exist_ok=True)
    ses = fastf1.get_session(year, gp, session)
    ses.load(telemetry=True, weather=False, messages=True)
    top = list(ses.results["Abbreviation"].head(drivers))
    lap_rows, tele_frames = [], []
    for drv in top:
        for lp in ses.laps.pick_drivers(drv).itertuples():
            if int(lp.LapNumber) > max_laps or pd.isna(lp.LapTime):
                continue
            t = lp.LapTime.total_seconds()
            lap_rows.append(dict(session_id=f"{year}-{gp}-{session}", driver=drv, lap=int(lp.LapNumber), lap_time_s=t,
                                 s1=lp.Sector1Time.total_seconds() if pd.notna(lp.Sector1Time) else np.nan,
                                 s2=lp.Sector2Time.total_seconds() if pd.notna(lp.Sector2Time) else np.nan,
                                 s3=lp.Sector3Time.total_seconds() if pd.notna(lp.Sector3Time) else np.nan,
                                 compound=str(lp.Compound), tyre_age=int(lp.TyreLife) if pd.notna(lp.TyreLife) else 0,
                                 stint=int(lp.Stint) if pd.notna(lp.Stint) else 1,
                                 is_pit_in=bool(pd.notna(lp.PitInTime)), is_pit_out=bool(pd.notna(lp.PitOutTime)),
                                 track_status=str(lp.TrackStatus)))
        for _, lp in ses.laps.pick_drivers(drv).iterlaps():
            if int(lp["LapNumber"]) > max_laps:
                continue
            car = lp.get_car_data()
            if car.empty:
                continue
            tele_frames.append(pd.DataFrame(dict(
                driver=drv, lap=int(lp["LapNumber"]), t=(car["Time"].dt.total_seconds()).astype("float32"),
                speed=car["Speed"].astype("float32"), throttle=car["Throttle"].astype("float32"),
                brake=car["Brake"].astype("float32"), rpm=car["RPM"].astype("float32"), drs=car["DRS"].astype("int8"),
                ers_pct=np.float32(np.nan))))
    pd.DataFrame(lap_rows).to_parquet(out_dir / "laps.parquet", index=False)
    pd.concat(tele_frames, ignore_index=True).to_parquet(out_dir / "telemetry.parquet", index=False)
    rc = [{"lap": int(m["Lap"]) if pd.notna(m.get("Lap")) else 0, "category": m.get("Category"), "flag": m.get("Flag"),
           "message": m.get("Message")} for _, m in ses.race_control_messages.iterrows()]
    (out_dir / "race_control.json").write_text(json.dumps(rc, indent=2, default=str))
    (out_dir / "sessions.json").write_text(json.dumps([{
        "session_id": f"{year}-{gp}-{session}", "name": f"{year} {gp} {session}", "source": "fastf1", "laps": max_laps,
        "drivers": top, "telemetry_hz": None}], indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=int, default=50)
    ap.add_argument("--out", default=str(FIXTURE_DIR))
    ap.add_argument("--live", nargs=3, metavar=("YEAR", "GP", "SESSION"))
    a = ap.parse_args()
    if a.live:
        load_live(int(a.live[0]), a.live[1], a.live[2], Path(a.out))
        print("live session written to", a.out)
    else:
        print(json.dumps(generate(Path(a.out), a.hz), indent=2))
