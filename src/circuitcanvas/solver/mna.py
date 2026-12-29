"""Linear Modified Nodal Analysis matrix assembly."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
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

from .validation import Networks, conducting_networks

FloatArray = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class MNASystem:
    g: FloatArray
    c: FloatArray
    source_vector: FloatArray
    node_indices: dict[str, int]
    source_index: int
    component_aux_indices: dict[str, int]
    unknowns: tuple[str, ...]
    #: How many independent modes the circuit has: one for each capacitor voltage and
    #: inductor current that the rest of the circuit does not already fix. None when the
    #: matrices did not come from a circuit.
    modes: int | None = None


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


def stored_vector(
    snapshot: CircuitSnapshot, system: MNASystem, stored: Mapping[str, float]
) -> FloatArray:
    """``C x`` for given capacitor voltages and inductor currents: their charge and flux."""
    vector = np.zeros(system.g.shape[0], dtype=float)
    for component in snapshot.components:
        amount = stored.get(component.id, 0.0)
        if isinstance(component, Capacitor):
            for node, sign in ((component.node_a, 1.0), (component.node_b, -1.0)):
                if node in system.node_indices:
                    vector[system.node_indices[node]] += sign * component.capacitance * amount
        elif isinstance(component, Inductor) and component.id in system.component_aux_indices:
            vector[system.component_aux_indices[component.id]] -= component.inductance * amount
    return vector


def _joins(parts: list[tuple[str, str]]) -> int:
    """How many of the parts join two nodes that the ones before them had not joined."""
    networks = Networks()
    joins = 0
    for node_a, node_b in parts:
        if networks.find(node_a) != networks.find(node_b):
            networks.union(node_a, node_b)
            joins += 1
    return joins


def _count_modes(snapshot: CircuitSnapshot, parts: list[Component]) -> int:
    sources = [snapshot.source.endpoints, *(p.endpoints for p in parts if is_source_like(p))]
    capacitors = [part.endpoints for part in parts if isinstance(part, Capacitor)]
    inductors = [part.endpoints for part in parts if isinstance(part, Inductor)]
    others = [snapshot.source.endpoints]
    others += [part.endpoints for part in parts if not isinstance(part, Inductor)]
    # A capacitor that closes a loop of capacitors and batteries has its voltage set by
    # the others; an inductor that is the only way on has its current set by the others.
    free_capacitors = _joins(sources + capacitors) - _joins(sources)
    forced_inductors = _joins(others + inductors) - _joins(others)
    return free_capacitors + len(inductors) - forced_inductors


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


def assemble(
    snapshot: CircuitSnapshot, *, isolated: bool = False, allow_sparse: bool = False
) -> MNASystem:
    """The equations of a circuit whose switches stay put.

    ``isolated`` also takes in parts cut off from the main battery. Once a switch has
    flipped, a charged capacitor there can still drive a current of its own.
    """
    ground = snapshot.source.node_b
    # Only nodes that parts conduct to the battery carry an equation. A spare ring
    # of wire joined to nothing, or a branch reached only through a voltmeter or an
    # open switch, has nothing to fix its voltage, and keeping it would make the
    # whole system singular. Those voltages are filled in after the solve
    # (see ``unpowered_voltages``).
    networks = conducting_networks(snapshot)
    powered = networks.find(snapshot.source.node_a)
    used = {snapshot.source.node_a, snapshot.source.node_b}
    for component in snapshot.components:
        if stamps(component):
            used.update((component.node_a, component.node_b))
    #: The point each network measures its voltages from.
    references = {powered: ground}
    if isolated:
        for node in sorted(used):
            references.setdefault(networks.find(node), node)
    node_names = sorted(
        node
        for node in snapshot.nodes
        if node in used
        and networks.find(node) in references
        and node != references[networks.find(node)]
    )
    node_indices = {node: index for index, node in enumerate(node_names)}
    parts = [
        component
        for component in snapshot.components
        if stamps(component) and networks.find(component.node_a) in references
    ]
    branch_parts = [component for component in parts if has_branch_current(component)]
    source_index = len(node_names)
    size = len(node_names) + 1 + len(branch_parts)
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
        tuple(node_names)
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
        _count_modes(snapshot, parts),
    )
