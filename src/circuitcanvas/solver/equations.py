"""Human-readable Kirchhoff equations generated from solved circuit topology."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import numpy as np

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Capacitor,
    Inductor,
    Lamp,
    Resistor,
    Switch,
    Voltmeter,
    conducts,
)
from circuitcanvas.formatting import format_si

from .mna import assemble
from .results import SimulationResult


@dataclass(frozen=True, slots=True)
class EquationLine:
    id: str
    kind: Literal["kcl", "kvl", "law"]
    symbolic: str
    substituted: str
    result: str
    residual: float
    component_ids: tuple[str, ...]
    node_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EquationReport:
    kcl: tuple[EquationLine, ...]
    kvl: tuple[EquationLine, ...]
    laws: tuple[EquationLine, ...]
    differential_text: str
    descriptor_text: str


@dataclass(frozen=True, slots=True)
class _Edge:
    id: str
    node_a: str
    node_b: str
    voltage: float
    current: float
    #: False for a voltmeter or open switch: it belongs in loops, but no current
    #: law needs a term that is always zero.
    conducts: bool = True
    #: True for an extra battery, whose current is counted out of its + end (a),
    #: so in a current law it enters node a rather than leaving it.
    out_of_a: bool = False


def _signed_expression(terms: list[tuple[int, str]]) -> str:
    pieces: list[str] = []
    for index, (sign, name) in enumerate(terms):
        if index == 0:
            pieces.append(name if sign > 0 else f"-{name}")
        else:
            pieces.append((" + " if sign > 0 else " - ") + name)
    return "".join(pieces) if pieces else "0"


def _numeric_expression(terms: list[tuple[int, float]], unit: str) -> str:
    signed_values = [
        (1 if sign * value >= 0.0 else -1, format_si(abs(value), unit)) for sign, value in terms
    ]
    return _signed_expression(signed_values)


def _edges(snapshot: CircuitSnapshot, result: SimulationResult, index: int) -> list[_Edge]:
    previous = max(0, index - 1)
    use_midpoint = snapshot.settings.method == "trapezoidal" and index > 0

    def algebraic_value(values: np.ndarray) -> float:
        if use_midpoint:
            return float(values[index] + values[previous]) / 2.0
        return float(values[index])

    source_voltage = algebraic_value(
        result.node_voltages[snapshot.source.node_a]
    ) - algebraic_value(result.node_voltages[snapshot.source.node_b])
    edges = [
        _Edge(
            snapshot.source.id,
            snapshot.source.node_a,
            snapshot.source.node_b,
            source_voltage,
            algebraic_value(result.source_current),
        )
    ]
    for component in snapshot.components:
        branch = result.branches[component.id]
        current = (
            float(branch.current[index])
            if isinstance(component, Capacitor)
            else algebraic_value(branch.current)
        )
        edges.append(
            _Edge(
                component.id,
                component.node_a,
                component.node_b,
                algebraic_value(branch.voltage),
                current,
                conducts(component),
                isinstance(component, Battery),
            )
        )
    return edges


@lru_cache(maxsize=16)
def _incidence(
    nodes: tuple[str, ...], ground: str, topology: tuple[tuple[str, str, bool, bool], ...]
) -> tuple[tuple[str, tuple[tuple[int, int], ...]], ...]:
    rows: dict[str, list[tuple[int, int]]] = {}
    for i, (a, b, conducting, outward) in enumerate(topology):
        if conducting:
            sign = -1 if outward else 1
            rows.setdefault(a, []).append((sign, i))
            if b != a:
                rows.setdefault(b, []).append((-sign, i))
    return tuple((node, tuple(rows[node])) for node in nodes if node != ground and node in rows)


def _kcl_lines(snapshot: CircuitSnapshot, edges: list[_Edge]) -> tuple[EquationLine, ...]:
    lines: list[EquationLine] = []
    topology = tuple((e.node_a, e.node_b, e.conducts, e.out_of_a) for e in edges)
    rows = _incidence(snapshot.nodes, snapshot.source.node_b, topology)
    for number, (node, indices) in enumerate(rows, start=1):
        signed_edges = [(sign, edges[i]) for sign, i in indices]
        residual = sum(sign * edge.current for sign, edge in signed_edges)
        terms = [(sign, f"I_{edge.id}") for sign, edge in signed_edges]
        values = [(sign, edge.current) for sign, edge in signed_edges]
        lines.append(
            EquationLine(
                f"KCL{number}",
                "kcl",
                f"{_signed_expression(terms)} = 0",
                f"{_numeric_expression(values, 'A')} = 0",
                f"residual = {residual:.3g} A",
                residual,
                tuple(edge.id for _, edge in signed_edges),
                (node,),
            )
        )
    return tuple(lines)


def _tree_path(
    adjacency: dict[str, list[tuple[str, int]]], start: str, goal: str
) -> list[tuple[int, str, str]]:
    queue = deque([start])
    previous: dict[str, tuple[str, int] | None] = {start: None}
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for neighbor, edge_index in adjacency.get(node, []):
            if neighbor not in previous:
                previous[neighbor] = (node, edge_index)
                queue.append(neighbor)
    if goal not in previous:
        return []
    path: list[tuple[int, str, str]] = []
    current = goal
    while current != start:
        entry = previous[current]
        assert entry is not None
        parent, edge_index = entry
        path.append((edge_index, parent, current))
        current = parent
    path.reverse()
    return path


@lru_cache(maxsize=16)
def _cycle_edges(edges: tuple[tuple[str, str], ...]) -> list[list[tuple[int, int]]]:
    parent: dict[str, str] = {}
    adjacency: dict[str, list[tuple[str, int]]] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        if parent[node] != node:
            parent[node] = find(parent[node])
        return parent[node]

    cycles: list[list[tuple[int, int]]] = []
    for index, edge in enumerate(edges):
        root_a = find(edge[0])
        root_b = find(edge[1])
        if root_a != root_b:
            parent[root_b] = root_a
            adjacency.setdefault(edge[0], []).append((edge[1], index))
            adjacency.setdefault(edge[1], []).append((edge[0], index))
            continue
        cycle: list[tuple[int, int]] = [(index, 1)]
        for tree_index, path_from, path_to in _tree_path(adjacency, edge[1], edge[0]):
            tree_edge = edges[tree_index]
            sign = 1 if (tree_edge[0], tree_edge[1]) == (path_from, path_to) else -1
            cycle.append((tree_index, sign))
        cycles.append(cycle)
    return cycles


def _kvl_lines(edges: list[_Edge]) -> tuple[EquationLine, ...]:
    lines: list[EquationLine] = []
    for number, cycle in enumerate(
        _cycle_edges(tuple((e.node_a, e.node_b) for e in edges)), start=1
    ):
        residual = sum(sign * edges[index].voltage for index, sign in cycle)
        terms = [(sign, f"V_{edges[index].id}") for index, sign in cycle]
        values = [(sign, edges[index].voltage) for index, sign in cycle]
        component_ids = tuple(edges[index].id for index, _ in cycle)
        node_ids = tuple(
            dict.fromkeys(
                node for index, _ in cycle for node in (edges[index].node_a, edges[index].node_b)
            )
        )
        lines.append(
            EquationLine(
                f"KVL{number}",
                "kvl",
                f"{_signed_expression(terms)} = 0",
                f"{_numeric_expression(values, 'V')} = 0",
                f"residual = {residual:.3g} V",
                residual,
                component_ids,
                node_ids,
            )
        )
    return tuple(lines)


def _law_lines(
    snapshot: CircuitSnapshot, result: SimulationResult, index: int
) -> tuple[EquationLine, ...]:
    lines: list[EquationLine] = []
    end = max(index, 1)
    dt = float(result.time[end] - result.time[end - 1])
    previous = max(0, index - 1)
    for component in snapshot.components:
        branch = result.branches[component.id]
        voltage = float(branch.voltage[index])
        current = float(branch.current[index])
        if isinstance(component, Resistor | Lamp):
            symbolic = f"V_{component.id} = {component.id}·I_{component.id}"
            residual = voltage - component.resistance * current
            substituted = (
                f"{format_si(voltage, 'V')} = {format_si(component.resistance, 'Ω')} · "
                f"{format_si(current, 'A')}"
            )
        elif isinstance(component, Battery):
            emf = component.voltage if index > 0 else 0.0
            symbolic = f"V_{component.id} = E_{component.id}"
            residual = voltage - emf
            substituted = f"{format_si(voltage, 'V')} = {format_si(emf, 'V')}"
        elif isinstance(component, Ammeter) or (isinstance(component, Switch) and component.closed):
            symbolic = f"V_{component.id} = 0"
            residual = voltage if component.node_a != component.node_b else 0.0
            substituted = f"{format_si(voltage, 'V')} = 0"
        elif isinstance(component, Voltmeter | Switch):
            symbolic = f"I_{component.id} = 0"
            residual = current
            substituted = f"{format_si(current, 'A')} = 0"
        elif isinstance(component, Capacitor):
            symbolic = f"I_{component.id} = {component.id}·dv_{component.id}/dt"
            derivative = float(branch.voltage[index] - branch.voltage[previous]) / dt
            residual = current - component.capacitance * derivative
            substituted = (
                f"{format_si(current, 'A')} = {format_si(component.capacitance, 'F')} · "
                f"{format_si(derivative, 'V/s')}"
            )
        else:
            symbolic = f"V_{component.id} = {component.id}·di_{component.id}/dt"
            derivative = float(branch.current[index] - branch.current[previous]) / dt
            effective_voltage = voltage
            if snapshot.settings.method == "trapezoidal" and index > 0:
                effective_voltage = float(branch.voltage[index] + branch.voltage[previous]) / 2.0
            residual = effective_voltage - component.inductance * derivative
            substituted = (
                f"{format_si(effective_voltage, 'V')} = {format_si(component.inductance, 'H')} · "
                f"{format_si(derivative, 'A/s')}"
            )
        lines.append(
            EquationLine(
                f"LAW-{component.id}",
                "law",
                symbolic,
                substituted,
                f"residual = {residual:.3g}",
                residual,
                (component.id,),
                component.endpoints,
            )
        )
    return tuple(lines)


def _differential_text(snapshot: CircuitSnapshot) -> str:
    lines: list[str] = []
    for component in snapshot.components:
        if isinstance(component, Resistor):
            lines.append(f"v_{component.id}(t) = {component.id}·i_{component.id}(t)")
        elif isinstance(component, Capacitor):
            lines.append(f"i_{component.id}(t) = {component.id}·dv_{component.id}/dt")
        elif isinstance(component, Inductor):
            lines.append(f"v_{component.id}(t) = {component.id}·di_{component.id}/dt")
        elif isinstance(component, Lamp):
            lines.append(f"v_{component.id}(t) = {component.id}·i_{component.id}(t)")
        elif isinstance(component, Battery):
            lines.append(f"v_{component.id}(t) = E_{component.id} for t > 0")
        elif isinstance(component, Ammeter) or (isinstance(component, Switch) and component.closed):
            lines.append(f"v_{component.id}(t) = 0")
        elif isinstance(component, Voltmeter | Switch):
            lines.append(f"i_{component.id}(t) = 0")
    return "\n".join(lines)


def _descriptor_text(snapshot: CircuitSnapshot) -> str:
    system = assemble(snapshot)
    return "\n".join(
        (
            "Differential-algebraic MNA system",
            "C x_dot(t) + G x(t) = b(t)",
            f"x = {system.unknowns}",
            "C = " + np.array2string(system.c, precision=5, suppress_small=True),
            "G = " + np.array2string(system.g, precision=5, suppress_small=True),
            "b = " + np.array2string(system.source_vector, precision=5, suppress_small=True),
        )
    )


@lru_cache(maxsize=1)
def _system_text(snapshot: CircuitSnapshot) -> tuple[str, str]:
    """The component equations and MNA matrices stay fixed during playback."""
    return _differential_text(snapshot), _descriptor_text(snapshot)


def build_equation_report(
    snapshot: CircuitSnapshot, result: SimulationResult, time_index: int
) -> EquationReport:
    index = time_index % len(result.time)
    edges = _edges(snapshot, result, index)
    return EquationReport(
        _kcl_lines(snapshot, edges),
        _kvl_lines(edges),
        _law_lines(snapshot, result, index),
        *_system_text(snapshot),
    )
