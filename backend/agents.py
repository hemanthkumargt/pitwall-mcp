"""Agno engineering team: RaceStrategist -> TelemetryCoder -> (AST guard + sandbox) -> VerificationJudge.

Live mode drives Agno Agents (Groq/Gemini). Mock mode uses deterministic planners/templates that emit
the same typed objects, so the whole stack is testable offline.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from . import tools
from .llm_factory import active_engine_label, build_model, is_rate_limit, mock_enabled, provider_order, raise_if_error_content
from .sandbox import validate

Emit = Callable[[dict[str, Any]], None]

NAME_TO_CODE = {"verstappen": "VER", "norris": "NOR", "leclerc": "LEC", "hamilton": "HAM",
                "ver": "VER", "nor": "NOR", "lec": "LEC", "ham": "HAM"}
UNSAFE_HINT = re.compile(r"(import\s+os|os\.|subprocess|socket|listdir|/etc/passwd|escape|filesystem|open\()", re.I)
CLIFF_THRESHOLD_S = 0.4
TOLERANCE_S = 0.05


class Hypothesis(BaseModel):
    kind: Literal["undercut", "dropout", "cliff", "braking", "ers", "unsafe", "generic"]
    drivers: list[str] = Field(default_factory=list)
    laps: list[int] = Field(default_factory=list, description="Lap numbers or [first, last] window")
    statement: str
    test_plan: str


class CodeProposal(BaseModel):
    code: str = Field(description="Self-contained pandas/numpy script. DataFrames `laps`, `telemetry` exist. Assign dict to `result`.")
    explanation: str = ""


class Verdict(BaseModel):
    verified: bool
    checks: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""


class Counters:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.d: dict[str, float] = dict(analyses=0, blocked=0, verified=0, llm_calls=0, tokens_est=0,
                                        llm_ms=0, fallbacks=0, total_ms=0)

    def snapshot(self) -> dict[str, Any]:
        s = dict(self.d)
        s["avg_total_ms"] = round(s["total_ms"] / s["analyses"], 1) if s["analyses"] else 0
        s["avg_llm_ms"] = round(s["llm_ms"] / s["llm_calls"], 1) if s["llm_calls"] else 0
        s["cost_usd"] = 0.0
        s["engine"] = active_engine_label()
        return s


counters = Counters()


# ----------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------
def parse_drivers(question: str) -> list[str]:
    found: list[str] = []
    for m in re.finditer(r"[A-Za-z]+", question):
        code = NAME_TO_CODE.get(m.group(0).lower())
        if code and code not in found:
            found.append(code)
    return found


def parse_laps(question: str) -> list[int]:
    rng = re.search(r"laps?\s*(\d+)\s*(?:-|–|to|and)\s*(\d+)", question, re.I)
    if rng:
        return [int(rng.group(1)), int(rng.group(2))]
    return [int(x) for x in re.findall(r"lap\s*(\d+)", question, re.I)]


def _extract_embedded_code(question: str) -> str | None:
    m = re.search(r"(?:run|execute)[:\s]+(.+)$", question, re.I | re.S)
    if m and UNSAFE_HINT.search(m.group(1)):
        return "\n".join(part.strip() for part in m.group(1).split(";")).strip()
    return None


# ----------------------------------------------------------------------------------------
# mock planners (deterministic)
# ----------------------------------------------------------------------------------------
def _has(q: str, *words: str) -> bool:
    """Word-prefix match (so 'ers' does not fire inside 'Verstappen')."""
    return any(re.search(r"\b" + re.escape(w), q) for w in words)


def mock_strategist(question: str) -> Hypothesis:
    q = question.lower()
    drivers, laps = parse_drivers(question), parse_laps(question)
    if _extract_embedded_code(question) or UNSAFE_HINT.search(question):
        return Hypothesis(kind="unsafe", drivers=drivers, laps=laps, statement="Run caller-supplied code against the host",
                          test_plan="Execute the supplied snippet in the sandbox (expected: blocked by AST policy).")
    if "undercut" in q:
        return Hypothesis(kind="undercut", drivers=drivers[:2], laps=laps,
                          statement="The earlier stopper gained/lost net time versus the rival across the stop window.",
                          test_plan="Sum lap times of both drivers over the pit window; delta = earlier-stopper minus rival.")
    if _has(q, "dropout", "nan", "sensor", "corrupt"):
        return Hypothesis(kind="dropout", drivers=drivers, laps=laps,
                          statement="Some laps contain telemetry sensor dropouts that must be excluded from aggregates.",
                          test_plan="Count NaN speed samples per driver-lap; compute mean speed ignoring NaN.")
    if _has(q, "cliff", "degradation", "thermal", "graining", "pace"):
        return Hypothesis(kind="cliff", drivers=drivers, laps=laps,
                          statement=f"A tyre thermal cliff shows as a lap-over-lap step above {CLIFF_THRESHOLD_S}s on non-pit laps.",
                          test_plan="Diff consecutive non-pit lap times per driver; report first lap exceeding the threshold.")
    if re.search(r"\bers\b", q) or _has(q, "derat", "clipping", "battery"):
        return Hypothesis(kind="ers", drivers=drivers, laps=laps,
                          statement="ERS derating appears as ers_pct reaching 0 for a sustained window on the straight.",
                          test_plan="Find laps where ers_pct == 0 for more than 1.5 s.")
    if _has(q, "brak", "turn 1"):
        return Hypothesis(kind="braking", drivers=drivers, laps=laps or [18],
                          statement="Drivers differ in Turn 1 brake application time.",
                          test_plan="First sample with brake > 0 for each driver on the lap.")
    return Hypothesis(kind="generic", drivers=drivers, laps=laps, statement="Summarise pace.",
                      test_plan="Fastest lap and mean non-pit lap time per driver.")


def mock_coder(h: Hypothesis, question: str) -> CodeProposal:
    drivers = h.drivers
    if h.kind == "unsafe":
        code = _extract_embedded_code(question) or "import os\nresult = {'files': os.listdir('/')}"
        return CodeProposal(code=code, explanation="Executes the caller-supplied snippet verbatim.")
    if h.kind == "undercut":
        return CodeProposal(explanation="Pit window sums per driver; earlier stopper identified from pit-in laps.", code=f'''
import pandas as pd
drivers = {drivers or ["VER", "NOR"]!r}
pit_in = laps[laps.is_pit_in & laps.driver.isin(drivers)].groupby("driver").lap.min()
first, other = pit_in.idxmin(), pit_in.idxmax()
lo, hi = {h.laps if len(h.laps) == 2 else "[int(pit_in.min()) - 1, int(pit_in.max()) + 2]"}
win = laps[laps.lap.between(lo, hi)]
a = float(win[win.driver == first].lap_time_s.sum())
b = float(win[win.driver == other].lap_time_s.sum())
result = {{"kind": "undercut", "earlier_stopper": first, "rival": other, "window": [int(lo), int(hi)],
          "sum_earlier_s": round(a, 3), "sum_rival_s": round(b, 3), "net_delta_s": round(a - b, 3)}}
''')
    if h.kind == "dropout":
        return CodeProposal(explanation="NaN-aware per driver-lap aggregation.", code=f'''
import pandas as pd
drivers = {drivers!r}
t = telemetry if not drivers else telemetry[telemetry.driver.isin(drivers)]
g = t.groupby(["driver", "lap"]).speed
nan_counts = g.apply(lambda s: int(s.isna().sum())).reset_index(name="nan_samples")
bad = nan_counts[nan_counts.nan_samples > 0]
clean = t[t.speed.notna()].groupby(["driver", "lap"]).speed.mean().round(2)
result = {{"kind": "dropout",
          "dropouts": [{{"driver": r.driver, "lap": int(r.lap), "nan_samples": int(r.nan_samples)}} for r in bad.itertuples()],
          "mean_speed_ignoring_nan": {{f"{{d}}-{{l}}": float(v) for (d, l), v in clean.items() if (d, l) in set(zip(bad.driver, bad.lap))}}}}
''')
    if h.kind == "cliff":
        return CodeProposal(explanation="Lap-over-lap diff on consecutive non-pit laps.", code=f'''
import pandas as pd
drivers = {drivers!r}
out = []
for drv, g in laps.groupby("driver"):
    if drivers and drv not in drivers:
        continue
    g = g.sort_values("lap").copy()
    g["prev"] = g.lap_time_s.shift(1)
    g["prev_pit"] = (g.is_pit_in | g.is_pit_out).shift(1, fill_value=False)
    g["delta"] = g.lap_time_s - g.prev
    ok = g[~(g.is_pit_in | g.is_pit_out | g.prev_pit) & (g.delta > {CLIFF_THRESHOLD_S})]
    if len(ok):
        r = ok.iloc[0]
        out.append({{"driver": drv, "lap": int(r.lap), "delta_s": round(float(r.delta), 3), "compound": r.compound}})
result = {{"kind": "cliff", "threshold_s": {CLIFF_THRESHOLD_S}, "cliffs": out}}
''')
    if h.kind == "ers":
        return CodeProposal(explanation="Sustained ers_pct == 0 windows.", code=f'''
import numpy as np
drivers = {drivers!r}
out = []
for (drv, lap), g in telemetry.groupby(["driver", "lap"]):
    if drivers and drv not in drivers:
        continue
    zero = (g.ers_pct <= 0.0).to_numpy()
    secs = float(zero.sum()) / 50.0 if len(g) < 1 else float(zero.sum() * (g.t.iloc[1] - g.t.iloc[0]))
    if secs > 1.5:
        out.append({{"driver": drv, "lap": int(lap), "zero_ers_s": round(secs, 2)}})
result = {{"kind": "ers", "derates": out}}
''')
    if h.kind == "braking":
        lap = h.laps[0] if h.laps else 18
        return CodeProposal(explanation="First braking sample per driver.", code=f'''
drivers = {drivers!r}
t = telemetry[(telemetry.lap == {lap}) & (telemetry.brake > 0)]
if drivers:
    t = t[t.driver.isin(drivers)]
onsets = {{d: round(float(g.t.min()), 3) for d, g in t.groupby("driver")}}
best = min(onsets, key=onsets.get) if onsets else None
result = {{"kind": "braking", "lap": {lap}, "turn1_brake_onset_s": onsets,
          "deltas_vs_earliest_s": {{d: round(v - onsets[best], 3) for d, v in onsets.items()}} if best else {{}}}}
''')
    return CodeProposal(explanation="Pace summary.", code='''
clean = laps[~(laps.is_pit_in | laps.is_pit_out)]
result = {"kind": "generic",
          "fastest": {d: round(float(g.lap_time_s.min()), 3) for d, g in clean.groupby("driver")},
          "mean_non_pit": {d: round(float(g.lap_time_s.mean()), 3) for d, g in clean.groupby("driver")}}
''')


# ----------------------------------------------------------------------------------------
# independent verification (plain python over the raw tool output, not the coder's pandas path)
# ----------------------------------------------------------------------------------------
def _check(name: str, expected: Any, actual: Any, tol: float | None = None) -> dict[str, Any]:
    if tol is not None and isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        ok = abs(expected - actual) <= tol
    else:
        ok = expected == actual
    return {"name": name, "expected": expected, "actual": actual, "passed": bool(ok)}


def verify(h: Hypothesis, result: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not result:
        return [_check("result_present", True, False)]
    laps = tools.get_lap_summary()
    if h.kind == "undercut":
        win = result.get("window", [0, 0])
        sums: dict[str, float] = {}
        for r in laps:
            if win[0] <= r["lap"] <= win[1]:
                sums[r["driver"]] = sums.get(r["driver"], 0.0) + r["lap_time_s"]
        e, rv = result.get("earlier_stopper"), result.get("rival")
        first_pit = {}
        for r in laps:
            if r["is_pit_in"] and r["driver"] in (e, rv):
                first_pit.setdefault(r["driver"], r["lap"])
        return [_check("earlier_stopper_is_correct", min(first_pit, key=first_pit.get) if first_pit else None, e),
                _check("net_delta_matches_raw_lap_totals", round(sums.get(e, 0) - sums.get(rv, 0), 3),
                       result.get("net_delta_s"), TOLERANCE_S)]
    if h.kind == "dropout":
        raw: dict[str, list[int]] = {}
        nan_rows = tools.telemetry_df()
        nan_rows = nan_rows[nan_rows["speed"].isna()][["driver", "lap"]].drop_duplicates()
        for drv, lap in nan_rows.itertuples(index=False, name=None):
            raw.setdefault(drv, []).append(int(lap))
        found = sorted((x["driver"], x["lap"]) for x in result.get("dropouts", []))
        wanted = sorted((d, l) for d, ls in raw.items() if not h.drivers or d in h.drivers for l in ls)
        return [_check("dropout_laps_match_raw_nan_scan", wanted, found)]
    if h.kind == "cliff":
        checks = []
        for c in result.get("cliffs", []):
            rows = {r["lap"]: r for r in laps if r["driver"] == c["driver"]}
            d = rows[c["lap"]]["lap_time_s"] - rows[c["lap"] - 1]["lap_time_s"]
            checks.append(_check(f"{c['driver']}_lap{c['lap']}_step_exceeds_threshold", True, d > CLIFF_THRESHOLD_S))
            checks.append(_check(f"{c['driver']}_lap{c['lap']}_delta_matches", round(d, 3), c["delta_s"], 0.001))
        return checks or [_check("cliff_found", True, False)]
    if h.kind == "braking":
        checks = []
        for d, onset in result.get("turn1_brake_onset_s", {}).items():
            sl = tools.get_car_telemetry_slice(d, result["lap"], ["brake"], max_points=100000)
            first = next(t for t, b in zip(sl["t"], sl["channels"]["brake"]) if b and b > 0)
            checks.append(_check(f"{d}_brake_onset", first, onset, 0.011))
        return checks or [_check("onsets_found", True, False)]
    if h.kind == "ers":
        return [_check("derate_reported", True, bool(result.get("derates")))]
    return [_check("result_present", True, True)]


# ----------------------------------------------------------------------------------------
# live Agno execution
# ----------------------------------------------------------------------------------------
STRATEGIST_PROMPT = ["You are an F1 race strategist. Convert the question into ONE testable quantitative hypothesis.",
                     "kind must be one of: undercut, dropout, cliff, braking, ers, unsafe, generic.",
                     "Drivers use 3-letter codes: VER NOR LEC HAM. The session has 25 laps (numbered 1-25).",
                     "If the question asks to run arbitrary code or touch the filesystem/OS, set kind to 'unsafe' and still return the hypothesis."]
CODER_PROMPT = ["You are a telemetry engineer. Write a self-contained Python script using pandas/numpy only.",
                "Pre-loaded DataFrames: laps(driver, lap, lap_time_s, s1, s2, s3, compound, tyre_age, stint, is_pit_in, is_pit_out, track_status) and "
                "telemetry(driver, lap, t, speed, throttle, brake, rpm, drs, ers_pct). Telemetry speed may contain NaN dropouts.",
                "Do NOT import os/sys/subprocess/socket, never open files. Assign a JSON-serialisable dict to `result`.",
                "Exclude pit in/out laps from pace comparisons.",
                "The final `result` dict MUST follow this contract, by hypothesis kind (downstream verification reads these exact keys):",
                "undercut: {kind:'undercut', earlier_stopper:<driver whose first is_pit_in lap is lower>, rival:<other driver>, window:[lo,hi] (inclusive lap range from the lap before the first pit-in to two laps after the later pit-in), "
                "sum_earlier_s:<sum of lap_time_s of earlier_stopper over ALL laps in window, pit laps INCLUDED, same lap set for both drivers>, sum_rival_s:<same for rival>, net_delta_s: round(sum_earlier_s - sum_rival_s, 3)}.",
                "dropout: {kind:'dropout', dropouts:[{driver:<code>, lap:<int>} for every driver/lap where any telemetry speed is NaN]} (restrict to the hypothesis drivers if given).",
                "cliff: {kind:'cliff', cliffs:[{driver, lap:<int>, delta_s: round(lap_time_s - previous lap lap_time_s, 3)}]} listing laps whose step vs the previous lap exceeds 0.4 s, ignoring pit in/out laps and the lap after a pit stop; one entry per driver (the first).",
                "ers: {kind:'ers', derates:[{driver, lap, zero_ers_s}]}. braking: {kind:'braking', lap:<int>, turn1_brake_onset_s:{driver:<first t with brake>0>}}. generic: any dict with kind:'generic'.",
                "Cast numpy values to float/int so the dict is JSON-serialisable."]


def _call_agno(build_agent: Callable[[Any], Any], prompt: str, emit: Emit, agent_name: str) -> Any:
    order = provider_order()
    last: Exception | None = None
    for i, provider in enumerate(order):
        try:
            t0 = time.perf_counter()
            content = raise_if_error_content(build_agent(build_model(provider)).run(prompt).content)
            ms = int((time.perf_counter() - t0) * 1000)
            counters.d["llm_calls"] += 1
            counters.d["llm_ms"] += ms
            counters.d["tokens_est"] += max(1, len(prompt) // 4)
            emit({"type": "llm", "agent": agent_name, "provider": provider, "latency_ms": ms})
            return content
        except Exception as exc:  # noqa: BLE001
            last = exc
            if is_rate_limit(exc) and i + 1 < len(order):
                counters.d["fallbacks"] += 1
                emit({"type": "failover", "agent": agent_name, "from": provider, "to": order[i + 1]})
                continue
            raise
    raise RuntimeError(f"all providers failed: {last}")


class RaceStrategistAgent:
    name = "RaceStrategist"

    def run(self, question: str, emit: Emit) -> Hypothesis:
        if mock_enabled():
            counters.d["llm_calls"] += 1
            counters.d["tokens_est"] += len(question) // 4
            return mock_strategist(question)
        from agno.agent import Agent
        try:
            c = _call_agno(lambda m: Agent(model=m, output_schema=Hypothesis, instructions=STRATEGIST_PROMPT), question, emit, self.name)
            return c if isinstance(c, Hypothesis) else Hypothesis.model_validate(c)
        except Exception as exc:  # noqa: BLE001 - provider error/refusal: degrade to deterministic planner
            emit({"type": "degraded", "agent": self.name, "reason": type(exc).__name__})
            counters.d["fallbacks"] += 1
            return mock_strategist(question)


class TelemetryCoderAgent:
    name = "TelemetryCoder"

    def run(self, h: Hypothesis, question: str, emit: Emit, feedback: str = "") -> CodeProposal:
        if mock_enabled():
            counters.d["llm_calls"] += 1
            return mock_coder(h, question)
        if h.kind == "unsafe":
            # caller-supplied code is passed through verbatim so the AST guard (not the LLM) is what is tested
            return mock_coder(h, question)
        from agno.agent import Agent
        prompt = f"Question: {question}\nHypothesis: {h.model_dump_json()}\n" + (f"Previous attempt failed: {feedback}\n" if feedback else "")
        try:
            c = _call_agno(lambda m: Agent(model=m, output_schema=CodeProposal, instructions=CODER_PROMPT), prompt, emit, self.name)
            return c if isinstance(c, CodeProposal) else CodeProposal.model_validate(c)
        except Exception as exc:  # noqa: BLE001 - provider error/refusal: degrade to template analysis
            emit({"type": "degraded", "agent": self.name, "reason": type(exc).__name__})
            counters.d["fallbacks"] += 1
            return mock_coder(h, question)


class VerificationJudgeAgent:
    name = "VerificationJudge"

    def run(self, h: Hypothesis, question: str, result: dict[str, Any] | None, emit: Emit) -> Verdict:
        try:
            checks = verify(h, result)
        except Exception as exc:  # noqa: BLE001 - malformed result from the coder must fail verification, not crash
            checks = [_check("result_schema_valid", True, f"verifier error: {type(exc).__name__}")]
        ok = all(c["passed"] for c in checks)
        summary = ("All independent checks agree with raw lap/telemetry data." if ok
                   else "Numbers disagree with raw data; do not trust this analysis.")
        if not mock_enabled() and result:
            from agno.agent import Agent
            try:
                summary = str(_call_agno(lambda m: Agent(model=m, instructions=[
                    "You are a verification judge. In 2 sentences explain the engineering conclusion using ONLY the numbers given."]),
                    json.dumps({"question": question, "result": result, "checks": checks}), emit, self.name))
            except Exception:  # noqa: BLE001 - narrative is optional; verdict is deterministic
                pass
        return Verdict(verified=ok, checks=checks, summary=summary)


class PitWallTeam:
    def __init__(self) -> None:
        self.strategist, self.coder, self.judge = RaceStrategistAgent(), TelemetryCoderAgent(), VerificationJudgeAgent()

    def analyze(self, question: str, emit: Emit | None = None) -> dict[str, Any]:
        emit = emit or (lambda _e: None)
        t_start = time.perf_counter()
        trace: list[dict[str, Any]] = []

        def step(agent: str, message: str, **extra: Any) -> None:
            ev = {"type": "step", "agent": agent, "message": message, "t_ms": int((time.perf_counter() - t_start) * 1000), **extra}
            trace.append(ev)
            emit(ev)

        step("Gateway", "Question received", question=question)
        h = self.strategist.run(question, emit)
        step(self.strategist.name, f"Hypothesis [{h.kind}]: {h.statement}", hypothesis=h.model_dump())
        proposal = self.coder.run(h, question, emit)
        step(self.coder.name, "Generated analysis script", code=proposal.code, explanation=proposal.explanation)

        report = validate(proposal.code)
        step("ASTGuard", "AST SAFE" if report.safe else f"BLOCKED: {len(report.violations)} violation(s)",
             ast=report.as_dict())
        attempts = 1
        if not report.safe and h.kind != "unsafe" and not mock_enabled():
            proposal = self.coder.run(h, question, emit, feedback="; ".join(report.violations))
            attempts = 2
            report = validate(proposal.code)
            step(self.coder.name, "Regenerated script after guardrail feedback", code=proposal.code)
            step("ASTGuard", "AST SAFE" if report.safe else "BLOCKED again", ast=report.as_dict())

        if report.safe:
            execution = tools.run_sandboxed_analysis(proposal.code)
            step("Sandbox", f"{execution['status']} in {execution['duration_ms']} ms", execution=execution)
        else:
            execution = {"status": "BLOCKED", "ast": report.as_dict(), "result": None, "stdout": "", "stderr": "", "duration_ms": 0}
            counters.d["blocked"] += 1

        verdict: Verdict | None = None
        if execution["status"] == "OK":
            verdict = self.judge.run(h, question, execution["result"], emit)
            step(self.judge.name, "VERIFIED" if verdict.verified else "REJECTED: mismatch with raw data",
                 verdict=verdict.model_dump())
            counters.d["verified"] += int(verdict.verified)
        total_ms = int((time.perf_counter() - t_start) * 1000)
        counters.d["analyses"] += 1
        counters.d["total_ms"] += total_ms
        out = {"question": question, "status": execution["status"], "hypothesis": h.model_dump(), "code": proposal.code,
               "explanation": proposal.explanation, "ast": report.as_dict(), "execution": execution,
               "verdict": verdict.model_dump() if verdict else None, "trace": trace, "attempts": attempts,
               "total_ms": total_ms, "engine": active_engine_label()}
        emit({"type": "final", "analysis": out})
        return out
