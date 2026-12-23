"""Combine capacitors, and inductors, that act as one, and remember how.

Two parts are in series when the same current must go through both, whatever lies
between them: ``C1 + R + C2`` counts. In terms of the circuit's graph, removing either
one leaves the other on no loop. They are in parallel when they join the same points.
Only right for parts that start out empty, as when the battery is connected.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import combinations

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Ammeter,
    Capacitor,
    Component,
    Inductor,
    Switch,
    conducts,
    replace_value,
)
from circuitcanvas.solver.validation import Networks

type Storage = Capacitor | Inductor


@dataclass(frozen=True, slots=True)
class Combined:
    #: The single part that stands in for the others, named C_a, C_b, … or L_a, ….
    whole: Storage
    how: str  # "series" or "parallel"
    parts: tuple[Storage, ...]


def _wires(snapshot: CircuitSnapshot) -> Networks:
    """Points joined by parts that are plain wires: ammeters and closed switches."""
    joined = Networks()
    for part in snapshot.components:
        if isinstance(part, Ammeter) or (isinstance(part, Switch) and part.closed):
            joined.union(part.node_a, part.node_b)
    return joined


def _in_parallel(snapshot: CircuitSnapshot, kind: type[Storage]) -> tuple[Storage, ...]:
    joined = _wires(snapshot)
    groups: dict[frozenset[str], list[Storage]] = defaultdict(list)
    for part in snapshot.components:
        if isinstance(part, kind):
            groups[frozenset((joined.find(part.node_a), joined.find(part.node_b)))].append(part)
    return next(
        (tuple(group) for ends, group in groups.items() if len(group) > 1 and len(ends) == 2), ()
    )


def _on_a_loop(snapshot: CircuitSnapshot, part: Component, without: tuple[str, ...] = ()) -> bool:
    """Whether current can leave one end of a part and come back to the other."""
    rest = Networks()
    rest.union(snapshot.source.node_a, snapshot.source.node_b)
    for other in snapshot.components:
        if other.id != part.id and other.id not in without and conducts(other):
            rest.union(other.node_a, other.node_b)
    return rest.find(part.node_a) == rest.find(part.node_b)


def _in_series(snapshot: CircuitSnapshot, kind: type[Storage]) -> tuple[Storage, ...]:
    live = [
        part
        for part in snapshot.components
        if isinstance(part, kind) and part.node_a != part.node_b and _on_a_loop(snapshot, part)
    ]
    for first, second in combinations(live, 2):
        if not _on_a_loop(snapshot, second, without=(first.id,)):
            return tuple(
                part
                for part in live
                if part is first or not _on_a_loop(snapshot, part, without=(first.id,))
            )
    return ()


def _merge(
    snapshot: CircuitSnapshot, parts: tuple[Storage, ...], how: str, name: str
) -> tuple[CircuitSnapshot, Combined] | None:
    """One part in the place of the first; the others go (parallel) or become wire (series)."""
    add_up = (how == "parallel") == isinstance(parts[0], Capacitor)
    value = sum(part.value for part in parts) if add_up else 1.0 / sum(1.0 / p.value for p in parts)
    whole = replace(replace_value(parts[0], value), id=name)
    assert isinstance(whole, Capacitor | Inductor)
    gone = {part.id for part in parts[1:]}
    joined = Networks()
    ends = snapshot.source.endpoints
    for end in ends:
        joined.find(end)
    if how == "series":
        for part in parts[1:]:
            # The battery's own two points keep their names.
            a, b = joined.find(part.node_a), joined.find(part.node_b)
            joined.union(*((b, a) if b in ends else (a, b)))
    if joined.find(ends[0]) == joined.find(ends[1]):
        return None
    components = tuple(
        moved.with_endpoints(joined.find(moved.node_a), joined.find(moved.node_b))
        for moved in (
            whole if part.id == parts[0].id else part
            for part in snapshot.components
            if part.id not in gone
        )
    )
    merged = replace(
        snapshot,
        components=components,
        nodes=tuple(sorted({joined.find(node) for node in snapshot.nodes})),
        wires=(),
        junctions=(),
    )
    return merged, Combined(whole, how, parts)


def combine_storage(snapshot: CircuitSnapshot) -> tuple[CircuitSnapshot, tuple[Combined, ...]]:
    """The same circuit with as few capacitors and inductors as possible, and the steps."""
    made: list[Combined] = []
    counts = {"C": 0, "L": 0}
    while True:
        for kind, letter in ((Capacitor, "C"), (Inductor, "L")):
            how, parts = "parallel", _in_parallel(snapshot, kind)
            if not parts:
                how, parts = "series", _in_series(snapshot, kind)
            if not parts:
                continue
            name = f"{letter}_{chr(ord('a') + counts[letter] % 26)}{counts[letter] // 26 or ''}"
            merged = _merge(snapshot, parts, how, name)
            if merged is None:
                return snapshot, tuple(made)
            counts[letter] += 1
            snapshot = merged[0]
            made.append(merged[1])
            break
        else:
            return snapshot, tuple(made)
