"""Typed two-terminal electrical components."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import StrEnum


class ComponentKind(StrEnum):
    RESISTOR = "resistor"
    CAPACITOR = "capacitor"
    INDUCTOR = "inductor"
    LAMP = "lamp"
    BATTERY = "battery"
    AMMETER = "ammeter"
    VOLTMETER = "voltmeter"
    SWITCH = "switch"


#: Kinds with a number to set (resistance, voltage, …). Meters have none, and a
#: switch is only open or closed.
KINDS_WITH_VALUE = frozenset(
    {
        ComponentKind.RESISTOR,
        ComponentKind.CAPACITOR,
        ComponentKind.INDUCTOR,
        ComponentKind.LAMP,
        ComponentKind.BATTERY,
    }
)


def _positive_finite(value: float, quantity: str) -> None:
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{quantity} must be a positive finite value")


@dataclass(frozen=True, slots=True)
class VoltageSource:
    id: str
    node_a: str
    node_b: str
    voltage: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.voltage) or self.voltage <= 0:
            raise ValueError("Voltage must be a positive finite value")

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b


@dataclass(frozen=True, slots=True)
class Resistor:
    id: str
    node_a: str
    node_b: str
    resistance: float
    rotation: int = 0

    def __post_init__(self) -> None:
        _positive_finite(self.resistance, "Resistance")

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.RESISTOR

    @property
    def value(self) -> float:
        return self.resistance

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Resistor:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Capacitor:
    id: str
    node_a: str
    node_b: str
    capacitance: float
    rotation: int = 0

    def __post_init__(self) -> None:
        _positive_finite(self.capacitance, "Capacitance")

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.CAPACITOR

    @property
    def value(self) -> float:
        return self.capacitance

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Capacitor:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Inductor:
    id: str
    node_a: str
    node_b: str
    inductance: float
    rotation: int = 0

    def __post_init__(self) -> None:
        _positive_finite(self.inductance, "Inductance")

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.INDUCTOR

    @property
    def value(self) -> float:
        return self.inductance

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Inductor:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Lamp:
    """A filament lamp: electrically a resistor, drawn glowing with its power."""

    id: str
    node_a: str
    node_b: str
    resistance: float
    rotation: int = 0

    #: Power at which the lamp shines fully: a 12 V, 12 W bulb.
    RATED_POWER = 12.0

    def __post_init__(self) -> None:
        _positive_finite(self.resistance, "Resistance")

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.LAMP

    @property
    def value(self) -> float:
        return self.resistance

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Lamp:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Battery:
    """An extra ideal battery; terminal ``a`` is its + end. Switched on at t = 0."""

    id: str
    node_a: str
    node_b: str
    voltage: float
    rotation: int = 0

    def __post_init__(self) -> None:
        _positive_finite(self.voltage, "Voltage")

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.BATTERY

    @property
    def value(self) -> float:
        return self.voltage

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Battery:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Ammeter:
    """An ideal ammeter: no resistance, it shows the current through it."""

    id: str
    node_a: str
    node_b: str
    rotation: int = 0

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.AMMETER

    @property
    def value(self) -> float:
        return 0.0

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Ammeter:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Voltmeter:
    """An ideal voltmeter: no current flows through it, it shows the voltage across it."""

    id: str
    node_a: str
    node_b: str
    rotation: int = 0

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.VOLTMETER

    @property
    def value(self) -> float:
        return 0.0

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Voltmeter:
        return replace(self, node_a=node_a, node_b=node_b)


@dataclass(frozen=True, slots=True)
class Switch:
    """An ideal switch: a wire when closed, a gap when open.

    ``closed`` is how it is when the battery is connected. With ``flips_at`` it
    changes over once, that many seconds later.
    """

    id: str
    node_a: str
    node_b: str
    closed: bool = True
    rotation: int = 0
    flips_at: float | None = None

    def __post_init__(self) -> None:
        if self.flips_at is not None:
            _positive_finite(self.flips_at, "The time a switch flips")

    def closed_at(self, moment: float) -> bool:
        """Whether it is closed at ``moment``; exactly when it flips, it has not yet."""
        if self.flips_at is None or moment <= self.flips_at * (1.0 + 1e-9):
            return self.closed
        return not self.closed

    @property
    def kind(self) -> ComponentKind:
        return ComponentKind.SWITCH

    @property
    def value(self) -> float:
        """1 when closed, 0 when open, so a switch saves and undoes like other parts."""
        return 1.0 if self.closed else 0.0

    @property
    def endpoints(self) -> tuple[str, str]:
        return self.node_a, self.node_b

    def with_endpoints(self, node_a: str, node_b: str) -> Switch:
        return replace(self, node_a=node_a, node_b=node_b)


type Component = Resistor | Capacitor | Inductor | Lamp | Battery | Ammeter | Voltmeter | Switch
#: Parts the solver treats as an ideal voltage source (a battery, or 0 V for a
#: wire-like part whose current must be known).
type SourceLike = Battery | Ammeter | Switch


def is_source_like(component: Component) -> bool:
    """A battery, an ammeter, or a closed switch: fixes the voltage across it."""
    if isinstance(component, Switch):
        return component.closed
    return isinstance(component, Battery | Ammeter)


def conducts(component: Component) -> bool:
    """Whether current can pass through the part (a voltmeter or open switch cannot)."""
    if isinstance(component, Switch):
        return component.closed
    return not isinstance(component, Voltmeter)


def source_voltage(component: Component) -> float:
    """The voltage a source-like part holds across its terminals (a: + end)."""
    return component.voltage if isinstance(component, Battery) else 0.0


def flip_time(component: Component) -> float | None:
    """When a switch flips, or None for one that stays put and for every other part."""
    return component.flips_at if isinstance(component, Switch) else None


def make_component(
    kind: ComponentKind, component_id: str, node_a: str, node_b: str, value: float
) -> Component:
    if kind is ComponentKind.RESISTOR:
        return Resistor(component_id, node_a, node_b, value)
    if kind is ComponentKind.CAPACITOR:
        return Capacitor(component_id, node_a, node_b, value)
    if kind is ComponentKind.INDUCTOR:
        return Inductor(component_id, node_a, node_b, value)
    if kind is ComponentKind.LAMP:
        return Lamp(component_id, node_a, node_b, value)
    if kind is ComponentKind.BATTERY:
        return Battery(component_id, node_a, node_b, value)
    if kind is ComponentKind.AMMETER:
        return Ammeter(component_id, node_a, node_b)
    if kind is ComponentKind.VOLTMETER:
        return Voltmeter(component_id, node_a, node_b)
    return Switch(component_id, node_a, node_b, closed=value >= 0.5)


def replace_value(component: Component, value: float) -> Component:
    if isinstance(component, Resistor | Lamp):
        return replace(component, resistance=value)
    if isinstance(component, Capacitor):
        return replace(component, capacitance=value)
    if isinstance(component, Inductor):
        return replace(component, inductance=value)
    if isinstance(component, Battery):
        return replace(component, voltage=value)
    if isinstance(component, Switch):
        return replace(component, closed=value >= 0.5)
    return component
