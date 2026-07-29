"""Final (DC steady-state) values: the circuit long after the battery is connected.

Every capacitor has charged, so it is a gap; every inductor current is constant,
so it is a wire. This is the state textbook DC problems ask about.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Battery, Lamp, Resistor

from .mna import MNASystem, assemble
from .timescale import natural_frequencies
from .transient import unpowered_voltages


@dataclass(frozen=True, slots=True)
class Reading:
    """One part's final voltage, current and power, with the signs shown on its card."""

    voltage: float
    current: float

    @property
    def power(self) -> float:
        return self.voltage * self.current


@dataclass(frozen=True, slots=True)
class SteadyState:
    parts: Mapping[str, Reading]
    #: The main battery: current out of its + end, so positive while it gives energy.
    source: Reading


def _settles(system: MNASystem) -> bool:
    """Whether everything dies away (an ideal LC loop rings for ever)."""
    frequencies = natural_frequencies(system)
    if frequencies.size == 0:
        return True
    return bool(np.all(frequencies.real < -1e-9 * float(np.max(np.abs(frequencies)))))


def steady_state(snapshot: CircuitSnapshot, *, check_settles: bool = True) -> SteadyState | None:
    """The final values of a valid circuit, or None when it has no single final state.

    ``check_settles`` may be skipped by callers that already know the circuit
    settles and only change a value.
    """
    # A part whose two ends a wire joins does nothing, but an inductor shorted like
    # that would look like a current that never settles.
    bypassed = {part.id for part in snapshot.components if part.node_a == part.node_b}
    snapshot = replace(
        snapshot, components=tuple(p for p in snapshot.components if p.id not in bypassed)
    )
    system = assemble(snapshot)
    if check_settles and not _settles(system):
        return None
    # x' = 0 leaves G x = b. Side-by-side switches make G singular in their shares of
    # current only; capacitors in series make it singular in a node voltage, which
    # then depends on how they charged rather than on the final circuit.
    left, sizes, right = np.linalg.svd(system.g)
    small = sizes <= 1e-13 * sizes[0]
    nodes = len(system.node_indices)
    if np.any(small) and float(np.max(np.abs(right[small][:, :nodes]), initial=0.0)) > 1e-9:
        return None
    inverse = np.where(small, 0.0, 1.0 / np.where(small, 1.0, sizes))
    state = right.T @ (inverse * (left.T @ system.source_vector))
    if float(np.max(np.abs(system.g @ state - system.source_vector))) > 1e-6 * max(
        1.0, snapshot.source.voltage
    ):
        return None

    known = {
        node: np.array([state[system.node_indices[node]] if node in system.node_indices else 0.0])
        for node in snapshot.nodes
    }
    known.update(unpowered_voltages(snapshot, system, known))
    parts = {name: Reading(0.0, 0.0) for name in bypassed}
    for part in snapshot.components:
        voltage = float(known[part.node_a][0] - known[part.node_b][0])
        if isinstance(part, Resistor | Lamp):
            current = voltage / part.resistance
        elif part.id in system.component_aux_indices:
            current = float(state[system.component_aux_indices[part.id]])
            if isinstance(part, Battery):
                current = -current
        else:
            current = 0.0
        parts[part.id] = Reading(voltage, current)
    source = Reading(snapshot.source.voltage, -float(state[system.source_index]))
    return SteadyState(parts, source)
