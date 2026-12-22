"""Implicit time integration for linear RLC networks."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.linalg import LinAlgError, lu_solve  # type: ignore[import-untyped]
from scipy.sparse import issparse  # type: ignore[import-untyped]

from circuitcanvas.domain.circuit import CircuitSnapshot, SimulationSettings
from circuitcanvas.domain.components import (
    Battery,
    Capacitor,
    Inductor,
    Lamp,
    Resistor,
    Switch,
    Voltmeter,
)

from . import cancellation, native
from .mna import MNASystem, assemble
from .results import BranchResult, SimulationResult
from .timescale import time_span_estimate
from .validation import conducting_networks, has_wire_loop, validate


class CircuitSimulationError(RuntimeError):
    """Raised when a circuit cannot produce a trustworthy simulation."""


def _node_voltage(system: MNASystem, state: np.ndarray, node: str) -> np.ndarray:
    index = system.node_indices.get(node)
    if index is None:
        return np.zeros(state.shape[0], dtype=float)
    return state[:, index]


def unpowered_voltages(
    snapshot: CircuitSnapshot, system: MNASystem, known: dict[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """Voltages of branches joined to the circuit only by voltmeters or open switches.

    No current reaches such a branch, so all of it sits at one voltage, which the
    ideal equations leave open. Real meters settle it: a voltmeter has a very
    high but finite resistance and an open switch a higher one still, so the
    branch takes the voltage it is joined to through voltmeters (the average, if
    several), else through open switches. A voltmeter then reads 0 V across a
    dead branch, as a real one does.
    """
    networks = conducting_networks(snapshot)
    powered = networks.find(snapshot.source.node_a)
    samples = len(next(iter(known.values())))
    nodes = set(snapshot.nodes)
    for component in snapshot.components:
        nodes.update((component.node_a, component.node_b))
    groups: dict[str, list[str]] = {}
    for node in nodes:
        root = networks.find(node)
        if root != powered:
            groups.setdefault(root, []).append(node)
    if not groups:
        return {}

    def links(kinds: tuple[type, ...]) -> list[tuple[str, str]]:
        return [
            (component.node_a, component.node_b)
            for component in snapshot.components
            if isinstance(component, kinds)
            and (not isinstance(component, Switch) or not component.closed)
        ]

    solved: dict[str, np.ndarray] = {}

    def value(node: str) -> np.ndarray | None:
        root = networks.find(node)
        if root == powered:
            return known.get(node, np.zeros(samples))
        return solved.get(root)

    for kinds in ((Voltmeter,), (Voltmeter, Switch)):
        edges = links(kinds)
        while True:
            unknown = sorted(root for root in groups if root not in solved)
            index = {root: row for row, root in enumerate(unknown)}
            matrix = np.zeros((len(unknown), len(unknown)))
            rhs = np.zeros((len(unknown), samples))
            anchored: set[str] = set()
            for node_a, node_b in edges:
                for here, there in ((node_a, node_b), (node_b, node_a)):
                    row = index.get(networks.find(here))
                    if row is None or networks.find(here) == networks.find(there):
                        continue
                    matrix[row, row] += 1.0
                    other = index.get(networks.find(there))
                    if other is None:
                        fixed = value(there)
                        assert fixed is not None
                        rhs[row] += fixed
                        anchored.add(unknown[row])
                    else:
                        matrix[row, other] -= 1.0
            # Solve only the groups that some path of links ties to a known voltage.
            reach = set(anchored)
            frontier = list(anchored)
            while frontier:
                row = index[frontier.pop()]
                for column in np.flatnonzero(matrix[row]):
                    root = unknown[int(column)]
                    if root not in reach:
                        reach.add(root)
                        frontier.append(root)
            if not reach:
                break
            rows = [index[root] for root in sorted(reach)]
            voltages = np.linalg.solve(matrix[np.ix_(rows, rows)], rhs[rows])
            for row, root in zip(rows, sorted(reach), strict=True):
                solved[root] = voltages[rows.index(row)]
    zero = np.zeros(samples)
    return {node: solved.get(root, zero) for root, members in groups.items() for node in members}


def _resolve(settings: SimulationSettings, system: MNASystem) -> tuple[SimulationSettings, bool]:
    """The settings to run with, and whether the automatic span was shortened."""
    if not settings.auto_duration:
        return settings, False
    estimate = time_span_estimate(system, settings.samples)
    if estimate is None:
        return settings, False
    span, shortened = estimate
    return replace(settings, duration=span), shortened


class _Factor:
    """Solves ``lhs x = b``: by LU, or by the least-norm answer when a loop of
    switches or ammeters leaves the share of current between them open."""

    def __init__(self, lhs: np.ndarray, *, least_norm: bool) -> None:
        self._inverse = np.linalg.pinv(lhs, rcond=1e-12) if least_norm else None
        self._sparse = native.sparse_factor(lhs) if issparse(lhs) else None
        self._lu = None if least_norm or self._sparse is not None else native.factor(lhs)

    def solve(self, rhs: np.ndarray) -> np.ndarray:
        if self._sparse is not None:
            return np.asarray(self._sparse.solve(rhs), dtype=float)
        if self._inverse is not None:
            return np.asarray(self._inverse @ rhs, dtype=float)
        return np.asarray(lu_solve(self._lu, rhs), dtype=float)


def _solve_state(
    settings: SimulationSettings, system: MNASystem, *, least_norm: bool = False
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    time = np.linspace(0.0, settings.duration, settings.samples, dtype=float)
    dt = float(time[1] - time[0])
    b_on = system.source_vector
    trapezoidal = settings.method != "backward-euler"
    try:
        sparse = issparse(system.c)
        dynamic = bool(system.c.size) if sparse else bool(np.any(system.c))
        if settings.adaptive and dynamic:
            adaptive = None
            if native._kernel is not None and not least_norm and not sparse and len(b_on) <= 64:
                adaptive = native.adaptive(
                    system.g, system.c, b_on, settings.duration, settings.samples, trapezoidal
                )
            grid, values, errors = adaptive or _adaptive_state(settings, system, least_norm)
            if not np.isfinite(values).all() or not np.isfinite(errors).all():
                raise CircuitSimulationError(
                    "Non-finite adaptive solution. Check component values."
                )
            return grid, values, errors
        scaled = 2.0 * system.c / dt if trapezoidal else system.c / dt
        lhs = system.g + scaled
        history = scaled - system.g if trapezoidal else scaled
        if not dynamic:
            # A DC step has a single post-switch state, including ideal wire loops.
            solution = _Factor(lhs, least_norm=least_norm).solve(b_on)
            state = np.empty((settings.samples, len(solution)))
            state[0] = 0
            state[1:] = solution
            residual = np.full(settings.samples, np.linalg.norm(lhs @ solution - b_on, np.inf))
            residual[0] = 0
            if trapezoidal:
                residual[1] *= 0.5
        elif native._kernel is not None and not least_norm:
            integrate = native.integrate_sparse if sparse else native.integrate
            state, residual = integrate(
                system.g, system.c, b_on, lhs, history, dt, trapezoidal, settings.samples
            )
        else:
            state = np.zeros((settings.samples, system.g.shape[0]), dtype=float)
            residual = np.zeros(settings.samples, dtype=float)
            b_off = np.zeros_like(b_on)
            factor = _Factor(lhs, least_norm=least_norm)
            if not trapezoidal:
                for index in range(1, settings.samples):
                    if index % 64 == 0:
                        cancellation.check()
                    state[index] = factor.solve(history @ state[index - 1] + b_on)
                    equation = (
                        system.g @ state[index]
                        + system.c @ ((state[index] - state[index - 1]) / dt)
                        - b_on
                    )
                    residual[index] = np.linalg.norm(equation, ord=np.inf)
            else:
                for index in range(1, settings.samples):
                    if index % 64 == 0:
                        cancellation.check()
                    previous_b = b_off if index == 1 else b_on
                    state[index] = factor.solve(history @ state[index - 1] + previous_b + b_on)
                    equation = (
                        system.g @ ((state[index] + state[index - 1]) / 2.0)
                        + system.c @ ((state[index] - state[index - 1]) / dt)
                        - (previous_b + b_on) / 2.0
                    )
                    residual[index] = np.linalg.norm(equation, ord=np.inf)
    except (LinAlgError, ValueError, np.linalg.LinAlgError) as exc:
        raise CircuitSimulationError(
            "The circuit equations are singular. Check for floating nodes or ideal loops."
        ) from exc

    if not np.isfinite(state).all():
        raise CircuitSimulationError(
            "The transient solution became non-finite. Reduce the time step or check values."
        )
    return time, state, residual


def simulate(snapshot: CircuitSnapshot) -> SimulationResult:
    diagnostics = validate(snapshot)
    if diagnostics:
        raise CircuitSimulationError(diagnostics[0].message)

    return _simulate_validated(snapshot)


def _simulate_validated(snapshot: CircuitSnapshot) -> SimulationResult:
    cancellation.check()
    least_norm = has_wire_loop(snapshot)
    system = assemble(snapshot, allow_sparse=not least_norm)
    settings, shortened = _resolve(snapshot.settings, system)
    time, state, residual = _solve_state(settings, system, least_norm=least_norm)
    dt = np.diff(time) if settings.adaptive else float(time[1] - time[0])
    cancellation.check()
    node_voltages = {node: _node_voltage(system, state, node) for node in snapshot.nodes}
    node_voltages.update(unpowered_voltages(snapshot, system, node_voltages))
    branches: dict[str, BranchResult] = {}

    zero = np.broadcast_to(0.0, time.shape)
    for component in snapshot.components:
        voltage = node_voltages[component.node_a] - node_voltages[component.node_b]
        energy = zero
        if isinstance(component, Resistor | Lamp):
            current = voltage / component.resistance
        elif isinstance(component, Capacitor):
            current = np.zeros_like(voltage)
            current[1:] = component.capacitance * np.diff(voltage) / dt
            energy = 0.5 * component.capacitance * voltage**2
        elif component.id in system.component_aux_indices:
            current = state[:, system.component_aux_indices[component.id]].copy()
            if isinstance(component, Inductor):
                energy = 0.5 * component.inductance * current**2
            elif isinstance(component, Battery):
                # Like the main battery: current counted out of its + end, so a
                # battery giving energy shows positive current and power.
                current = -current
        else:
            # A voltmeter, an open switch, or a bypassed ammeter: no current.
            current = zero
        power = zero if current is zero else voltage * current
        branches[component.id] = BranchResult(voltage, current, power, energy)

    source_current = state[:, system.source_index]
    source_voltage = np.full_like(source_current, snapshot.source.voltage)
    source_voltage[0] = 0.0
    source_power = source_voltage * source_current
    peak_current = float(np.max(np.abs(source_current)))
    total_energy = float(sum(branch.energy[-1] for branch in branches.values()))

    return SimulationResult.create(
        time=time,
        state=state,
        node_voltages=node_voltages,
        branches=branches,
        source_current=source_current,
        source_power=source_power,
        kcl_residual=residual,
        metrics={
            "peak_current_a": peak_current,
            "final_source_current_a": float(source_current[-1]),
            "final_source_power_w": float(source_power[-1]),
            "stored_energy_j": total_energy,
            "max_residual": float(np.max(residual)),
            # 1 when the automatic span stops before the ringing has died away.
            "span_shortened": 1.0 if shortened else 0.0,
        },
    )


def _adaptive_state(
    settings: SimulationSettings, system: MNASystem, least_norm: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compare one step with two half steps. Keep both accepted half steps
    so capacitor currents, residuals and worked equations use the same grid.
    """
    from functools import lru_cache

    g, c, b = system.g, system.c, system.source_vector
    trap = settings.method == "trapezoidal"
    end = settings.duration
    times = [0.0]
    states = [np.zeros_like(b)]
    residuals = [0.0]
    peak = np.zeros_like(b)

    @lru_cache(maxsize=4)
    def coefficients(h: float) -> tuple[_Factor, np.ndarray]:
        scaled = (2.0 if trap else 1.0) * c / h
        return _Factor(g + scaled, least_norm=least_norm), scaled - g if trap else scaled

    def advance(x: np.ndarray, h: float, first: bool) -> np.ndarray:
        factor, history = coefficients(h)
        rhs = history @ x + b
        return factor.solve(rhs + b if trap and not first else rhs)

    h = end / min(settings.samples - 1, 64)
    for _ in range(50000):
        cancellation.check()
        t = times[-1]
        remaining = end - t
        if h >= remaining * (1 - 1e-14):
            h = remaining
        half = h * 0.5
        if not t < t + half < t + h:
            raise CircuitSimulationError("Adaptive time step became too small. Shorten the span.")
        x = states[-1]
        coarse = advance(x, h, t == 0)
        middle = advance(x, half, t == 0)
        fine = advance(middle, half, False)
        # At the source discontinuity, normalise against the initial trial.
        if t == 0:
            peak = np.maximum(peak, np.abs(fine))
        scale = 1e-10 + 1e-5 * np.maximum(peak, np.abs(fine))
        error = float(np.max(np.abs(fine - coarse) / scale))
        if not np.isfinite(error):
            raise CircuitSimulationError("Non-finite adaptive solution. Check component values.")
        if error > 1.0:
            h = half
            continue
        for moment, y in ((t + half, middle), (end if h == remaining else t + h, fine)):
            prev = states[-1]
            v = (prev + y) * 0.5 if trap else y
            drive = b * 0.5 if trap and len(times) == 1 else b
            equation = g @ v + c @ ((y - prev) / (moment - times[-1])) - drive
            residuals.append(float(np.linalg.norm(equation, np.inf)))
            times.append(moment)
            states.append(y)
            peak = np.maximum(peak, np.abs(y))
        if times[-1] >= end:
            return np.asarray(times), np.asarray(states), np.asarray(residuals)
        if error < 0.1:
            h *= 2
    raise CircuitSimulationError("Adaptive step limit reached. Shorten the time span.")
