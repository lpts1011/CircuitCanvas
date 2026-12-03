"""Fast, actionable validation before numerical simulation."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Battery, Component, conducts, is_source_like
from circuitcanvas.domain.wiring import JunctionRef, TerminalRef


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    message: str
    component_ids: tuple[str, ...] = ()
    severity: str = "error"


def validate(snapshot: CircuitSnapshot) -> tuple[Diagnostic, ...]:
    if snapshot.wires:
        if snapshot.source.node_a == snapshot.source.node_b:
            return (
                Diagnostic(
                    "source-short",
                    "An ideal wire directly shorts the battery terminals.",
                    (snapshot.source.id,),
                ),
            )
        connected_terminals = {
            endpoint
            for wire in snapshot.wires
            for endpoint in (wire.start, wire.end)
            if isinstance(endpoint, TerminalRef)
        }
        dangling_components = tuple(
            component.id
            for component in snapshot.components
            if TerminalRef(component.id, "a") not in connected_terminals
            or TerminalRef(component.id, "b") not in connected_terminals
        )
        if dangling_components:
            return (
                Diagnostic(
                    "dangling-terminal",
                    "A component terminal is not connected. Draw a wire from each orange terminal.",
                    dangling_components,
                ),
            )
        junction_degree: dict[str, int] = {}
        for wire in snapshot.wires:
            for endpoint in (wire.start, wire.end):
                if isinstance(endpoint, JunctionRef):
                    junction_degree[endpoint.junction_id] = (
                        junction_degree.get(endpoint.junction_id, 0) + 1
                    )
        dangling_junctions = tuple(
            junction_id for junction_id, degree in junction_degree.items() if degree < 2
        )
        if dangling_junctions:
            return (
                Diagnostic(
                    "dangling-wire",
                    "A wire ends at an unconnected junction.",
                ),
            )
    else:
        # Every wire was deleted: a component added since then has terminals of its
        # own ("loose_…" nodes) that nothing touches. Say that, not "the loop is open".
        unwired = tuple(
            component.id
            for component in snapshot.components
            if component.node_a.startswith("loose_") or component.node_b.startswith("loose_")
        )
        if unwired:
            return (
                Diagnostic(
                    "dangling-terminal",
                    "A component terminal is not connected. Draw a wire from each orange terminal.",
                    unwired,
                ),
            )
    if not snapshot.components:
        return (
            Diagnostic(
                "open-circuit",
                "The loop is open. Drop a component onto the highlighted opening.",
            ),
        )

    shorted = _source_loop(snapshot)
    if shorted is not None:
        return (shorted,)

    reachable = _reachable(snapshot, snapshot.components)
    if snapshot.source.node_b not in reachable and not blocking_parts(snapshot):
        return (
            Diagnostic(
                "open-circuit",
                "No complete component path connects the battery terminals.",
                tuple(component.id for component in snapshot.components),
            ),
        )

    # A loop held open by a switch or voltmeter still solves (no current flows), so
    # what hangs off the battery's − end through parts that conduct is not floating.
    grounded = reachable | _reachable(snapshot, snapshot.components, start=snapshot.source.node_b)
    floating = tuple(
        component.id
        for component in snapshot.components
        if component.node_a not in grounded and component.node_b not in grounded
    )
    if floating:
        return (
            Diagnostic(
                "floating-subcircuit",
                "A disconnected component group is floating and cannot be simulated.",
                floating,
            ),
        )
    return ()


def blocking_parts(snapshot: CircuitSnapshot) -> tuple[str, ...]:
    """The voltmeters and open switches that are all that keeps the loop open.

    Empty when the loop is closed, or when it would be open even if they let
    current through. The circuit still solves either way: nothing flows.
    """
    blockers = tuple(component.id for component in snapshot.components if not conducts(component))
    if not blockers or snapshot.source.node_b in _reachable(snapshot, snapshot.components):
        return ()
    if snapshot.source.node_b not in _reachable(snapshot, snapshot.components, everything=True):
        return ()
    return blockers


def _reachable(
    snapshot: CircuitSnapshot,
    components: tuple[Component, ...],
    everything: bool = False,
    start: str | None = None,
) -> set[str]:
    """Nodes reached from the battery's + end (or ``start``) through parts that conduct.

    With ``everything`` voltmeters and open switches count too, to tell whether
    one of them is all that keeps the loop open.
    """
    adjacency: dict[str, set[str]] = defaultdict(set)
    for component in components:
        if everything or conducts(component):
            adjacency[component.node_a].add(component.node_b)
            adjacency[component.node_b].add(component.node_a)
    reachable: set[str] = set()
    queue = deque([snapshot.source.node_a if start is None else start])
    while queue:
        node = queue.popleft()
        if node in reachable:
            continue
        reachable.add(node)
        queue.extend(adjacency[node] - reachable)
    return reachable


def _source_loop(snapshot: CircuitSnapshot) -> Diagnostic | None:
    """A loop made only of batteries, ammeters and closed switches.

    Such a loop has no resistance in it: around a battery it is a short circuit,
    and even without one the current around it is not fixed by anything. Either
    way the ideal equations have no single answer.
    """
    parent: dict[str, str] = {}
    tree: dict[str, list[tuple[str, str]]] = defaultdict(list)

    def find(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    edges: list[tuple[str, str, str]] = [
        (snapshot.source.id, snapshot.source.node_a, snapshot.source.node_b)
    ]
    for component in snapshot.components:
        if not is_source_like(component):
            continue
        if component.node_a == component.node_b:
            if isinstance(component, Battery):
                return Diagnostic(
                    "battery-short",
                    "A wire joins both ends of a battery.",
                    (component.id,),
                )
            continue  # A bypassed ammeter or switch: the wire carries the current.
        edges.append((component.id, component.node_a, component.node_b))

    for edge_id, node_a, node_b in edges:
        root_a, root_b = find(node_a), find(node_b)
        if root_a != root_b:
            parent[root_b] = root_a
            tree[node_a].append((node_b, edge_id))
            tree[node_b].append((node_a, edge_id))
            continue
        loop = [edge_id, *_path_edges(tree, node_a, node_b)]
        return Diagnostic(
            "source-loop",
            "Batteries, ammeters or closed switches form a loop with no resistance in it.",
            tuple(loop),
        )
    return None


def _path_edges(tree: dict[str, list[tuple[str, str]]], start: str, goal: str) -> list[str]:
    previous: dict[str, tuple[str, str] | None] = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for neighbour, edge_id in tree[node]:
            if neighbour not in previous:
                previous[neighbour] = (node, edge_id)
                queue.append(neighbour)
    path: list[str] = []
    node = goal
    while previous.get(node) is not None:
        entry = previous[node]
        assert entry is not None
        node, edge_id = entry
        path.append(edge_id)
    return path
