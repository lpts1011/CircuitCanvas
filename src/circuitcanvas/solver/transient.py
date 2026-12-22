"""Implicit time integration for linear RLC networks."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np
from scipy.linalg import (  # type: ignore[import-untyped]
    LinAlgError,
    lu_solve,
    null_space,
)
from scipy.sparse import issparse  # type: ignore[import-untyped]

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
from circuitcanvas.domain.phases import phases

from . import cancellation, native
from .mna import MNASystem, assemble, stored_vector
from .results import BranchResult, SimulationResult
from .timescale import nice_ceil, time_span_estimate
from .validation import conducting_networks, has_wire_loop, validate


class CircuitSimulationError(RuntimeError):
    """Raised when a circuit cannot produce a trustworthy simulation."""


def _node_voltage(system: MNASystem, state: np.ndarray, node: str) -> np.ndarray:
    index = system.node_indices.get(node)
    if index is None:
        return np.zeros(state.shape[0], dtype=float)
    return state[:, index]


def unpowered_voltages(
    snapshot: CircuitSnapshot, known: dict[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """Voltages of branches joined to the circuit only by voltmeters or open switches.

    ``known`` holds their voltages measured from a point of their own: all zero, unless
    a charged capacitor there still drives a current. No current links that point to
    the main circuit, so the ideal equations leave its voltage open. Real meters settle
    it: a voltmeter has a very high but finite resistance and an open switch a higher
    one still, so the branch takes the voltage it is joined to through voltmeters (the
    average, if several), else through open switches. A voltmeter then reads 0 V across
    a dead branch, as a real one does.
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

    def own(node: str) -> np.ndarray:
        return known.get(node, np.zeros(samples))

    def value(node: str) -> np.ndarray | None:
        root = networks.find(node)
        if root == powered:
            return own(node)
        return solved[root] + own(node) if root in solved else None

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
                        rhs[row] += fixed - own(here)
                        anchored.add(unknown[row])
                    else:
                        matrix[row, other] -= 1.0
                        rhs[row] += own(there) - own(here)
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
    return {
        node: solved.get(root, zero) + own(node)
        for root, members in groups.items()
        for node in members
    }


def _resolve(
    settings: SimulationSettings, starts: list[float], systems: list[MNASystem]
) -> tuple[SimulationSettings, bool]:
    """The settings to run with, and whether the automatic span was shortened."""
    if not settings.auto_duration:
        return settings, False
    estimate = time_span_estimate(systems[-1], settings.samples)
    last = starts[-1]
    if last == 0.0:
        if estimate is None:
            return settings, False
        return replace(settings, duration=estimate[0]), estimate[1]
    # Up to the last flip, then as long as the circuit needs after it, and never so
    # little that what the flip did cannot be seen.
    after, shortened = estimate if estimate is not None else (last, False)
    return replace(settings, duration=nice_ceil(last + max(after, last / 2.0))), shortened


#: The first sample interval is crossed in damped steps of these relative lengths.
#: Connecting the battery is a jump: a capacitor straight across it charges at once,
#: and a mode far faster than the samples dies out at once. The trapezoidal rule would
#: carry both on for ever as a swing from sample to sample. The steps shrink again at
#: the end so that the rates of change handed on belong to the end of the interval.
_START_STEPS = (1, 1, 2, 4, 8, 16, 32, 64, 64, 32, 16, 8, 4, 2, 1, 1)


#: Trapezoidal steps for each sample of a run with flips. One part of it may be much
#: shorter than the whole, and so have few samples of its own.
_FINE_STEPS = 4
#: Stage length of the damped two-stage step (the L-stable SDIRK2 method).
_STAGE = 1.0 - math.sqrt(0.5)


def undecided_currents(snapshot: CircuitSnapshot, system: MNASystem) -> np.ndarray | None:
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
            lhs = self._system.g + weight * self._system.c + self._pin
            factor = native.sparse_factor(lhs) if issparse(lhs) else native.factor(lhs)
            self._factors[weight] = factor
        if hasattr(factor, "solve"):
            return np.asarray(factor.solve(rhs), dtype=float)
        return np.asarray(lu_solve(factor, rhs, check_finite=False), dtype=float)

    def start(self, stored: np.ndarray, step: float) -> np.ndarray:
        """One backward-Euler step from what the capacitors and inductors hold (``C x``)."""
        return self._solve(1.0 / step, self._system.source_vector + stored / step)

    def _unbalanced(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(self._system.source_vector - self._system.g @ x, dtype=float)

    def backward_euler(self, x: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
        weight = 1.0 / step
        change = self._solve(weight, self._unbalanced(x))
        return x + change, weight * change

    def damped(self, x: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
        """Two backward-Euler stages: as damped as one, and accurate to second order."""
        _, rate = self.backward_euler(x, _STAGE * step)
        return self.backward_euler(x + (1.0 - _STAGE) * step * rate, _STAGE * step)

    def trapezoidal(
        self, x: np.ndarray, rate: np.ndarray, step: float
    ) -> tuple[np.ndarray, np.ndarray]:
        weight = 2.0 / step
        change = self._solve(weight, self._unbalanced(x) + self._system.c @ rate)
        return x + change, weight * change - rate


@dataclass(frozen=True, slots=True)
class _Run:
    """The state x and its rate of change at each moment, and how well they balance."""

    state: np.ndarray
    rate: np.ndarray
    residual: np.ndarray


def _integrate(
    system: MNASystem,
    undecided: np.ndarray | None,
    stored: np.ndarray,
    start: float,
    moments: np.ndarray,
    dt: float,
    method: str,
    pieces: int,
) -> _Run:
    """Follow a fixed circuit from ``start``, reporting its state at each moment."""
    state = np.zeros((len(moments), system.g.shape[0]), dtype=float)
    rate = np.zeros_like(state)
    try:
        stepper = _Stepper(system, undecided)
        x = x_rate = np.zeros(0)
        before = start
        if not system.c.size or (not issparse(system.c) and not np.any(system.c)):
            solution = stepper._solve(1.0, system.source_vector)
            state[:] = solution
            return _Run(
                state,
                rate,
                np.full(
                    len(moments), np.linalg.norm(system.g @ solution - system.source_vector, np.inf)
                ),
            )
        for index, moment in enumerate(moments):
            if index % 64 == 0:
                cancellation.check()
            if (
                index == 1
                and len(moments) > 2
                and native._kernel is not None
                and undecided is None
                and pieces == 1
                and np.allclose(np.diff(moments), dt, rtol=1e-8, atol=0)
            ):
                trap = method == "trapezoidal"
                lhs = system.g + ((2.0 if trap else 1.0) / dt) * system.c
                integrate = native.integrate_sparse if issparse(lhs) else native.integrate
                state, rate = integrate(
                    system.g,
                    system.c,
                    system.source_vector,
                    lhs,
                    system.c,
                    dt,
                    trap,
                    len(moments),
                    x,
                    x_rate,
                )
                break
            gap = float(moment - before)
            if index == 0 or before - start < dt / 2.0:
                # The second interval too, when a flip left next to nothing of the first.
                for number, length in enumerate(_START_STEPS):
                    step = gap * length / sum(_START_STEPS)
                    if index == 0 and number == 0:
                        x = stepper.start(stored, step)
                    elif index == 0 and number == 1:
                        x, x_rate = stepper.backward_euler(x, step)
                    else:
                        x, x_rate = stepper.damped(x, step)
            else:
                # The same length exactly, so that its factorization is reused.
                step = dt if math.isclose(gap, dt, rel_tol=1e-6) else gap
                if method == "backward-euler":
                    x, x_rate = stepper.backward_euler(x, step)
                else:
                    for _ in range(pieces):
                        x, x_rate = stepper.trapezoidal(x, x_rate, step / pieces)
            state[index], rate[index] = x, x_rate
            before = float(moment)
    except (LinAlgError, ValueError) as exc:
        raise CircuitSimulationError(
            "The circuit equations are singular. Check for floating nodes or ideal loops."
        ) from exc
    if not np.isfinite(state).all():
        raise CircuitSimulationError(
            "The transient solution became non-finite. Reduce the time step or check values."
        )
    equations = state @ system.g.T + rate @ system.c.T - system.source_vector
    return _Run(state, rate, np.max(np.abs(equations), axis=1))


@dataclass(frozen=True, slots=True)
class _Readings:
    node_voltages: dict[str, np.ndarray]
    #: Voltage, current, and rate of change (None where it has no meaning) of each part.
    parts: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray | None]]
    source_current: np.ndarray


def _read(snapshot: CircuitSnapshot, system: MNASystem, run: _Run) -> _Readings:
    """What every node and part shows, from the unknowns of a fixed circuit."""
    nodes = {node: _node_voltage(system, run.state, node) for node in snapshot.nodes}
    nodes.update(unpowered_voltages(snapshot, nodes))
    parts: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray | None]] = {}
    for component in snapshot.components:
        voltage = nodes[component.node_a] - nodes[component.node_b]
        change = None
        if isinstance(component, Resistor | Lamp):
            current = voltage / component.resistance
        elif isinstance(component, Capacitor):
            change = _node_voltage(system, run.rate, component.node_a) - _node_voltage(
                system, run.rate, component.node_b
            )
            current = component.capacitance * change
        elif component.id in system.component_aux_indices:
            index = system.component_aux_indices[component.id]
            current = run.state[:, index].copy()
            if isinstance(component, Inductor):
                change = run.rate[:, index]
            elif isinstance(component, Battery):
                # Like the main battery: current counted out of its + end, so a
                # battery giving energy shows positive current and power.
                current = -current
        else:
            # A voltmeter, an open switch, or a bypassed ammeter: no current.
            current = np.zeros_like(voltage)
        parts[component.id] = (voltage, current, change)
    return _Readings(nodes, parts, run.state[:, system.source_index])


def simulate(snapshot: CircuitSnapshot) -> SimulationResult:
    """Solve the run from the moment the battery is connected.

    Between two flips of a switch the circuit is fixed and solved as one. At a flip the
    capacitor voltages and inductor currents carry on; everything else may jump.
    """
    diagnostics = validate(snapshot)
    if diagnostics:
        raise CircuitSimulationError(diagnostics[0].message)

    return _simulate_validated(snapshot)


def _simulate_validated(snapshot: CircuitSnapshot) -> SimulationResult:
    cancellation.check()
    stages = phases(snapshot)
    systems = [
        assemble(stage.snapshot, isolated=index > 0, allow_sparse=not has_wire_loop(stage.snapshot))
        for index, stage in enumerate(stages)
    ]
    settings, shortened = _resolve(snapshot.settings, [stage.start for stage in stages], systems)
    # The first sample is the moment before the battery is connected: all zero.
    time = np.linspace(0.0, settings.duration, settings.samples, dtype=float)
    first = systems[0]
    if settings.adaptive and len(stages) == 1 and not has_wire_loop(snapshot) and first.modes:
        candidate = None
        if native._kernel is not None and not issparse(first.g) and len(first.source_vector) <= 64:
            candidate = native.adaptive(
                first.g,
                first.c,
                first.source_vector,
                settings.duration,
                settings.samples,
                settings.method == "trapezoidal",
            )
        time = (candidate or _adaptive_state(settings, first, False))[0]
    dt = float(time[1] - time[0])
    kinds = {component.id: component for component in snapshot.components}
    voltages = {name: np.zeros_like(time) for name in kinds}
    currents = {name: np.zeros_like(time) for name in kinds}
    rates = {
        name: np.zeros_like(time)
        for name, component in kinds.items()
        if isinstance(component, Capacitor | Inductor)
    }
    node_voltages = {node: np.zeros_like(time) for node in snapshot.nodes}
    source_current = np.zeros_like(time)
    residual = np.zeros_like(time)
    held: dict[str, float] = {}

    for number, (stage, system) in enumerate(zip(stages, systems, strict=True)):
        if stage.start >= time[-1]:
            break
        within = time > stage.start * (1.0 + 1e-9)
        end = stages[number + 1].start if number + 1 < len(stages) else math.inf
        within &= time <= end * (1.0 + 1e-9)
        moments = time[within]
        shown = len(moments)
        # Also the state at the flip itself, which lies between two samples.
        if end < time[-1] and (not shown or moments[-1] < end * (1.0 - 1e-9)):
            moments = np.append(moments, end)
        run = _integrate(
            system,
            undecided_currents(stage.snapshot, system),
            stored_vector(stage.snapshot, system, held),
            stage.start,
            moments,
            dt,
            settings.method,
            _FINE_STEPS if len(stages) > 1 else 1,
        )
        readings = _read(stage.snapshot, system, run)
        residual[within] = run.residual[:shown]
        source_current[within] = readings.source_current[:shown]
        for node, values in readings.node_voltages.items():
            node_voltages[node][within] = values[:shown]
        for name, (voltage, current, change) in readings.parts.items():
            voltages[name][within] = voltage[:shown]
            currents[name][within] = current[:shown]
            if change is not None:
                rates[name][within] = change[:shown]
                stored = voltage if isinstance(kinds[name], Capacitor) else current
                held[name] = float(stored[-1])

    branches: dict[str, BranchResult] = {}
    zero = np.broadcast_to(0.0, time.shape)
    for name, component in kinds.items():
        voltage, current = voltages[name], currents[name]
        energy = zero
        if isinstance(component, Capacitor):
            energy = 0.5 * component.capacitance * voltage**2
        elif isinstance(component, Inductor):
            energy = 0.5 * component.inductance * current**2
        branches[name] = BranchResult(voltage, current, voltage * current, energy, rates.get(name))
    source_voltage = np.full_like(source_current, snapshot.source.voltage)
    source_voltage[0] = 0.0
    source_power = source_voltage * source_current

    return SimulationResult.create(
        time=time,
        node_voltages=node_voltages,
        branches=branches,
        source_current=source_current,
        source_power=source_power,
        kcl_residual=residual,
        metrics={
            "peak_current_a": float(np.max(np.abs(source_current))),
            "final_source_current_a": float(source_current[-1]),
            "final_source_power_w": float(source_power[-1]),
            "stored_energy_j": float(sum(branch.energy[-1] for branch in branches.values())),
            "max_residual": float(np.max(residual)),
            # 1 when the automatic span stops before the ringing has died away.
            "span_shortened": 1.0 if shortened else 0.0,
        },
        flips=tuple(stage.start for stage in stages[1:] if stage.start < time[-1]),
    )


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
