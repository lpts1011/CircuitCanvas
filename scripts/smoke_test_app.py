"""Check that a built CircuitCanvas executable starts, keeps running and solves circuits.

    QT_QPA_PLATFORM=offscreen python scripts/smoke_test_app.py dist/CircuitCanvas/CircuitCanvas.exe

A frozen app that is missing a library or data file usually exits within a
second or two, so staying alive for a few seconds is a useful first check.
It is not enough: without its Rust library the app starts and quietly uses SciPy.
So the app then solves circuits with known answers, once with Rust and once without.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

STARTUP_SECONDS = 8.0
SELF_TEST_SECONDS = 120.0


def starts(app: str) -> bool:
    process = subprocess.Popen([app], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        process.wait(timeout=STARTUP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        print(f"OK: {app} was still running after {STARTUP_SECONDS:g} s")
        return True
    output = process.stdout.read() if process.stdout is not None else ""
    print(output)
    print(f"FAILED: {app} exited early with code {process.returncode}")
    return False


def solves(app: str, backend: str) -> bool:
    """Whether the app gets every answer right, using the solver it is meant to use."""
    environment = {**os.environ, "CIRCUITCANVAS_PYTHON_ONLY": "0" if backend == "Rust" else "1"}
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "report.json"
        try:
            code = subprocess.run(
                [app, "--self-test", str(path)], env=environment, timeout=SELF_TEST_SECONDS
            ).returncode
        except subprocess.TimeoutExpired:
            print(f"FAILED: the {backend} self-test took over {SELF_TEST_SECONDS:g} s")
            return False
        if not path.exists():
            print(f"FAILED: the {backend} self-test exited with code {code} and no report")
            return False
        report = json.loads(path.read_text(encoding="utf-8"))
    used = report["backend"]
    for check in report["checks"]:
        verdict = "OK" if check["passed"] else "FAILED"
        print(f"{verdict}: {used}, {check['name']}: off by {check['error_volts']:.1e} V at most")
    if "error" in report:
        print(report["error"])
    if used != backend:
        print(f"FAILED: the app used {used} instead of {backend}")
        return False
    if code != 0 or not report["passed"]:
        print(f"FAILED: the {backend} self-test exited with code {code}")
        return False
    return True


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    app = sys.argv[1]
    results = [starts(app), solves(app, "Rust"), solves(app, "SciPy")]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
