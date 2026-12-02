"""Regressions for failures reachable by ordinary classroom exploration."""

import json
import threading
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt

from circuitcanvas.domain.circuit import Circuit
from circuitcanvas.domain.serialization import (
    CircuitFileError,
    circuit_to_dict,
    load_circuit,
    save_circuit,
)
from circuitcanvas.domain.wiring import Junction, JunctionRef, TerminalRef, Wire
from circuitcanvas.solver.transient import simulate
from circuitcanvas.ui.circuit_scene import CircuitScene
from circuitcanvas.ui.main_window import MainWindow
from circuitcanvas.ui.simulation_controller import SimulationController


def _wired(scene: CircuitScene, component_id: str) -> bool:
    terminals = {TerminalRef(component_id, "a"), TerminalRef(component_id, "b")}
    return all(
        any(terminal in (wire.start, wire.end) for wire in scene.circuit.wires.values())
        for terminal in terminals
    )


# ----- Dropping a component on a wire's end ------------------------------------------


@pytest.mark.parametrize("end", ["start", "end"])
def test_component_dropped_on_a_wire_end_joins_the_wire(qtbot, end: str) -> None:
    scene = CircuitScene(Circuit.starter_loop())
    wire = scene.circuit.wires["W1"]
    position = scene._endpoint_position(getattr(wire, end))

    component_id = scene.place_component("resistor", position)

    assert _wired(scene, component_id)
    assert scene.circuit.snapshot().components[0].node_a != (
        scene.circuit.snapshot().components[0].node_b
    )


def test_loose_component_dragged_onto_a_junction_joins_a_wire(qtbot) -> None:
    scene = CircuitScene(Circuit.starter_loop())
    loose = scene.insert_component_at("capacitor", scene._endpoint_position(TerminalRef("V1", "a")))
    loose_far = scene.circuit.positions[loose]
    scene.command_stack.move_component(loose, (loose_far[0] + 600, loose_far[1] + 600))
    scene.rebuild()
    junction = scene.circuit.junctions["J1"].position

    scene._component_moved(loose, *junction)

    assert _wired(scene, loose)


# ----- Clicking a palette part with no wires left ------------------------------------


def test_clicking_a_part_on_a_circuit_without_wires_adds_it(qtbot) -> None:
    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    window.scene.command_stack.delete_elements(wire_ids=list(window.circuit.wires))
    window.scene.rebuild()

    first = window.add_component("resistor")
    second = window.add_component("capacitor")

    assert set(window.circuit.components) == {first, second}
    assert window.circuit.positions[first] != window.circuit.positions[second]


# ----- Edits while an older result is shown ------------------------------------------


def test_editing_while_playing_keeps_using_the_solved_circuit(qtbot) -> None:
    window = MainWindow(debounce_ms=10_000)  # The new solve never arrives in this test.
    qtbot.addWidget(window)
    window.controller.timer.setInterval(0)
    window.add_component("resistor")
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=3000)
    window.controller.timer.setInterval(10_000)
    window.playback.set_playing(True)

    capacitor = window.add_component("capacitor")
    window._show_time_index(5)  # A playback tick.
    window._refresh_equations()

    assert capacitor not in window.current_result.branches
    window.playback.set_playing(False)


# ----- Background solves of different documents -------------------------------------


def test_an_older_solve_never_replaces_a_newer_one_with_the_same_revision(qtbot) -> None:
    release_first = threading.Event()

    def solver(snapshot):
        if snapshot.source.voltage == 12.0:
            release_first.wait(5)
        return simulate(snapshot)

    controller = SimulationController(solver_fn=solver, debounce_ms=0)
    controller.pool.setMaxThreadCount(2)
    delivered: list[float] = []
    controller.result_ready.connect(
        lambda _revision, result: delivered.append(float(-result.source_power[-1]))
    )

    def loop(voltage: float) -> Circuit:
        scene = CircuitScene(Circuit.starter_loop(voltage))
        scene.add_component_in_series("resistor")
        circuit = scene.circuit
        circuit.revision = 0  # As after opening a document.
        return circuit

    old, new = loop(12.0), loop(5.0)
    controller.request(0, old.snapshot())
    qtbot.waitUntil(lambda: len(controller._workers) == 1, timeout=2000)
    controller.request(0, new.snapshot())
    qtbot.waitUntil(lambda: len(delivered) == 1, timeout=3000)
    release_first.set()
    qtbot.waitUntil(lambda: not controller._workers, timeout=3000)
    qtbot.wait(50)

    assert delivered == [pytest.approx(float(-simulate(new.snapshot()).source_power[-1]))]


# ----- Malformed files ---------------------------------------------------------------


def _bad_file(tmp_path: Path) -> Path:
    payload = circuit_to_dict(Circuit.starter_loop())
    payload["wires"][0]["end"] = {"type": "junction", "id": "J404"}
    path = tmp_path / "bad.circuitcanvas"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_wire_to_a_missing_junction_is_a_file_error(tmp_path: Path) -> None:
    with pytest.raises(CircuitFileError, match="J404"):
        load_circuit(_bad_file(tmp_path))


def test_wire_to_a_missing_component_is_a_file_error(tmp_path: Path) -> None:
    payload = circuit_to_dict(Circuit.starter_loop())
    payload["wires"][0]["start"] = {"type": "terminal", "owner": "R9", "terminal": "a"}
    path = tmp_path / "bad.circuitcanvas"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(CircuitFileError, match="R9"):
        load_circuit(path)


def test_opening_a_malformed_file_keeps_the_current_circuit(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    resistor = window.add_component("resistor")
    title = window.windowTitle()

    assert not window.open_path(_bad_file(tmp_path))

    assert resistor in window.circuit.components
    assert window._current_path is None
    assert window.windowTitle() == title


def test_save_replaces_the_file_without_leaving_a_temporary_copy(tmp_path: Path) -> None:
    path = tmp_path / "loop.circuitcanvas"
    path.write_text("old", encoding="utf-8")

    save_circuit(path, Circuit.starter_loop(9.0))

    assert load_circuit(path).source.voltage == 9.0
    assert [p.name for p in tmp_path.iterdir()] == ["loop.circuitcanvas"]


# ----- A spare ring of wire ----------------------------------------------------------


def test_a_disconnected_wire_loop_does_not_stop_the_solve(qtbot) -> None:
    scene = CircuitScene(Circuit.starter_loop())
    resistor = scene.add_component_in_series("resistor")
    circuit = scene.circuit
    for junction_id, position in (("J7", (0, 0)), ("J8", (50, 0)), ("J9", (0, 50))):
        circuit.junctions[junction_id] = Junction(junction_id, position)
    for wire_id, a, b in (("W90", "J7", "J8"), ("W91", "J8", "J9"), ("W92", "J9", "J7")):
        circuit.wires[wire_id] = Wire(wire_id, JunctionRef(a), JunctionRef(b))

    result = simulate(circuit.snapshot())

    resistance = circuit.components[resistor].value
    assert abs(result.branches[resistor].current[-1]) == pytest.approx(12.0 / resistance)


# ----- Equation categories -----------------------------------------------------------


def test_choosing_an_equation_category_clears_the_previous_equation(qtbot) -> None:
    from circuitcanvas.solver.equations import EquationLine, EquationReport
    from circuitcanvas.ui.equation_panel import EquationPanel

    kcl = EquationLine("KCL1", "kcl", "I_R1 = 0", "0 = 0", "0 A", 0.0, ("R1",), ("n1",))
    kvl = EquationLine("KVL1", "kvl", "V_R1 = 0", "0 = 0", "0 V", 0.0, ("R1",), ("n1",))
    panel = EquationPanel()
    qtbot.addWidget(panel)
    panel.set_report(EquationReport((kcl,), (kvl,), (), "", ""))
    panel.select_equation("KCL1")
    assert panel.visible_text()

    with qtbot.waitSignal(panel.equation_selected) as signal:
        panel.tree.setCurrentItem(panel.tree.topLevelItem(1))

    assert signal.args == [None]
    assert panel.visible_text() == ""
    assert panel.current_line() is None


# ----- Typed values ------------------------------------------------------------------


def test_scientific_notation_time_span_is_in_seconds(qtbot) -> None:
    from circuitcanvas.ui.analysis_panel import AnalysisPanel

    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    panel.show_time_span(0.05, auto=True)
    panel.span_edit.setText("2e-1")

    with qtbot.waitSignal(panel.manual_span_requested) as signal:
        panel._span_edited()

    assert signal.args == [pytest.approx(0.2)]


def test_absurd_typed_resistance_is_refused(qtbot) -> None:
    from circuitcanvas.domain.components import Resistor
    from circuitcanvas.ui.inspector import ComponentInspector

    inspector = ComponentInspector()
    qtbot.addWidget(inspector)
    inspector.set_component(Resistor("R1", "a", "b", 100.0))
    emitted: list[object] = []
    inspector.value_changed.connect(lambda *args: emitted.append(args))
    inspector.value_edit.setText("1n")

    qtbot.keyPress(inspector.value_edit, Qt.Key.Key_Return)

    assert not emitted
    assert "between" in inspector.error_label.text()


def test_table_shows_values_with_units(qtbot) -> None:
    from circuitcanvas.solver.results import BranchResult
    from circuitcanvas.ui.analysis_panel import AnalysisPanel

    panel = AnalysisPanel()
    qtbot.addWidget(panel)
    time = np.array([0.0, 1e-5])
    branch = BranchResult(time * 0, np.array([0.0, 1e-5]), time * 0, time * 0)
    panel.set_branch("C1", time, branch)

    text = panel.table_model.data(panel.table_model.index(1, 2), Qt.ItemDataRole.DisplayRole)

    assert text == "10 μA"
