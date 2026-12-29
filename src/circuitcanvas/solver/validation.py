"""Fast, actionable validation before numerical simulation."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, replace
from functools import lru_cache

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Capacitor,
    Component,
    Inductor,
    Lamp,
    Resistor,
    conducts,
    is_source_like,
)
from circuitcanvas.domain.phases import phases
from circuitcanvas.domain.wiring import JunctionRef, TerminalRef
from circuitcanvas.formatting import format_si


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    message: str
    component_ids: tuple[str, ...] = ()
    severity: str = "error"
    #: The switch that brings the problem about, such as "S1 closes at 2 s"; empty when
    #: the circuit has it from the start.
    after: str = ""


def validate(snapshot: CircuitSnapshot) -> tuple[Diagnostic, ...]:
    """What stops the circuit from being solved: as it starts, or after a switch flips."""
    for phase in phases(snapshot):
        found = _validate_fixed(phase.snapshot)
        if found:
            after = f"{phase.cause} at {format_si(phase.start, 's')}" if phase.flipped else ""
            return tuple(replace(diagnostic, after=after) for diagnostic in found)
    return ()


def _validate_fixed(snapshot: CircuitSnapshot) -> tuple[Diagnostic, ...]:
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

    # A loop held open by a switch or voltmeter still solves (no current flows), and
    # so does a branch hanging off the circuit only through them: with nothing
    # driving it, the branch simply sits at the voltage the meter sees.
    networks = conducting_networks(snapshot)
    attached = _attached_networks(snapshot, networks)
    floating = tuple(
        component.id
        for component in snapshot.components
        if networks.find(component.node_a) not in attached
        and networks.find(component.node_b) not in attached
    )
    if floating:
        return (
            Diagnostic(
                "floating-subcircuit",
                "A disconnected component group is floating and cannot be simulated.",
                floating,
            ),
        )
    grounded = networks.find(snapshot.source.node_a)
    powered_elsewhere = tuple(
        component.id
        for component in snapshot.components
        if isinstance(component, Battery) and networks.find(component.node_a) != grounded
    )
    if powered_elsewhere:
        # A second battery cut off from the main circuit by an open switch or a
        # voltmeter drives a circuit of its own, which nothing ties to the first.
        return (
            Diagnostic(
                "floating-subcircuit",
                "A battery is cut off from the main battery.",
                powered_elsewhere,
            ),
        )
    return ()


class Networks:
    """Nodes joined by parts that conduct (the main battery included), as union-find."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def find(self, node: str) -> str:
        parent = self._parent
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(self, left: str, right: str) -> None:
        root_left, root_right = self.find(left), self.find(right)
        if root_left != root_right:
            self._parent[root_right] = root_left


def conducting_networks(snapshot: CircuitSnapshot) -> Networks:
    connections = tuple((c.node_a, c.node_b, conducts(c)) for c in snapshot.components)
    networks = Networks()
    # Union-find is mutable. Never let one solve modify the cached forest.
    networks._parent = _forest(
        snapshot.nodes, snapshot.source.node_a, snapshot.source.node_b, connections
    ).copy()
    return networks


@lru_cache(maxsize=16)
def _forest(
    nodes: tuple[str, ...], a: str, b: str, connections: tuple[tuple[str, str, bool], ...]
) -> dict[str, str]:
    networks = Networks()
    networks.union(a, b)
    for node in nodes:
        networks.find(node)
    for start, end, closed in connections:
        if closed:
            networks.union(start, end)
        else:
            networks.find(start)
            networks.find(end)
    return networks._parent


def _attached_networks(snapshot: CircuitSnapshot, networks: Networks) -> set[str]:
    """The main battery's network, and every network a voltmeter or open switch ties to it."""
    links: dict[str, set[str]] = defaultdict(set)
    for component in snapshot.components:
        if not conducts(component):
            root_a, root_b = networks.find(component.node_a), networks.find(component.node_b)
            links[root_a].add(root_b)
            links[root_b].add(root_a)
    attached: set[str] = set()
    queue = deque([networks.find(snapshot.source.node_a)])
    while queue:
        root = queue.popleft()
        if root in attached:
            continue
        attached.add(root)
        queue.extend(links[root] - attached)
    return attached


def bypassing_ammeters(snapshot: CircuitSnapshot) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Ammeters connected across a part, and the parts they short out.

    An ammeter has no resistance, so one placed across a resistor (the way a
    voltmeter goes) takes all the current and leaves the resistor with none.
    """
    ammeters = [
        component
        for component in snapshot.components
        if isinstance(component, Ammeter) and component.node_a != component.node_b
    ]
    if not ammeters:
        return (), ()
    joined = Networks()
    for ammeter in ammeters:
        joined.union(ammeter.node_a, ammeter.node_b)
    shorted = tuple(
        component.id
        for component in snapshot.components
        if isinstance(component, Resistor | Lamp | Capacitor | Inductor)
        and component.node_a != component.node_b
        and joined.find(component.node_a) == joined.find(component.node_b)
    )
    if not shorted:
        return (), ()
    shorted_roots = {
        joined.find(component.node_a)
        for component in snapshot.components
        if component.id in shorted
    }
    culprits = tuple(
        ammeter.id for ammeter in ammeters if joined.find(ammeter.node_a) in shorted_roots
    )
    return culprits, shorted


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
    """A loop of batteries, ammeters and closed switches with a battery in it.

    Such a loop has no resistance in it, so around a battery it is a short circuit
    and the ideal equations have no answer. A loop of only ammeters and closed
    switches is fine: they are wires side by side.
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
    batteries = {snapshot.source.id} | {
        component.id for component in snapshot.components if isinstance(component, Battery)
    }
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
        if not any(item in batteries for item in loop):
            # Closed switches and ammeters side by side are just parallel wires:
            # the solver shares the current between them.
            continue
        return Diagnostic(
            "source-loop",
            "A battery is shorted by ammeters, closed switches or another battery.",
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


def has_wire_loop(snapshot: CircuitSnapshot) -> bool:
    """Whether ammeters or closed switches sit side by side (a loop of 0 V parts).

    The equations then fix only the total current through them, not each share;
    the solver picks the even split, as identical real switches would give.
    """
    networks = Networks()
    for component in snapshot.components:
        if is_source_like(component) and not isinstance(component, Battery):
            if component.node_a == component.node_b:
                continue
            if networks.find(component.node_a) == networks.find(component.node_b):
                return True
            networks.union(component.node_a, component.node_b)
    return False
