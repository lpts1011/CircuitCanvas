"""Setting, seeing and undoing a switch that flips part-way through the run."""

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from circuitcanvas.examples import EXAMPLES
from circuitcanvas.study.notation import parse_circuit
from circuitcanvas.ui.main_window import MainWindow

CIRCUIT = "12 V: switch opens 50ms + 1k + (10uF || 4.7k)"


@pytest.fixture
def window(qtbot) -> MainWindow:
    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    window.show()
    return window


def _build(qtbot, window: MainWindow, text: str) -> None:
    window.build_typed(parse_circuit(text))
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=5000)


def _sample(window: MainWindow, moment: float) -> int:
    return int(np.searchsorted(window.current_result.time, moment))


def test_the_switch_is_drawn_as_it_is_at_the_moment_shown(qtbot, window) -> None:
    _build(qtbot, window, CIRCUIT)
    switch = window.scene.component_items["S1"]

    window._scrubbed(_sample(window, 0.03))
    assert switch.closed_now
    window._scrubbed(_sample(window, 0.2))
    assert not switch.closed_now
    assert window.scene.component_items["C1"].current_text.startswith("-")
    assert "S1 opens at 50 ms" in window.details.status_label.text()
    assert not window.view.banner.isVisible()


def test_the_graphs_mark_the_flip_and_forget_it_again(qtbot, window) -> None:
    _build(qtbot, window, CIRCUIT)
    assert [line.value() for _plot, line in window.analysis._flip_lines] == [0.05, 0.05]

    _build(qtbot, window, "12 V: 1k + 10uF")
    assert window.analysis._flip_lines == []


def test_a_time_is_set_and_cleared_in_the_details_panel(qtbot, window) -> None:
    _build(qtbot, window, "12 V: switch closed + 1k + (10uF || 4.7k)")
    window.scene.select_only("S1")
    edit = window.inspector.flip_edit
    assert edit.isVisible()

    edit.setText("20 ms")
    window.inspector._commit_flip_time()
    assert window.circuit.components["S1"].flips_at == pytest.approx(0.02)
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=5000)
    assert window.current_result.flips == (0.02,)
    assert "S1=opens 20ms" in window.circuit_bar.edit.text()

    window.inspector._commit_flip_time()  # Leaving the field alone adds no undo step.
    window.undo()
    assert window.circuit.components["S1"].flips_at is None
    window.redo()
    edit.setText("")
    window.inspector._commit_flip_time()
    assert window.circuit.components["S1"].flips_at is None


@pytest.mark.parametrize("text", ["soon", "0", "-5 ms", "1e9 s", "1e999999k"])
def test_a_senseless_time_is_explained_and_changes_nothing(qtbot, window, text) -> None:
    _build(qtbot, window, CIRCUIT)
    window.scene.select_only("S1")

    window.inspector.flip_edit.setText(text)
    window.inspector._commit_flip_time()

    assert window.inspector.flip_error.isVisible()
    assert window.circuit.components["S1"].flips_at == pytest.approx(0.05)


def test_a_flip_that_shorts_the_battery_says_when(qtbot, window) -> None:
    window.build_typed(parse_circuit("12 V: 100 || switch closes 50ms"))
    qtbot.waitUntil(lambda: window.view.banner.isVisible(), timeout=5000)

    text = window.view.banner_label.text()
    assert "Once S1 closes at 50 ms" in text
    assert "Open the switch" not in text
    card = window.scene.component_items["S1"]
    shown = window.view.mapFromScene(card.sceneBoundingRect()).boundingRect()
    assert not shown.intersects(window.view.banner.geometry())


def test_double_click_and_parallel_copy_keep_the_time(qtbot, window) -> None:
    _build(qtbot, window, CIRCUIT)

    window.edit_component("S1")
    assert not window.circuit.components["S1"].closed
    assert window.circuit.components["S1"].flips_at == pytest.approx(0.05)
    window._duplicate_parallel("S1")
    assert window.circuit.components["S2"].flips_at == pytest.approx(0.05)


def test_find_value_says_it_is_about_the_start(qtbot, window) -> None:
    _build(qtbot, window, CIRCUIT)

    window.find_value()

    dialog = window._goal_dialog
    assert any(
        "before S1 flips" in label.text() for label in dialog.findChildren(type(dialog.answer))
    )
    dialog.quantity.setCurrentIndex(dialog.quantity.findData("voltage"))
    dialog.of.setCurrentIndex(dialog.of.findData("C1"))
    dialog.change.setCurrentIndex(dialog.change.findData("R2"))
    dialog.target.setText("6 V")
    dialog.show_answer()
    assert "R2 = 1 kΩ" in dialog.answer.text()
    dialog.close()


def test_steps_and_text_cover_both_parts(qtbot, window) -> None:
    _build(qtbot, window, CIRCUIT)

    window.copy_solution()

    text = QApplication.clipboard().text()
    assert "Part 1: until 50 ms, S1 closed" in text
    assert "Part 2: from 50 ms on, S1 open" in text


def test_the_discharge_example_opens(qtbot, window) -> None:
    example = next(item for item in EXAMPLES if item.filename == "charge-discharge.json")

    assert window.open_example(example)
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=5000)
    assert window.current_result.flips == (0.05,)
