"""Electrical domain objects without GUI dependencies."""

from .circuit import Circuit, CircuitSnapshot, SimulationSettings
from .components import (
    Ammeter,
    Battery,
    Capacitor,
    ComponentKind,
    Inductor,
    Lamp,
    Resistor,
    Switch,
    VoltageSource,
    Voltmeter,
)
from .wiring import Junction, JunctionRef, TerminalRef, Wire

__all__ = [
    "Ammeter",
    "Battery",
    "Capacitor",
    "Lamp",
    "Switch",
    "Voltmeter",
    "Circuit",
    "CircuitSnapshot",
    "ComponentKind",
    "Inductor",
    "Resistor",
    "SimulationSettings",
    "VoltageSource",
    "Junction",
    "JunctionRef",
    "TerminalRef",
    "Wire",
]
