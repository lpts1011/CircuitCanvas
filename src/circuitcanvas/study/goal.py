"""Work backwards: which value of a part gives the voltage, current or power I want?"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace

import numpy as np
from scipy.optimize import brentq, minimize_scalar  # type: ignore[import-untyped]

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Ammeter,
    Component,
    Switch,
    Voltmeter,
    replace_value,
)
from circuitcanvas.solver.steady import steady_state
from circuitcanvas.solver.validation import validate

from .worked import time_constant

MAIN = "V1"
QUANTITIES = ("current", "voltage", "power", "time constant")
#: Values tried for each kind of part: anything a classroom circuit could use.
_RANGES = {
    "resistor": (1e-2, 1e8),
    "lamp": (1e-2, 1e6),
    "capacitor": (1e-13, 10.0),
    "inductor": (1e-8, 1e3),
    "battery": (1e-3, 1e3),
}
_E24 = (
    *(1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0),
    *(3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1),
)


@dataclass(frozen=True, slots=True)
class Goal:
    #: The part whose value may change ("V1" is the main battery).
    change: str
    quantity: str
    #: The part measured; ignored for the time constant.
    of: str
    target: float


@dataclass(frozen=True, slots=True)
class GoalAnswer:
    #: Every value that reaches the target, smallest first.
    values: tuple[float, ...]
    #: Smallest and largest result any value can give.
    reachable: tuple[float, float]
    #: The value that gives the largest result, when it lies inside the range tried.
    best: float | None


def standard_value(value: float) -> float:
    """The nearest resistor you can buy in the common E24 series (5 %)."""
    exponent = math.floor(math.log10(value))
    choices = [
        float(f"{mantissa}e{power}") for power in (exponent, exponent + 1) for mantissa in _E24
    ]
    return min(choices, key=lambda choice: abs(math.log(choice / value)))


def changeable(snapshot: CircuitSnapshot) -> tuple[str, ...]:
    """Parts with a value to look for."""
    return (
        MAIN,
        *(
            part.id
            for part in snapshot.components
            if not isinstance(part, Ammeter | Voltmeter | Switch)
        ),
    )


def with_value(snapshot: CircuitSnapshot, name: str, value: float) -> CircuitSnapshot:
    if name == MAIN:
        return replace(snapshot, source=replace(snapshot.source, voltage=value))
    return replace(
        snapshot,
        components=tuple(
            replace_value(part, value) if part.id == name else part for part in snapshot.components
        ),
    )


def measure(snapshot: CircuitSnapshot, quantity: str, of: str) -> float | None:
    """A final value's size (direction does not matter to a target), or the time constant."""
    if quantity == "time constant":
        return time_constant(snapshot)
    final = steady_state(snapshot, check_settles=False)
    if final is None:
        return None
    reading = final.source if of == MAIN else final.parts[of]
    return abs(
        {"current": reading.current, "voltage": reading.voltage, "power": reading.power}[quantity]
    )


def _kind(snapshot: CircuitSnapshot, name: str) -> str:
    if name == MAIN:
        return "battery"
    part: Component = next(part for part in snapshot.components if part.id == name)
    return part.kind.value


def find_value(snapshot: CircuitSnapshot, goal: Goal) -> GoalAnswer | None:
    """Every value of ``goal.change`` that meets the target, and what is reachable at all.

    None when the circuit cannot be solved or the part makes no difference.
    """
    if validate(snapshot) or steady_state(snapshot) is None:
        return None
    low, high = _RANGES[_kind(snapshot, goal.change)]

    def result(position: float) -> float:
        found = measure(with_value(snapshot, goal.change, 10.0**position), goal.quantity, goal.of)
        return math.nan if found is None else found

    grid = np.linspace(math.log10(low), math.log10(high), 241)
    values = np.array([result(position) for position in grid])
    if not np.isfinite(values).all():
        return None
    smallest, largest = float(values.min()), float(values.max())
    if largest - smallest <= 1e-6 * max(largest, 1e-12):
        return None

    # A peak between grid points (maximum power) must be found, or a target just
    # below it would be missed on both sides.
    peak = int(values.argmax())
    best = None
    points = [float(position) for position in grid]
    if 0 < peak < len(grid) - 1:
        top = minimize_scalar(
            lambda position: -result(position),
            bounds=(grid[peak - 1], grid[peak + 1]),
            method="bounded",
            options={"xatol": 1e-10},
        )
        largest = max(largest, -float(top.fun))
        # Only a real peak: a curve that levels off also "peaks" by rounding.
        if largest > 1.001 * max(values[0], values[-1]):
            best = float(f"{10.0 ** float(top.x):.6g}")
            points = sorted([*points, float(top.x)])

    if best is not None and math.isclose(goal.target, largest, rel_tol=1e-6):
        return GoalAnswer((best,), (smallest, largest), best)
    found = _crossings(lambda position: result(position) - goal.target, points)
    return GoalAnswer(tuple(found), (smallest, largest), best)


def _crossings(difference: Callable[[float], float], points: list[float]) -> list[float]:
    found: list[float] = []
    sizes = [difference(point) for point in points]
    for index in range(len(points) - 1):
        left, right = sizes[index], sizes[index + 1]
        if left == 0.0 or left * right < 0.0:
            root = (
                points[index]
                if left == 0.0
                else brentq(difference, points[index], points[index + 1], xtol=1e-13, rtol=1e-13)
            )
            value = float(f"{10.0**root:.10g}")
            if not found or not math.isclose(value, found[-1], rel_tol=1e-6):
                found.append(value)
    return found
