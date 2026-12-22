"""Circuit ownership, settings, and immutable solver snapshots."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from .components import Component, VoltageSource, flip_time
from .wiring import EndpointRef, Junction, JunctionRef, TerminalRef, Wire


@dataclass(frozen=True, slots=True)
class SimulationSettings:
    duration: float = 0.1
    samples: int = 1000
    method: str = "trapezoidal"
    #: When True the solver picks the span from the circuit's time constants and
    #: ``duration`` is only used for circuits without any (purely resistive ones).
    auto_duration: bool = False
    adaptive: bool = False

    def __post_init__(self) -> None:
        if not math.isfinite(self.duration) or self.duration <= 0:
            raise ValueError("Simulation duration must be positive and finite")
        if self.samples < 2:
            raise ValueError("Simulation samples must be at least 2")
        if self.method not in {"trapezoidal", "backward-euler"}:
            raise ValueError("Unknown transient integration method")


@dataclass(frozen=True, slots=True)
class CircuitSnapshot:
    source: VoltageSource
    components: tuple[Component, ...]
    nodes: tuple[str, ...]
    settings: SimulationSettings
    revision: int
    positions: tuple[tuple[str, float, float], ...] = ()
    junctions: tuple[Junction, ...] = ()
    wires: tuple[Wire, ...] = ()
    rotations: tuple[tuple[str, int], ...] = ()

    def same_electrics(self, other: CircuitSnapshot) -> bool:
        """Whether two snapshots are the same circuit, however differently laid out."""

        def parts(snapshot: CircuitSnapshot) -> tuple[object, ...]:
            return tuple(
                (part.id, part.kind, part.node_a, part.node_b, part.value, flip_time(part))
                for part in snapshot.components
            )

        return (
            self.source == other.source
            and self.settings == other.settings
            and self.nodes == other.nodes
            and parts(self) == parts(other)
        )


@dataclass(slots=True)
class Circuit:
    source: VoltageSource
    components: dict[str, Component] = field(default_factory=dict)
    nodes: set[str] = field(default_factory=lambda: {"n_pos", "n_neg"})
    settings: SimulationSettings = field(
        default_factory=lambda: SimulationSettings(auto_duration=True)
    )
    positions: dict[str, tuple[float, float]] = field(default_factory=dict)
    rotations: dict[str, int] = field(default_factory=dict)
    junctions: dict[str, Junction] = field(default_factory=dict)
    wires: dict[str, Wire] = field(default_factory=dict)
    revision: int = 0
    open_edge: str | None = "w_main"
    _id_counters: dict[str, int] = field(default_factory=dict)
    _wire_counter: int = 0
    _junction_counter: int = 0

    @classmethod
    def new(cls, voltage: float = 12.0) -> Circuit:
        return cls(source=VoltageSource("V1", "n_pos", "n_neg", voltage))

    @classmethod
    def starter_loop(cls, voltage: float = 12.0) -> Circuit:
        """Create the editable construction loop shown by a new main window."""
        circuit = cls.new(voltage)
        circuit.open_edge = None
        circuit.junctions = {
            "J1": Junction("J1", (980.0, 290.0)),
            "J2": Junction("J2", (980.0, 430.0)),
        }
        circuit.wires = {
            "W1": Wire("W1", TerminalRef("V1", "a"), JunctionRef("J1")),
            "W2": Wire("W2", JunctionRef("J1"), JunctionRef("J2")),
            "W3": Wire("W3", JunctionRef("J2"), TerminalRef("V1", "b")),
        }
        circuit._wire_counter = 3
        circuit._junction_counter = 2
        return circuit

    @property
    def entry_nodes(self) -> tuple[str, str]:
        return self.source.endpoints

    def add_component(self, component: Component) -> None:
        if component.id in self.components:
            raise ValueError(f"Duplicate component ID: {component.id}")
        self.components[component.id] = component
        self.nodes.update(component.endpoints)
        self.revision += 1

    def replace_component(self, component: Component) -> None:
        if component.id not in self.components:
            raise KeyError(component.id)
        self.components[component.id] = component
        self.nodes.update(component.endpoints)
        self.revision += 1

    def remove_component(self, component_id: str) -> Component:
        component = self.components.pop(component_id)
        self.positions.pop(component_id, None)
        self.rotations.pop(component_id, None)
        self.revision += 1
        return component

    def touch(self) -> None:
        self.revision += 1

    def next_wire_id(self) -> str:
        self._wire_counter += 1
        while f"W{self._wire_counter}" in self.wires:
            self._wire_counter += 1
        return f"W{self._wire_counter}"

    def next_junction_id(self) -> str:
        self._junction_counter += 1
        while f"J{self._junction_counter}" in self.junctions:
            self._junction_counter += 1
        return f"J{self._junction_counter}"

    def assert_endpoint(self, endpoint: EndpointRef) -> None:
        if isinstance(endpoint, JunctionRef):
            if endpoint.junction_id not in self.junctions:
                raise KeyError(endpoint.junction_id)
            return
        if endpoint.owner_id != self.source.id and endpoint.owner_id not in self.components:
            raise KeyError(endpoint.owner_id)
        if endpoint not in {
            TerminalRef(endpoint.owner_id, "a"),
            TerminalRef(endpoint.owner_id, "b"),
        }:
            raise ValueError(f"Unknown terminal: {endpoint.terminal}")

    def next_id(self, prefix: str) -> str:
        count = self._id_counters.get(prefix, 0) + 1
        while f"{prefix}{count}" in self.components:
            count += 1
        self._id_counters[prefix] = count
        return f"{prefix}{count}"

    def next_node_id(self) -> str:
        index = 1
        while f"n{index}" in self.nodes:
            index += 1
        node = f"n{index}"
        self.nodes.add(node)
        return node

    def snapshot(self) -> CircuitSnapshot:
        source = self.source
        components = tuple(self.components.values())
        nodes = tuple(sorted(self.nodes))
        if self.wires or self.junctions:
            from .netlist import derive_connectivity
            from .wiring import TerminalRef

            connectivity = derive_connectivity(self)
            source = replace(
                self.source,
                node_a=connectivity.node_for(TerminalRef(self.source.id, "a")),
                node_b=connectivity.node_for(TerminalRef(self.source.id, "b")),
            )
            components = tuple(
                component.with_endpoints(
                    connectivity.node_for(TerminalRef(component.id, "a")),
                    connectivity.node_for(TerminalRef(component.id, "b")),
                )
                for component in self.components.values()
            )
            nodes = tuple(
                sorted(
                    set(connectivity.terminal_nodes.values())
                    | set(connectivity.junction_nodes.values())
                )
            )
        return CircuitSnapshot(
            source=source,
            components=components,
            nodes=nodes,
            settings=self.settings,
            revision=self.revision,
            positions=tuple((key, *value) for key, value in sorted(self.positions.items())),
            junctions=tuple(self.junctions[key] for key in sorted(self.junctions)),
            wires=tuple(self.wires[key] for key in sorted(self.wires)),
            rotations=tuple(sorted(self.rotations.items())),
        )
