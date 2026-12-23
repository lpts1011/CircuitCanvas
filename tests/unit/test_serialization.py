import json
import math

import pytest

from circuitcanvas.commands.circuit_commands import CircuitCommandStack, add_parallel, insert_series
from circuitcanvas.domain.circuit import Circuit, SimulationSettings
from circuitcanvas.domain.components import ComponentKind, Lamp
from circuitcanvas.domain.serialization import (
    CircuitFileError,
    circuit_from_dict,
    circuit_to_dict,
    load_circuit,
    save_circuit,
)
from circuitcanvas.domain.wiring import JunctionRef, TerminalRef


def test_circuit_round_trip_preserves_topology_values_and_layout(tmp_path) -> None:
    circuit = Circuit.new(9.0)
    r1 = insert_series(circuit, circuit.open_edge, ComponentKind.RESISTOR, 330.0)
    c1 = add_parallel(circuit, r1, ComponentKind.CAPACITOR, 47e-6)
    circuit.positions[r1] = (120.5, -30.0)
    circuit.positions[c1] = (120.5, 70.0)
    circuit.settings = SimulationSettings(duration=0.2, samples=600, method="backward-euler")
    path = tmp_path / "example.circuitcanvas"

    save_circuit(path, circuit)
    restored = load_circuit(path)

    assert restored.source.voltage == 9.0
    assert restored.components[r1].value == 330.0
    assert restored.components[c1].endpoints == restored.components[r1].endpoints
    assert restored.positions[c1] == (120.5, 70.0)
    assert restored.settings == circuit.settings


def test_schema_version_error_is_explicit() -> None:
    with pytest.raises(CircuitFileError, match="newer version of CircuitCanvas"):
        circuit_from_dict({"schema_version": 99})
    with pytest.raises(CircuitFileError, match="version 0.*versions 1 to 4"):
        circuit_from_dict({"schema_version": 0})


def test_files_with_new_parts_are_version_3_and_others_stay_readable_by_0_4() -> None:
    circuit = Circuit.starter_loop()
    assert circuit_to_dict(circuit)["schema_version"] == 2
    circuit.add_component(Lamp("LP1", "n_pos", "n_neg", 12.0))
    payload = circuit_to_dict(circuit)
    assert payload["schema_version"] == 3
    assert "LP1" in circuit_from_dict(payload).components


def test_serialized_payload_does_not_include_computed_results() -> None:
    payload = circuit_to_dict(Circuit.new())

    assert payload["schema_version"] == 2
    assert "results" not in json.dumps(payload).lower()


def test_schema_two_round_trip_preserves_wires_routes_and_rotation() -> None:
    circuit = Circuit.new(17.0)
    stack = CircuitCommandStack(circuit)
    resistor = stack.add_loose_component(ComponentKind.RESISTOR, 100.0, (330.0, 220.0))
    wire = stack.connect(
        TerminalRef("V1", "a"),
        TerminalRef(resistor, "a"),
        ((180.0, 120.0), (180.0, 220.0)),
    )
    junction = stack.split_wire(wire, (180.0, 220.0))
    stack.rotate_component(resistor)

    restored = circuit_from_dict(circuit_to_dict(circuit))

    assert restored.wires == circuit.wires
    assert restored.junctions == circuit.junctions
    assert restored.rotations == circuit.rotations
    assert isinstance(restored.wires[wire].end, JunctionRef)
    assert junction in restored.junctions


def test_starter_loop_round_trip_preserves_its_closed_construction_wiring() -> None:
    circuit = Circuit.starter_loop(12.0)

    restored = circuit_from_dict(circuit_to_dict(circuit))

    assert restored.wires == circuit.wires
    assert restored.junctions == circuit.junctions
    assert restored.open_edge is None
    assert restored.snapshot().source.node_a == restored.snapshot().source.node_b


def test_schema_one_migration_preserves_parallel_topology() -> None:
    payload = {
        "schema_version": 1,
        "source": {"id": "V1", "node_a": "n_pos", "node_b": "n_neg", "voltage": 9.0},
        "components": [
            {"id": "R1", "kind": "resistor", "node_a": "n_pos", "node_b": "n_neg", "value": 100.0},
            {"id": "R2", "kind": "resistor", "node_a": "n_pos", "node_b": "n_neg", "value": 200.0},
        ],
        "nodes": ["n_neg", "n_pos"],
        "positions": {"R1": [260.0, 180.0], "R2": [260.0, 300.0]},
        "settings": {"duration": 0.1, "samples": 100, "method": "trapezoidal"},
        "open_edge": None,
    }

    restored = circuit_from_dict(payload)
    snapshot = restored.snapshot()
    components = {component.id: component for component in snapshot.components}

    assert components["R1"].endpoints == components["R2"].endpoints
    assert snapshot.source.endpoints == components["R1"].endpoints
    assert circuit_to_dict(restored)["schema_version"] == 2


def test_auto_time_span_round_trips_and_defaults_off_for_old_files(tmp_path) -> None:
    from circuitcanvas.domain.serialization import circuit_to_dict

    circuit = Circuit.new(9.0)
    assert circuit.settings.auto_duration
    path = tmp_path / "auto.circuitcanvas"
    save_circuit(path, circuit)
    assert load_circuit(path).settings.auto_duration

    payload = circuit_to_dict(circuit)
    del payload["settings"]["auto_duration"]
    assert not circuit_from_dict(payload).settings.auto_duration


@pytest.mark.parametrize(
    "change",
    [
        {"positions": [1]},
        {"rotations": None},
        {"rotations": {"R1": math.inf}},
        {"wires": [1]},
        {"positions": {"R1": [math.nan, 0.0]}},
        {"settings": {"duration": math.nan, "samples": 100, "method": "trapezoidal"}},
        {"settings": {"duration": 0.1, "samples": math.inf, "method": "trapezoidal"}},
    ],
)
def test_damaged_files_are_reported_not_raised(tmp_path, change) -> None:
    payload = {**circuit_to_dict(Circuit.starter_loop()), **change}
    path = tmp_path / "damaged.circuitcanvas"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CircuitFileError):
        load_circuit(path)


@pytest.mark.parametrize("data", [b"\xff\xfe\x00\x81", b"[" * 100_000])
def test_a_file_that_is_not_a_circuit_is_reported_not_raised(tmp_path, data: bytes) -> None:
    path = tmp_path / "photo.circuitcanvas"
    path.write_bytes(data)

    with pytest.raises(CircuitFileError):
        load_circuit(path)


def test_a_timed_switch_survives_a_round_trip_and_needs_the_new_version(tmp_path) -> None:
    circuit = Circuit.starter_loop()
    stack = CircuitCommandStack(circuit)
    name = stack.insert_component_on_wire("W2", ComponentKind.SWITCH, 1.0, (980.0, 360.0), 90)
    assert circuit_to_dict(circuit)["schema_version"] == 3

    stack.set_switch_time(name, 0.05)
    path = tmp_path / "timed.circuitcanvas"
    save_circuit(path, circuit)

    assert circuit_to_dict(circuit)["schema_version"] == 4
    assert load_circuit(path).components[name].flips_at == 0.05
    stack.undo()
    assert circuit.components[name].flips_at is None


def test_a_senseless_flip_time_is_reported() -> None:
    circuit = Circuit.starter_loop()
    CircuitCommandStack(circuit).insert_component_on_wire(
        "W2", ComponentKind.SWITCH, 1.0, (980.0, 360.0), 90
    )
    payload = circuit_to_dict(circuit)
    payload["components"][0]["flips_at"] = -1

    with pytest.raises(CircuitFileError):
        circuit_from_dict(payload)
