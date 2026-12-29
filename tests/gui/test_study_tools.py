"""Typing a circuit, the Steps view, finding a value, and exporting the solution."""

import json

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QFileDialog

from circuitcanvas.ui.main_window import MainWindow


@pytest.fixture
def window(qtbot) -> MainWindow:
    made = MainWindow(debounce_ms=0)
    qtbot.addWidget(made)
    made.resize(1280, 800)
    made.show()
    qtbot.waitExposed(made)
    return made


def _type(qtbot, window: MainWindow, text: str) -> None:
    window.circuit_bar.edit.setText(text)
    window.circuit_bar.build_button.click()
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=3000)


def test_typing_a_circuit_draws_and_solves_it_and_undo_brings_the_old_one_back(
    qtbot, window
) -> None:
    window.add_component("lamp")
    _type(qtbot, window, "9 V: 100 + (200 || 300)")

    assert set(window.circuit.components) == {"R1", "R2", "R3"}
    assert window.source_voltage.value() == 9.0
    assert window.analysis.body.currentWidget() is window.analysis.steps
    assert "Combine R2 and R3 in parallel" in window.analysis.steps.steps.toPlainText()
    assert window.details.stored_energy.label.text() == "Total resistance"
    assert window.details.stored_energy.value.text() == "220 Ω"

    window.undo()
    assert set(window.circuit.components) == {"LP1"}
    assert window.source_voltage.value() == 12.0


def test_a_mistake_is_explained_and_changes_nothing(window) -> None:
    window.add_component("resistor")
    window.circuit_bar.edit.setText("100 + (200")
    window.circuit_bar.build_button.click()

    assert not window.circuit_bar.error.isHidden()
    assert "never closed" in window.circuit_bar.error.text()
    assert set(window.circuit.components) == {"R1"}


def test_the_text_follows_the_drawing(qtbot, window) -> None:
    resistor = window.add_component("resistor")
    assert window.circuit_bar.edit.text() == "12 V: R1=100Ω"
    window._update_value(resistor, 470.0)
    assert window.circuit_bar.edit.text() == "12 V: R1=470Ω"


def test_the_view_that_opens_suits_the_circuit_until_another_is_chosen(qtbot, window) -> None:
    analysis = window.analysis
    _type(qtbot, window, "100 + 10uF")
    assert analysis.graphs_button.isChecked()
    _type(qtbot, window, "100 + 200")
    assert analysis.steps_button.isChecked()
    analysis.table_button.click()
    _type(qtbot, window, "100 + 10uF")
    assert analysis.graphs_button.isChecked()
    _type(qtbot, window, "100")
    assert analysis.table_button.isChecked()


def test_clicking_a_step_outlines_its_parts(qtbot, window) -> None:
    _type(qtbot, window, "100 + (200 || 300)")

    window.analysis.steps.steps.anchorClicked.emit(QUrl("step:0"))

    assert window.scene.highlighted_components == {"R2", "R3"}


def test_a_circuit_without_a_hand_method_says_so(qtbot, window) -> None:
    _type(qtbot, window, "1mH + 1uF")  # It rings for ever.
    window.analysis.steps_button.click()

    assert "no short method" in window.analysis.steps.steps.toPlainText()
    assert not window.analysis.pdf_button.isEnabled()


def test_finding_a_value_and_using_it(qtbot, window) -> None:
    _type(qtbot, window, "12 V: R1=100 + R2=100")
    window.scene.select_only("R2")
    window.find_value()
    dialog = window._goal_dialog
    assert dialog.change.currentData() == "R2"
    dialog.of.setCurrentIndex(dialog.of.findData("R1"))
    dialog.target.setText("25 mA")
    dialog.find_button.click()

    assert "R2 = 380 Ω" in dialog.answer.text()
    assert "390 Ω" in dialog.answer.text()
    dialog.use_buttons[0].click()
    assert window.circuit.components["R2"].value == pytest.approx(380.0)
    assert window.inspector.component.value == pytest.approx(380.0)

    window.find_value()
    dialog = window._goal_dialog
    dialog.target.setText("5 A")
    dialog.find_button.click()
    assert "can only be between" in dialog.answer.text()
    dialog.target.setText("lots")
    dialog.find_button.click()
    assert dialog.answer.text().startswith("Type the current")
    dialog.close()


def test_finding_a_battery_voltage(qtbot, window) -> None:
    _type(qtbot, window, "12 V: R1=100")
    window._use_found_value("V1", 24.0)

    assert window.circuit.source.voltage == 24.0
    assert window.source_voltage.value() == 24.0


def test_tidy_keeps_the_parts(qtbot, window) -> None:
    _type(qtbot, window, "100 + (200 || 300)")
    neat = dict(window.circuit.positions)
    window.scene.command_stack.move_component("R2", (900.0, 40.0))

    window.tidy_layout()

    assert window.circuit.positions == neat


def test_copying_and_exporting_the_solution(qtbot, window, tmp_path, monkeypatch) -> None:
    _type(qtbot, window, "9 V: 100 + (200 || 300)")
    window.copy_solution()
    copied = QApplication.clipboard().text()
    assert copied.startswith("Circuit: 9 V: R1=100Ω + (R2=200Ω || R3=300Ω)")
    assert "1. Combine R2 and R3 in parallel" in copied

    target = tmp_path / "solution.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    window.export_pdf()
    assert target.read_bytes().startswith(b"%PDF")
    assert target.stat().st_size > 5000


def test_a_typed_circuit_saves_and_opens(qtbot, window, tmp_path) -> None:
    _type(qtbot, window, "9 V: 100 + (200 || (lamp 10 + 300) || 50)")
    path = tmp_path / "typed.circuitcanvas"
    assert window._write_circuit(path)
    text = window.circuit_bar.edit.text()
    json.loads(path.read_text(encoding="utf-8"))

    assert window.open_path(path)
    assert window.circuit_bar.edit.text() == text


@pytest.mark.parametrize("size", [(1000, 640), (1280, 800)])
def test_answers_are_visible_at_every_size(qtbot, window, size) -> None:
    window.resize(*size)
    _type(qtbot, window, "100 + 200")
    steps = window.analysis.steps
    qtbot.waitUntil(lambda: "Value" in steps.steps.toPlainText() + steps.answers.toPlainText())

    assert steps.answers_pane.isVisible() is (steps.width() >= steps.NARROW)
    assert ("Value" in steps.steps.toPlainText()) is (steps.width() < steps.NARROW)
    # The circuit never sits under the zoom buttons.
    window.view.fit_circuit()
    circuit = window.view.mapFromScene(window.scene.itemsBoundingRect()).boundingRect()
    assert not circuit.intersects(window.view.controls.geometry())


def test_edit_reuses_canvas_and_lazily_solves_latest_steps(qtbot, window, monkeypatch):
    from circuitcanvas.ui import main_window

    original = main_window.solve_by_hand
    seen = []

    def record(snapshot):
        seen.append(snapshot)
        return original(snapshot)

    monkeypatch.setattr(main_window, "solve_by_hand", record)
    _type(qtbot, window, "100 + 1uF")
    items = dict(window.scene.component_items)
    battery = window.scene.battery_item
    window._update_value("R1", 200.0)
    window._source_changed(7.0)
    qtbot.waitUntil(lambda: window.current_result is not None)
    assert not seen
    assert window.scene.battery_item is battery and battery.voltage == 7.0
    assert all(item is window.scene.component_items[k] for k, item in items.items())
    assert items["R1"].component.resistance == 200.0
    window.analysis.steps_button.click()
    window.copy_solution()
    assert len(seen) == 1 and seen[0].source.voltage == 7.0
    assert seen[0].components[0].value == 200.0


def test_gpu_fallback(window, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    monkeypatch.setattr(QGuiApplication, "platformName", lambda: "offscreen")
    window.gpu_action.trigger()
    assert not window.gpu_action.isChecked()
