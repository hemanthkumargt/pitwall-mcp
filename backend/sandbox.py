"""AST-validated, resource-limited execution of agent-written pandas/numpy code.

Layers (defence in depth):
  1. Static AST policy: import allow-list, forbidden names/attributes/dunders, no file/network primitives.
  2. Restricted `__builtins__` and a guarded `__import__` at run time.
  3. Separate interpreter process (`python -I`), scrubbed env, temp cwd, wall-clock timeout, CPU/memory rlimits.
This is NOT a substitute for container isolation; on Cloud Run the container itself is the outer boundary (gVisor).
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any

ALLOWED_IMPORTS = {"pandas", "numpy", "math", "statistics", "json", "datetime", "collections", "itertools", "functools"}
FORBIDDEN_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "breakpoint", "exit", "quit", "globals", "locals",
    "vars", "getattr", "setattr", "delattr", "memoryview", "help", "dir",
}
FORBIDDEN_MODULE_HINTS = {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "ctypes", "importlib", "requests",
                          "urllib", "http", "pickle", "builtins", "inspect", "signal", "threading", "multiprocessing"}
FORBIDDEN_ATTRS = {
    "read_csv", "read_parquet", "read_json", "read_excel", "read_pickle", "read_sql", "read_html", "read_feather",
    "to_csv", "to_parquet", "to_json", "to_pickle", "to_excel", "to_sql", "to_feather", "to_hdf", "to_html",
    "load", "loadtxt", "save", "savetxt", "fromfile", "tofile", "memmap", "system", "popen", "listdir", "remove",
    "unlink", "rmdir", "mkdir", "walk", "scandir", "eval", "query_expr",
}
MAX_CODE_BYTES = 20_000
STARTUP_ALLOWANCE_S = 10.0  # interpreter + pandas import + parquet load are not charged to the user-code timeout


@dataclass
class AstReport:
    safe: bool
    violations: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"safe": self.safe, "violations": self.violations}


def validate(code: str) -> AstReport:
    """Static policy check. Never executes the code."""
    if len(code.encode()) > MAX_CODE_BYTES:
        return AstReport(False, [f"code exceeds {MAX_CODE_BYTES} bytes"])
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return AstReport(False, [f"syntax error: {exc.msg} (line {exc.lineno})"])
    v: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                root = a.name.split(".")[0]
                if root not in ALLOWED_IMPORTS:
                    v.append(f"line {node.lineno}: import of '{a.name}' is blocked")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if node.level or root not in ALLOWED_IMPORTS:
                v.append(f"line {node.lineno}: import from '{node.module}' is blocked")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_NAMES:
                v.append(f"line {node.lineno}: use of '{node.id}' is blocked")
            elif node.id in FORBIDDEN_MODULE_HINTS and isinstance(node.ctx, ast.Load):
                v.append(f"line {node.lineno}: reference to module '{node.id}' is blocked")
            elif node.id.startswith("__"):
                v.append(f"line {node.lineno}: dunder name '{node.id}' is blocked")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                v.append(f"line {node.lineno}: dunder attribute '{node.attr}' is blocked")
            elif node.attr in FORBIDDEN_ATTRS:
                v.append(f"line {node.lineno}: attribute '.{node.attr}' (I/O or process access) is blocked")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            v.append(f"line {node.lineno}: global/nonlocal is blocked")
        elif isinstance(node, (ast.AsyncFunctionDef, ast.Await)):
            v.append(f"line {node.lineno}: async code is blocked")
    return AstReport(not v, sorted(set(v)))


_RUNNER = r'''
import json, sys, math, builtins as _b
import pandas as pd, numpy as np
laps = pd.read_parquet(sys.argv[1]); telemetry = pd.read_parquet(sys.argv[2])
code = open(sys.argv[3]).read()
try:
    import resource
    mem = int(sys.argv[4]) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (int(float(sys.argv[5])) + 15, int(float(sys.argv[5])) + 15))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
except Exception:
    pass
ALLOWED = %(allowed)s
_real_import = _b.__import__
def _guard(name, globals=None, locals=None, fromlist=(), level=0):
    if level or name.split(".")[0] not in ALLOWED:
        raise ImportError("import blocked: " + name)
    return _real_import(name, globals, locals, fromlist, level)
SAFE = {k: getattr(_b, k) for k in (
    "abs all any bool dict enumerate filter float int isinstance len list map max min pow print range reversed "
    "round set slice sorted str sum tuple zip repr divmod format hash iter next bytes complex frozenset "
    "ValueError TypeError KeyError IndexError ZeroDivisionError Exception ArithmeticError StopIteration "
    "True False None callable chr ord bin hex oct id type issubclass").split() if hasattr(_b, k)}
SAFE["__import__"] = _guard
SAFE["__build_class__"] = _b.__build_class__
SAFE["__name__"] = "sandbox"
env = {"__builtins__": SAFE, "laps": laps, "telemetry": telemetry, "pd": pd, "np": np, "math": math}
import signal
class _Timeout(BaseException):
    pass
def _alarm(*_a):
    raise _Timeout()
signal.signal(signal.SIGALRM, _alarm)
signal.setitimer(signal.ITIMER_REAL, float(sys.argv[5]))
try:
    exec(compile(code, "<agent_code>", "exec"), env)
except _Timeout:
    sys.stdout.write("\n__PITWALL_TIMEOUT__")
    sys.exit(0)
finally:
    signal.setitimer(signal.ITIMER_REAL, 0)
def conv(o):
    if isinstance(o, dict): return {str(k): conv(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)): return [conv(v) for v in o]
    if isinstance(o, pd.DataFrame): return conv(o.to_dict("records"))
    if isinstance(o, pd.Series): return conv(o.to_dict())
    if hasattr(o, "item"): o = o.item()
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))): return None
    if isinstance(o, (str, int, float, bool)) or o is None: return o
    return str(o)
sys.stdout.write("\n__PITWALL_RESULT__" + json.dumps(conv(env.get("result"))))
'''


def run_code(code: str, timeout_s: float = 5.0, memory_mb: int | None = None) -> dict[str, Any]:
    """Validate then execute. Returns {status, ast, result, stdout, stderr, duration_ms}."""
    from .tools import data_dir

    report = validate(code)
    if not report.safe:
        return {"status": "BLOCKED", "ast": report.as_dict(), "result": None, "stdout": "", "stderr": "",
                "duration_ms": 0}
    mem = memory_mb or int(os.getenv("SANDBOX_MEM_MB", "3072"))
    d = data_dir()
    with tempfile.TemporaryDirectory(prefix="pitwall_sbx_") as tmp:
        script = os.path.join(tmp, "agent_code.py")
        runner = os.path.join(tmp, "runner.py")
        with open(script, "w") as f:
            f.write(code)
        with open(runner, "w") as f:
            f.write(_RUNNER % {"allowed": repr(ALLOWED_IMPORTS)})
        env = {"PATH": os.environ.get("PATH", ""), "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "HOME": tmp}
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [sys.executable, "-I", runner, str(d / "laps.parquet"), str(d / "telemetry.parquet"), script,
                 str(mem), str(timeout_s)],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=timeout_s + STARTUP_ALLOWANCE_S)
        except subprocess.TimeoutExpired:
            return {"status": "TIMEOUT", "ast": report.as_dict(), "result": None, "stdout": "",
                    "stderr": f"execution exceeded {timeout_s}s", "duration_ms": int(timeout_s * 1000)}
    ms = int((time.perf_counter() - t0) * 1000)
    if "__PITWALL_TIMEOUT__" in proc.stdout:
        return {"status": "TIMEOUT", "ast": report.as_dict(), "result": None, "stdout": "",
                "stderr": f"user code exceeded {timeout_s}s", "duration_ms": ms}
    out, _, payload = proc.stdout.partition("\n__PITWALL_RESULT__")
    if proc.returncode != 0 or not payload:
        return {"status": "ERROR", "ast": report.as_dict(), "result": None, "stdout": out[-2000:],
                "stderr": proc.stderr[-2000:], "duration_ms": ms}
    return {"status": "OK", "ast": report.as_dict(), "result": json.loads(payload), "stdout": out[-2000:],
            "stderr": proc.stderr[-500:], "duration_ms": ms}
