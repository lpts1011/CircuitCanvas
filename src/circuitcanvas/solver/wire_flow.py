"""Reconstruct deterministic ideal-wire currents for visual animation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import pinv  # type: ignore[import-untyped]

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Battery, Capacitor
from circuitcanvas.domain.wiring import EndpointRef, TerminalRef, Wire

from .results import SimulationResult


@dataclass(frozen=True, slots=True)
class WireFlowResult:
    currents: Mapping[str, float]
    net_residuals: Mapping[str, float]


def _terminal_injections(
    snapshot: CircuitSnapshot, result: SimulationResult, index: int
) -> dict[TerminalRef, float]:
    previous = max(0, index - 1)
    use_midpoint = snapshot.settings.method == "trapezoidal" and index > 0

    def algebraic_value(values: NDArray[np.float64]) -> float:
        if use_midpoint:
            return float(values[index] + values[previous]) / 2.0
        return float(values[index])

    source_current = algebraic_value(result.source_current)
    injections = {
        TerminalRef(snapshot.source.id, "a"): -source_current,
        TerminalRef(snapshot.source.id, "b"): source_current,
    }
    for component in snapshot.components:
        branch_current = result.branches[component.id].current
        current = (
            float(branch_current[index])
            if isinstance(component, Capacitor)
            else algebraic_value(branch_current)
        )
        if isinstance(component, Battery):
            current = -current  # Batteries report current out of the + end.
        injections[TerminalRef(component.id, "a")] = -current
        injections[TerminalRef(component.id, "b")] = current
    return injections


@dataclass(frozen=True, slots=True)
class _WireNet:
    refs: tuple[EndpointRef, ...]
    wire_ids: tuple[str, ...]
    incidence: NDArray[np.float64]
    transfer: NDArray[np.float64]


@lru_cache(maxsize=1)
def _wire_nets(connections: tuple[Wire, ...]) -> tuple[_WireNet, ...]:
    """Prepare the minimum-norm flow map once per wiring, independent of the sample."""
    refs = {endpoint for wire in connections for endpoint in (wire.start, wire.end)}
    parent = {ref: ref for ref in refs}

    def find(ref: EndpointRef) -> EndpointRef:
        if parent[ref] != ref:
            parent[ref] = find(parent[ref])
        return parent[ref]

    def union(left: EndpointRef, right: EndpointRef) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for wire in connections:
        union(wire.start, wire.end)

    grouped_refs: dict[EndpointRef, list[EndpointRef]] = {}
    grouped_wires: dict[EndpointRef, list[Wire]] = {}
    for ref in refs:
        grouped_refs.setdefault(find(ref), []).append(ref)
    for wire in connections:
        grouped_wires.setdefault(find(wire.start), []).append(wire)

    nets = []
    for root in sorted(grouped_refs, key=lambda ref: ref.key):
        group_refs = sorted(grouped_refs[root], key=lambda ref: ref.key)
        wires = grouped_wires[root]
        ref_indices = {ref: row for row, ref in enumerate(group_refs)}
        incidence = np.zeros((len(group_refs), len(wires)), dtype=float)
        for column, wire in enumerate(wires):
            incidence[ref_indices[wire.start], column] = -1.0
            incidence[ref_indices[wire.end], column] = 1.0
        # For incidence @ flow = -q, the pseudoinverse also gives a unique
        # minimum-norm answer when spare wires form a loop.
        nets.append(
            _WireNet(
                tuple(group_refs), tuple(wire.id for wire in wires), incidence, -pinv(incidence)
            )
        )
    return tuple(nets)


def reconstruct_wire_flows(
    snapshot: CircuitSnapshot, result: SimulationResult, time_index: int
) -> WireFlowResult:
    if not snapshot.wires:
        return WireFlowResult(MappingProxyType({}), MappingProxyType({}))
    index = time_index % len(result.time)
    injections = _terminal_injections(snapshot, result, index)
    currents: dict[str, float] = {}
    residuals: dict[str, float] = {}
    for number, net in enumerate(_wire_nets(snapshot.wires), start=1):
        q = np.asarray(
            [injections.get(ref, 0.0) if isinstance(ref, TerminalRef) else 0.0 for ref in net.refs],
            dtype=np.float64,
        )
        flow = net.transfer @ q
        for wire_id, value in zip(net.wire_ids, flow, strict=True):
            currents[wire_id] = float(value)
        residuals[f"net{number}"] = float(np.max(np.abs(net.incidence @ flow + q)))
    return WireFlowResult(MappingProxyType(currents), MappingProxyType(residuals))
