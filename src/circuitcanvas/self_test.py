"""Solve a few circuits with known answers, to check a packaged copy of the app.

``CircuitCanvas --self-test REPORT`` writes what it found to a JSON file, because a
windowed app has no console. An app without its Rust library still starts and falls
back to SciPy, so the report also names the solver in use.
"""

from __future__ import annotations

import json
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np

from . import __version__
from .domain.circuit import Circuit, CircuitSnapshot, SimulationSettings
from .domain.components import Capacitor, Component, Resistor, Switch
from .solver import native
from .solver.transient import simulate

_VOLTS = 12.0
_FARADS = 1e-5

#: A name, a circuit, the exact voltage of C1 over time, and the largest error allowed.
_Check = tuple[str, CircuitSnapshot, Callable[[np.ndarray], np.ndarray], float]


def _circuit(*parts: Component, adaptive: bool = False) -> CircuitSnapshot:
    circuit = Circuit.new(_VOLTS)
    for part in parts:
        circuit.add_component(part)
    circuit.open_edge = None
    circuit.settings = SimulationSettings(duration=0.1, samples=1001, adaptive=adaptive)
    return circuit.snapshot()


def _charging(ohms: float) -> Callable[[np.ndarray], np.ndarray]:
    return lambda time: _VOLTS * (1.0 - np.exp(-time / (ohms * _FARADS)))


def _checks() -> Iterator[_Check]:
    rc = Resistor("R1", "n_pos", "a", 1000.0), Capacitor("C1", "a", "n_neg", _FARADS)
    yield "RC charging", _circuit(*rc), _charging(1000.0), 1e-3
    yield "RC charging, adaptive steps", _circuit(*rc, adaptive=True), _charging(1000.0), 1e-2

    # Enough unknowns for sparse matrices.
    count = 300
    nodes = ["n_pos", *(f"n{number}" for number in range(count))]
    ladder = [
        Resistor(f"R{number + 1}", nodes[number], nodes[number + 1], 10.0)
        for number in range(count)
    ]
    capacitor = Capacitor("C1", nodes[-1], "n_neg", _FARADS)
    yield "Large circuit", _circuit(*ladder, capacitor), _charging(10.0 * count), 1e-3

    # Charges through 1 kΩ until S1 opens at 50 ms, then discharges through 4.7 kΩ.
    flip = 0.05
    full = _VOLTS * 4700.0 / 5700.0
    charge = _FARADS * 1000.0 * 4700.0 / 5700.0
    discharge = _FARADS * 4700.0

    def switched(time: np.ndarray) -> np.ndarray:
        before = full * (1.0 - np.exp(-np.minimum(time, flip) / charge))
        return np.asarray(before * np.exp(-np.maximum(time - flip, 0.0) / discharge))

    yield (
        "Timed switch",
        _circuit(
            Switch("S1", "n_pos", "a", True, flips_at=flip),
            Resistor("R1", "a", "b", 1000.0),
            Capacitor("C1", "b", "n_neg", _FARADS),
            Resistor("R2", "b", "n_neg", 4700.0),
        ),
        switched,
        1e-2,
    )


def run(report: Path) -> int:
    """Write the report; 0 when every answer is right, 1 otherwise."""
    checks: list[dict[str, object]] = []
    content: dict[str, object] = {
        "version": __version__,
        "backend": "SciPy" if native._kernel is None else "Rust",
        "checks": checks,
    }
    passed = True
    try:
        for name, snapshot, exact, limit in _checks():
            result = simulate(snapshot)
            error = float(np.max(np.abs(result.branches["C1"].voltage - exact(result.time))))
            right = error <= limit
            passed = passed and right
            checks.append({"name": name, "error_volts": error, "limit": limit, "passed": right})
    except Exception:
        passed = False
        content["error"] = traceback.format_exc()
    content["passed"] = passed
    report.write_text(json.dumps(content, indent=2), encoding="utf-8")
    return 0 if passed else 1
