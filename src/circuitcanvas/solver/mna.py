"""Linear Modified Nodal Analysis matrix assembly."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csc_matrix  # type: ignore[import-untyped]

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Capacitor,
    Component,
    Inductor,
    Lamp,
    Resistor,
    is_source_like,
    source_voltage,
)

from .validation import Networks

FloatArray = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class MNASystem:
    g: FloatArray | csc_matrix
    c: FloatArray | csc_matrix
    source_vector: FloatArray
    node_indices: dict[str, int]
    source_index: int
    component_aux_indices: dict[str, int]
    unknowns: tuple[str, ...]


def _stamp_pair(matrix: FloatArray, indices: dict[str, int], a: str, b: str, value: float) -> None:
    ia = indices.get(a)
    ib = indices.get(b)
    if ia is not None:
        matrix[ia, ia] += value
    if ib is not None:
        matrix[ib, ib] += value
    if ia is not None and ib is not None:
        matrix[ia, ib] -= value
        matrix[ib, ia] -= value


def _stamp_incidence(
    matrix: FloatArray, indices: dict[str, int], a: str, b: str, auxiliary: int
) -> None:
    ia = indices.get(a)
    ib = indices.get(b)
    if ia is not None:
        matrix[ia, auxiliary] += 1.0
        matrix[auxiliary, ia] += 1.0
    if ib is not None:
        matrix[ib, auxiliary] -= 1.0
        matrix[auxiliary, ib] -= 1.0


def stamps(component: Component) -> bool:
    """Whether a part puts anything into the equations.

    A voltmeter and an open switch carry no current. So does an ammeter or closed
    switch whose two ends a wire already joins: it is bypassed, and as a 0 V source
    between one node and itself it would make the system singular.
    """
    if isinstance(component, Resistor | Lamp | Capacitor | Inductor):
        return True
    return is_source_like(component) and component.node_a != component.node_b


def has_branch_current(component: Component) -> bool:
    """Parts whose current is an unknown of its own: inductors and source-like parts."""
    return isinstance(component, Inductor) or (stamps(component) and is_source_like(component))


SPARSE_THRESHOLD = 256


def _compressed(entries: dict[tuple[int, int], float], size: int) -> Any:
    locations = list(entries)
    matrix = csc_matrix(
        (list(entries.values()), ([r for r, _ in locations], [c for _, c in locations])),
        shape=(size, size),
        dtype=float,
    )
    matrix.eliminate_zeros()
    return matrix


@lru_cache(maxsize=16)
def _layout(
    nodes: tuple[str, ...],
    positive: str,
    ground: str,
    edges: tuple[tuple[str, str, bool, bool], ...],
) -> tuple[dict[str, int], tuple[int, ...], tuple[int, ...]]:
    """A circuit's numerical values can change without changing its MNA indices."""
    networks = Networks()
    networks.union(positive, ground)
    used = {positive, ground}
    for a, b, active, _ in edges:
        if active:
            networks.union(a, b)
            used.update((a, b))
    powered = networks.find(positive)
    names = sorted(
        node for node in nodes if node != ground and node in used and networks.find(node) == powered
    )
    parts = tuple(
        i for i, (a, _, active, _) in enumerate(edges) if active and networks.find(a) == powered
    )
    return {node: i for i, node in enumerate(names)}, parts, tuple(i for i in parts if edges[i][3])


def assemble(snapshot: CircuitSnapshot, *, allow_sparse: bool = False) -> MNASystem:
    edges = tuple(
        (p.node_a, p.node_b, stamps(p), has_branch_current(p)) for p in snapshot.components
    )
    indices, active, aux = _layout(
        snapshot.nodes, snapshot.source.node_a, snapshot.source.node_b, edges
    )
    node_indices = indices.copy()
    parts = (snapshot.components[i] for i in active)
    branch_parts = (snapshot.components[i] for i in aux)
    source_index = len(node_indices)
    size = source_index + 1 + len(aux)
    sparse = allow_sparse and size >= SPARSE_THRESHOLD
    g: Any = defaultdict(float) if sparse else np.zeros((size, size), dtype=float)
    c: Any = defaultdict(float) if sparse else np.zeros_like(g)
    source_vector = np.zeros(size, dtype=float)
    component_aux_indices: dict[str, int] = {}

    _stamp_incidence(
        g,
        node_indices,
        snapshot.source.node_a,
        snapshot.source.node_b,
        source_index,
    )
    source_vector[source_index] = snapshot.source.voltage

    next_aux = source_index + 1
    for component in parts:
        if isinstance(component, Resistor | Lamp):
            _stamp_pair(
                g,
                node_indices,
                component.node_a,
                component.node_b,
                1.0 / component.resistance,
            )
        elif isinstance(component, Capacitor):
            _stamp_pair(
                c,
                node_indices,
                component.node_a,
                component.node_b,
                component.capacitance,
            )
        elif isinstance(component, Inductor):
            _stamp_incidence(g, node_indices, component.node_a, component.node_b, next_aux)
            c[next_aux, next_aux] -= component.inductance
            component_aux_indices[component.id] = next_aux
            next_aux += 1
        else:
            # Battery, ammeter or closed switch: V(a) − V(b) = its voltage (0 V for
            # the wire-like parts), with its current as an extra unknown.
            _stamp_incidence(g, node_indices, component.node_a, component.node_b, next_aux)
            source_vector[next_aux] = source_voltage(component)
            component_aux_indices[component.id] = next_aux
            next_aux += 1

    unknowns = (
        tuple(node_indices)
        + (f"I({snapshot.source.id})",)
        + tuple(f"I({component.id})" for component in branch_parts)
    )
    if sparse:
        g, c = _compressed(g, size), _compressed(c, size)
    return MNASystem(
        g,
        c,
        source_vector,
        node_indices,
        source_index,
        component_aux_indices,
        unknowns,
    )
