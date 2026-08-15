"""A run split at the moments its switches flip: between them the circuit is fixed."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .circuit import CircuitSnapshot
from .components import Switch


@dataclass(frozen=True, slots=True)
class Phase:
    #: When it begins; the first phase begins as the battery is connected.
    start: float
    #: The circuit during this phase, its switches simply open or closed.
    snapshot: CircuitSnapshot
    #: The switches that flipped to begin it.
    flipped: tuple[str, ...] = ()

    @property
    def cause(self) -> str:
        """What began this phase, such as "S1 opens" ("" for the first one)."""
        closed = {
            part.id: part.closed for part in self.snapshot.components if isinstance(part, Switch)
        }
        return " and ".join(
            f"{name} {'closes' if closed[name] else 'opens'}" for name in self.flipped
        )


def flip_times(snapshot: CircuitSnapshot) -> tuple[float, ...]:
    """Every moment at which some switch flips, in order."""
    times: list[float] = []
    for moment in sorted(
        part.flips_at
        for part in snapshot.components
        if isinstance(part, Switch) and part.flips_at is not None
    ):
        if not times or not math.isclose(moment, times[-1], rel_tol=1e-9):
            times.append(moment)
    return tuple(times)


def _set_at(snapshot: CircuitSnapshot, moment: float) -> CircuitSnapshot:
    """The circuit with every switch as it is at ``moment``, and no flips to come."""
    return replace(
        snapshot,
        components=tuple(
            replace(part, closed=part.closed_at(moment), flips_at=None)
            if isinstance(part, Switch)
            else part
            for part in snapshot.components
        ),
    )


def phase_at(snapshot: CircuitSnapshot, moment: float) -> CircuitSnapshot:
    """The circuit at one moment. At the very moment of a flip it is still the old one."""
    return _set_at(snapshot, moment) if flip_times(snapshot) else snapshot


def phases(snapshot: CircuitSnapshot) -> tuple[Phase, ...]:
    """The run as a list of circuits that each stay the same; just one without flips."""
    times = flip_times(snapshot)
    if not times:
        return (Phase(0.0, snapshot),)
    found = [Phase(0.0, _set_at(snapshot, 0.0))]
    for moment in times:
        flipped = tuple(
            part.id
            for part in snapshot.components
            if isinstance(part, Switch)
            and part.flips_at is not None
            and math.isclose(part.flips_at, moment, rel_tol=1e-9)
        )
        found.append(Phase(moment, _set_at(snapshot, moment * (1.0 + 1e-8)), flipped))
    return tuple(found)
