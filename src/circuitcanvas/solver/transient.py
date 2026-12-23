"""Implicit time integration for linear RLC networks."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
from scipy.linalg import (  # type: ignore[import-untyped]
    LinAlgError,
    lu_factor,
    lu_solve,
    null_space,
)

from circuitcanvas.domain.circuit import CircuitSnapshot, SimulationSettings
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Capacitor,
    Inductor,
    Lamp,
    Resistor,
    Switch,
    Voltmeter,
)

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


#: The first sample interval is crossed in backward-Euler steps of these relative
#: lengths. Connecting the battery is a jump: a capacitor straight across it charges
#: at once, and a mode far faster than the samples dies out at once. The trapezoidal
#: rule would carry both on for ever as a swing from sample to sample, but backward
#: Euler damps them. The steps shrink again at the end so that the rates of change
#: handed on belong to the end of the interval.
_START_STEPS = (1, 1, 2, 4, 8, 16, 32, 64, 64, 32, 16, 8, 4, 2, 1, 1)


def _undecided_currents(snapshot: CircuitSnapshot, system: MNASystem) -> np.ndarray | None:
    """An orthonormal basis of the currents that can circle in loops of 0 V parts.

    Ammeters or closed switches side by side fix only their total current, which
    makes the equations singular in exactly these directions.
    """
    if not has_wire_loop(snapshot):
        return None
    columns = [
        system.component_aux_indices[component.id]
        for component in snapshot.components
        if isinstance(component, Ammeter | Switch) and component.id in system.component_aux_indices
    ]
    loops = null_space(system.g[:, columns])
    basis = np.zeros((system.g.shape[0], loops.shape[1]))
    basis[columns] = loops
    return basis


class _Stepper:
    """Advances ``G x + C x' = b`` by one step, keeping x and x' true at the same moment.

    Each step solves for the change in x, so rounding is relative to the change and
    not to x itself, which would swamp the tiny currents of a very short step.

    ``undecided`` directions of the current get no share (the least-norm answer).
    That is done by pinning them rather than with a pseudo-inverse, whose cut-off
    would also throw away small but real currents.
    """

    def __init__(self, system: MNASystem, undecided: np.ndarray | None) -> None:
        self._system = system
        self._pin = 0.0 if undecided is None else undecided @ undecided.T
        self._factors: dict[float, object] = {}

    def _solve(self, weight: float, rhs: np.ndarray) -> np.ndarray:
        """Solve ``(G + weight·C) x = rhs``, factorizing once per step length."""
        factor = self._factors.get(weight)
        if factor is None:
            factor = lu_factor(self._system.g + weight * self._system.c + self._pin)
            self._factors[weight] = factor
        return np.asarray(lu_solve(factor, rhs), dtype=float)

    def _unbalanced(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(self._system.source_vector - self._system.g @ x, dtype=float)

    def backward_euler(self, x: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
        weight = 1.0 / step
        change = self._solve(weight, self._unbalanced(x))
        return x + change, weight * change

    def trapezoidal(
        self, x: np.ndarray, rate: np.ndarray, step: float
    ) -> tuple[np.ndarray, np.ndarray]:
        weight = 2.0 / step
        change = self._solve(weight, self._unbalanced(x) + self._system.c @ rate)
        return x + change, weight * change - rate


def _solve_state(
    settings: SimulationSettings, system: MNASystem, undecided: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Sample times, the state x and its rate of change x' at each, and the residual."""
    time = np.linspace(0.0, settings.duration, settings.samples, dtype=float)
    dt = float(time[1] - time[0])
    # The first sample is the moment before the battery is connected: all zero.
    state = np.zeros((settings.samples, system.g.shape[0]), dtype=float)
    rate = np.zeros_like(state)
    residual = np.zeros(settings.samples, dtype=float)

    try:
        stepper = _Stepper(system, undecided)
        x, x_rate = state[0], rate[0]
        for length in _START_STEPS:
            x, x_rate = stepper.backward_euler(x, dt * length / sum(_START_STEPS))
        state[1], rate[1] = x, x_rate
        for index in range(2, settings.samples):
            if settings.method == "backward-euler":
                x, x_rate = stepper.backward_euler(x, dt)
            else:
                x, x_rate = stepper.trapezoidal(x, x_rate, dt)
            state[index], rate[index] = x, x_rate
    except (LinAlgError, ValueError) as exc:
        raise CircuitSimulationError(
            "The circuit equations are singular. Check for floating nodes or ideal loops."
        ) from exc

    if not np.isfinite(state).all():
        raise CircuitSimulationError(
            "The transient solution became non-finite. Reduce the time step or check values."
        )
    equations = state[1:] @ system.g.T + rate[1:] @ system.c.T - system.source_vector
    residual[1:] = np.max(np.abs(equations), axis=1)
    return time, state, rate, residual


def simulate(snapshot: CircuitSnapshot) -> SimulationResult:
    diagnostics = validate(snapshot)
    if diagnostics:
        raise CircuitSimulationError(diagnostics[0].message)

    system = assemble(snapshot)
    settings, shortened = _resolve(snapshot.settings, system)
    time, state, rate, residual = _solve_state(
        settings, system, _undecided_currents(snapshot, system)
    )
    node_voltages = {node: _node_voltage(system, state, node) for node in snapshot.nodes}
    node_voltages.update(unpowered_voltages(snapshot, system, node_voltages))
    branches: dict[str, BranchResult] = {}

    for component in snapshot.components:
        voltage = node_voltages[component.node_a] - node_voltages[component.node_b]
        energy = np.zeros_like(voltage)
        change = None
        if isinstance(component, Resistor | Lamp):
            current = voltage / component.resistance
        elif isinstance(component, Capacitor):
            change = _node_voltage(system, rate, component.node_a) - _node_voltage(
                system, rate, component.node_b
            )
            current = component.capacitance * change
            energy = 0.5 * component.capacitance * voltage**2
        elif component.id in system.component_aux_indices:
            index = system.component_aux_indices[component.id]
            current = state[:, index].copy()
            if isinstance(component, Inductor):
                change = rate[:, index]
                energy = 0.5 * component.inductance * current**2
            elif isinstance(component, Battery):
                # Like the main battery: current counted out of its + end, so a
                # battery giving energy shows positive current and power.
                current = -current
        else:
            # A voltmeter, an open switch, or a bypassed ammeter: no current.
            current = np.zeros_like(voltage)
        power = voltage * current
        branches[component.id] = BranchResult(voltage, current, power, energy, change)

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
