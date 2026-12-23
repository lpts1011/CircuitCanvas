"""Final (DC steady-state) values: the circuit long after the battery is connected.

Every capacitor has charged, so it is a gap; every inductor current is constant,
so it is a wire. This is the state textbook DC problems ask about.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

import numpy as np

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Battery, Inductor, Lamp, Resistor

from .mna import MNASystem, assemble, stored_vector
from .timescale import how_it_ends, slowest_decay
from .transient import undecided_currents, unpowered_voltages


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


def _hold(system: MNASystem, undecided: np.ndarray | None, stored: np.ndarray) -> np.ndarray | None:
    """The end state of a circuit in which some charge or flux has nowhere to go.

    Capacitors in series keep what they gathered while charging, and a capacitor cut
    off keeps its voltage, so the end depends on the start and ``G x = b`` does not fix
    it. One backward-Euler step much longer than every time constant lands there, short
    by an amount that shrinks as one over its length; two lengths remove that too.
    """
    slowest = slowest_decay(system)
    if slowest is None:
        return None
    found = []
    for length in (1e6 * slowest, 4e6 * slowest):
        matrix = system.g + system.c / length
        if undecided is not None:
            matrix = matrix + undecided @ undecided.T
        try:
            found.append(np.linalg.solve(matrix, system.source_vector + stored / length))
        except np.linalg.LinAlgError:
            return None
    near, far = found
    # A current that grows for ever (a battery straight across an inductor) never ends.
    if float(np.max(np.abs(far - near))) > 1e-4 * max(1.0, float(np.max(np.abs(near)))):
        return None
    return np.asarray((4.0 * far - near) / 3.0, dtype=float)


def steady_state(
    snapshot: CircuitSnapshot,
    *,
    check_settles: bool = True,
    stored: Mapping[str, float] | None = None,
) -> SteadyState | None:
    """The final values of a valid circuit, or None when it has no single final state.

    ``stored`` gives the capacitor voltages and inductor currents it starts from after a
    switch has flipped; without it everything starts from zero, as when the battery is
    connected. ``check_settles`` may be skipped by callers that already know the circuit
    settles and only change a value.
    """
    # A part whose two ends a wire joins does nothing, but an inductor shorted like
    # that would look like a current that never settles.
    bypassed = {
        part.id: (stored or {}).get(part.id, 0.0) if isinstance(part, Inductor) else 0.0
        for part in snapshot.components
        if part.node_a == part.node_b
    }
    snapshot = replace(
        snapshot, components=tuple(p for p in snapshot.components if p.id not in bypassed)
    )
    system = assemble(snapshot, isolated=stored is not None)
    ending = how_it_ends(system) if check_settles else "settles"
    if ending == "rings":
        return None
    state = None if ending == "holds" else _balance(system, snapshot.source.voltage)
    if state is None:
        state = _hold(
            system,
            undecided_currents(snapshot, system),
            stored_vector(snapshot, system, stored or {}),
        )
    if state is None:
        return None

    known = {
        node: np.array([state[system.node_indices[node]] if node in system.node_indices else 0.0])
        for node in snapshot.nodes
    }
    known.update(unpowered_voltages(snapshot, known))
    parts = {name: Reading(0.0, current) for name, current in bypassed.items()}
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


def _balance(system: MNASystem, scale: float) -> np.ndarray | None:
    """The solution of ``G x = b``, which is where x stops changing, if it is the only one.

    Side-by-side switches make G singular in their shares of current only; capacitors in
    series make it singular in a node voltage, which G then does not settle.
    """
    left, sizes, right = np.linalg.svd(system.g)
    small = sizes <= 1e-13 * sizes[0]
    nodes = len(system.node_indices)
    if np.any(small) and float(np.max(np.abs(right[small][:, :nodes]), initial=0.0)) > 1e-9:
        return None
    inverse = np.where(small, 0.0, 1.0 / np.where(small, 1.0, sizes))
    state = right.T @ (inverse * (left.T @ system.source_vector))
    if float(np.max(np.abs(system.g @ state - system.source_vector))) > 1e-6 * max(1.0, scale):
        return None
    return np.asarray(state, dtype=float)
