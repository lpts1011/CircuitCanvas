"""Versioned JSON persistence for editable circuits."""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from .circuit import Circuit, SimulationSettings
from .components import ComponentKind, Switch, VoltageSource, flip_time, make_component
from .wiring import EndpointRef, Junction, JunctionRef, Point, TerminalRef, Wire

SCHEMA_VERSION = 4
#: Files without a switch that flips by itself are written as version 3, for 0.5.
_UNTIMED_SCHEMA_VERSION = 3
#: Files with only resistors, capacitors and inductors are still written as
#: version 2, so CircuitCanvas 0.4 can open them.
_BASIC_SCHEMA_VERSION = 2
_BASIC_KINDS = {ComponentKind.RESISTOR, ComponentKind.CAPACITOR, ComponentKind.INDUCTOR}


class CircuitFileError(ValueError):
    """A saved file is unsupported or malformed."""


def _endpoint_to_dict(endpoint: EndpointRef) -> dict[str, str]:
    if isinstance(endpoint, TerminalRef):
        return {
            "type": "terminal",
            "owner": endpoint.owner_id,
            "terminal": endpoint.terminal,
        }
    return {"type": "junction", "id": endpoint.junction_id}


def _endpoint_from_dict(payload: Mapping[str, Any]) -> EndpointRef:
    if payload.get("type") == "terminal":
        terminal = str(payload["terminal"])
        if terminal not in {"a", "b"}:
            raise ValueError(f"Unknown terminal: {terminal}")
        return TerminalRef(str(payload["owner"]), terminal)  # type: ignore[arg-type]
    if payload.get("type") == "junction":
        return JunctionRef(str(payload["id"]))
    raise ValueError(f"Unknown endpoint type: {payload.get('type')}")


def _point(value: Any) -> Point:
    point = (float(value[0]), float(value[1]))
    if not all(math.isfinite(coordinate) for coordinate in point):
        raise ValueError(f"Not a place on the canvas: {value}")
    return point


def circuit_to_dict(circuit: Circuit) -> dict[str, Any]:
    basic = all(component.kind in _BASIC_KINDS for component in circuit.components.values())
    timed = any(flip_time(component) is not None for component in circuit.components.values())
    version = SCHEMA_VERSION if timed else _UNTIMED_SCHEMA_VERSION
    return {
        "schema_version": _BASIC_SCHEMA_VERSION if basic else version,
        "source": {
            "id": circuit.source.id,
            "node_a": circuit.source.node_a,
            "node_b": circuit.source.node_b,
            "voltage": circuit.source.voltage,
        },
        "components": [
            {
                "id": component.id,
                "kind": component.kind.value,
                "node_a": component.node_a,
                "node_b": component.node_b,
                "value": component.value,
                "rotation": component.rotation,
                **({} if flip_time(component) is None else {"flips_at": flip_time(component)}),
            }
            for component in circuit.components.values()
        ],
        "nodes": sorted(circuit.nodes),
        "positions": {key: list(value) for key, value in circuit.positions.items()},
        "rotations": dict(circuit.rotations),
        "junctions": [
            {"id": junction.id, "position": list(junction.position)}
            for junction in circuit.junctions.values()
        ],
        "wires": [
            {
                "id": wire.id,
                "start": _endpoint_to_dict(wire.start),
                "end": _endpoint_to_dict(wire.end),
                "route": [list(point) for point in wire.route],
            }
            for wire in circuit.wires.values()
        ],
        "settings": {
            "duration": circuit.settings.duration,
            "samples": circuit.settings.samples,
            "method": circuit.settings.method,
            "auto_duration": circuit.settings.auto_duration,
            "adaptive": circuit.settings.adaptive,
        },
        "open_edge": circuit.open_edge,
    }


def circuit_from_dict(payload: Mapping[str, Any]) -> Circuit:
    version = payload.get("schema_version")
    if isinstance(version, int) and version > SCHEMA_VERSION:
        raise CircuitFileError(
            "This circuit was saved by a newer version of CircuitCanvas. "
            "Update CircuitCanvas to open it."
        )
    if version not in {1, _BASIC_SCHEMA_VERSION, _UNTIMED_SCHEMA_VERSION, SCHEMA_VERSION}:
        raise CircuitFileError(
            f"Circuit file uses schema version {version}; "
            f"this app supports versions 1 to {SCHEMA_VERSION}."
        )
    try:
        source_data = payload["source"]
        settings_data = payload["settings"]
        source = VoltageSource(
            str(source_data["id"]),
            str(source_data["node_a"]),
            str(source_data["node_b"]),
            float(source_data["voltage"]),
        )
        circuit = Circuit(
            source=source,
            nodes={str(node) for node in payload["nodes"]},
            settings=SimulationSettings(
                duration=float(settings_data["duration"]),
                samples=int(settings_data["samples"]),
                method=str(settings_data["method"]),
                # Files written before automatic spans existed keep their fixed span.
                auto_duration=bool(settings_data.get("auto_duration", False)),
                adaptive=bool(settings_data.get("adaptive", False)),
            ),
            open_edge=(str(payload["open_edge"]) if payload.get("open_edge") else None),
        )
        for data in payload["components"]:
            component = make_component(
                ComponentKind(str(data["kind"])),
                str(data["id"]),
                str(data["node_a"]),
                str(data["node_b"]),
                float(data["value"]),
            )
            if isinstance(component, Switch) and data.get("flips_at") is not None:
                component = replace(component, flips_at=float(data["flips_at"]))
            circuit.add_component(component)
            # Prefixes can be longer than a letter ("LP1", "VM2").
            named = re.fullmatch(r"([A-Za-z]+)(\d+)", component.id)
            if named is not None:
                prefix, number = named[1], int(named[2])
                circuit._id_counters[prefix] = max(circuit._id_counters.get(prefix, 0), number)
        circuit.positions = {
            str(key): _point(value) for key, value in payload.get("positions", {}).items()
        }
        circuit.rotations = {
            str(key): int(value) % 360 for key, value in payload.get("rotations", {}).items()
        }
        if version >= _BASIC_SCHEMA_VERSION:
            for data in payload.get("junctions", []):
                junction = Junction(str(data["id"]), _point(data["position"]))
                circuit.junctions[junction.id] = junction
            for data in payload.get("wires", []):
                route = tuple(_point(point) for point in data.get("route", []))
                wire = Wire(
                    str(data["id"]),
                    _endpoint_from_dict(data["start"]),
                    _endpoint_from_dict(data["end"]),
                    route,
                )
                circuit.wires[wire.id] = wire
        else:
            _synthesize_legacy_wiring(circuit)
        circuit._wire_counter = max(
            (int(wire_id[1:]) for wire_id in circuit.wires if wire_id[1:].isdigit()),
            default=0,
        )
        circuit._junction_counter = max(
            (
                int(junction_id[1:])
                for junction_id in circuit.junctions
                if junction_id[1:].isdigit()
            ),
            default=len(circuit.junctions),
        )
        _check_wiring(circuit)
        circuit.revision = 0
        return circuit
    except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
        if isinstance(exc, CircuitFileError):
            raise
        raise CircuitFileError(f"Malformed circuit file: {exc}") from exc


def _check_wiring(circuit: Circuit) -> None:
    """Reject wires that end at a part or junction the file does not define.

    Such a file would load, then fail later when the circuit is drawn or solved,
    after the previous circuit had already been closed.
    """
    for wire in circuit.wires.values():
        for endpoint in (wire.start, wire.end):
            if isinstance(endpoint, JunctionRef):
                if endpoint.junction_id not in circuit.junctions:
                    raise ValueError(
                        f"wire {wire.id} ends at junction {endpoint.junction_id}, "
                        "which is not in the file"
                    )
            else:
                try:
                    circuit.assert_endpoint(endpoint)
                except (KeyError, ValueError) as exc:
                    raise ValueError(
                        f"wire {wire.id} ends at {endpoint.owner_id}, which is not in the file"
                    ) from exc
    # Deriving the electrical nodes is what the app does first with a loaded circuit.
    circuit.snapshot()


def _synthesize_legacy_wiring(circuit: Circuit) -> None:
    node_junctions: dict[str, JunctionRef] = {}
    for index, node in enumerate(sorted(circuit.nodes), start=1):
        junction_id = f"J{index}"
        circuit.junctions[junction_id] = Junction(junction_id, (120.0 + index * 36.0, 420.0))
        node_junctions[node] = JunctionRef(junction_id)

    terminal_nodes: list[tuple[TerminalRef, str]] = [
        (TerminalRef(circuit.source.id, "a"), circuit.source.node_a),
        (TerminalRef(circuit.source.id, "b"), circuit.source.node_b),
    ]
    for component in circuit.components.values():
        terminal_nodes.extend(
            (
                (TerminalRef(component.id, "a"), component.node_a),
                (TerminalRef(component.id, "b"), component.node_b),
            )
        )
    for terminal, node in terminal_nodes:
        wire_id = circuit.next_wire_id()
        circuit.wires[wire_id] = Wire(wire_id, terminal, node_junctions[node])


def save_circuit(path: str | Path, circuit: Circuit) -> None:
    """Write the file in full beside the target, then swap it in.

    A crash or full disk mid-save then leaves the previous version intact
    instead of a truncated file.
    """
    target = Path(path)
    text = json.dumps(circuit_to_dict(circuit), indent=2, sort_keys=True) + "\n"
    temporary = target.with_name(f".{target.name}.saving")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def load_circuit(path: str | Path) -> Circuit:
    try:
        # "-sig" also accepts the byte-order mark some Windows editors add.
        payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, RecursionError, ValueError) as exc:  # ValueError: not text, or not JSON.
        raise CircuitFileError(f"Could not read circuit file: {exc}") from exc
    if not isinstance(payload, dict):
        raise CircuitFileError("Circuit file root must be a JSON object")
    return circuit_from_dict(payload)
