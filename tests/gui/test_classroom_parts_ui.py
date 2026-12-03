"""The new parts in the window: palette, cards, inspector, notes and messages."""

from pathlib import Path

import pytest

from circuitcanvas.commands.circuit_commands import CircuitCommandStack
from circuitcanvas.domain.circuit import Circuit
from circuitcanvas.domain.components import Ammeter, Capacitor, Inductor, Resistor
from circuitcanvas.domain.serialization import load_circuit, save_circuit
from circuitcanvas.ui.main_window import MainWindow
from circuitcanvas.ui.session_store import SessionStore
from circuitcanvas.ui.theme import PALETTE_KINDS


def _window(qtbot, **kwargs) -> MainWindow:
    window = MainWindow(debounce_ms=0, **kwargs)
    qtbot.addWidget(window)
    return window


def _solved(qtbot, window: MainWindow) -> None:
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=3000)


def test_every_part_is_in_the_palette_and_fits_a_small_screen(qtbot) -> None:
    window = _window(qtbot)
    window.resize(1024, 700)
    window.show()
    qtbot.waitExposed(window)

    assert tuple(window.component_palette.buttons) == PALETTE_KINDS
    last = window.component_palette.buttons[PALETTE_KINDS[-1]]
    bottom = last.mapTo(window.component_palette, last.rect().bottomLeft()).y()
    assert bottom <= window.component_palette.height()


@pytest.mark.parametrize("kind", PALETTE_KINDS)
def test_each_part_can_be_added_and_solved(qtbot, kind: str) -> None:
    window = _window(qtbot)
    window.add_component("resistor")
    component_id = window.add_component(kind)

    _solved(qtbot, window)

    assert component_id in window.current_result.branches


def test_a_battery_added_in_series_adds_to_the_main_battery(qtbot) -> None:
    window = _window(qtbot)
    resistor = window.add_component("resistor")
    window.add_component("battery")  # 6 V

    _solved(qtbot, window)

    voltage = float(window.current_result.branches[resistor].voltage[-1])
    assert abs(voltage) == pytest.approx(18.0)


def test_double_clicking_a_switch_flips_it_and_the_lamp_goes_out(qtbot) -> None:
    window = _window(qtbot)
    lamp = window.add_component("lamp")
    switch = window.add_component("switch")
    _solved(qtbot, window)
    assert window.scene.component_items[lamp].glow == pytest.approx(1.0)

    window.edit_component(switch)
    qtbot.waitUntil(lambda: window.current_result is not None, timeout=3000)

    assert not window.circuit.components[switch].closed
    assert window.scene.component_items[lamp].glow == 0.0
    assert f"{switch} is open" in window.details.status_label.text()
    assert not window.view.banner.isHidden()


def test_the_switch_button_in_the_inspector_flips_it(qtbot) -> None:
    window = _window(qtbot)
    switch = window.add_component("switch")
    window.scene.select_only(switch)

    assert window.inspector.switch_button.text() == "Open the switch"
    assert window.inspector.value_box.isHidden()
    window.inspector.switch_button.click()

    assert not window.circuit.components[switch].closed
    assert window.inspector.switch_button.text() == "Close the switch"
    window.undo()
    assert window.circuit.components[switch].closed


@pytest.mark.parametrize("kind", ["ammeter", "voltmeter"])
def test_meters_have_no_value_field_and_show_one_reading(qtbot, kind: str) -> None:
    window = _window(qtbot)
    window.add_component("resistor")
    meter = window.add_component(kind)
    window.scene.select_only(meter)

    assert window.inspector.value_box.isHidden()
    assert kind in window.inspector.note_label.text()
    item = window.scene.component_items[meter]
    assert item.shows_current is (kind == "ammeter")
    assert item.shows_voltage is (kind == "voltmeter")
    assert item._title() == meter


def test_lamp_and_battery_have_their_own_units(qtbot) -> None:
    window = _window(qtbot)
    battery = window.add_component("battery")
    window.scene.select_only(battery)

    assert window.inspector.unit_combo.currentText() == "V"
    window.inspector.value_edit.setText("9")
    window.inspector.value_edit.editingFinished.emit()
    assert window.circuit.components[battery].value == pytest.approx(9.0)


def test_an_ammeter_across_the_battery_is_explained_as_a_short(qtbot) -> None:
    window = _window(qtbot)
    circuit = Circuit.new(12.0)
    circuit.add_component(Ammeter("A1", "n_pos", "n_neg"))
    circuit.add_component(Resistor("R1", "n_pos", "n_neg", 10.0))

    window._replace_circuit(circuit)
    qtbot.waitUntil(lambda: "short circuit" in window.details.status_label.text(), timeout=3000)

    assert "A1" in window.details.status_label.text()
    assert "series" in window.details.status_label.text()


def test_a_shortened_auto_span_is_pointed_out(qtbot) -> None:
    window = _window(qtbot)
    circuit = Circuit.new(10.0)
    circuit.add_component(Resistor("R1", "n_pos", "n1", 0.01))
    circuit.add_component(Inductor("L1", "n1", "n2", 0.1))
    circuit.add_component(Capacitor("C1", "n2", "n_neg", 1e-6))
    window._replace_circuit(circuit)
    _solved(qtbot, window)

    assert window.analysis.span_note.isVisibleTo(window.analysis)

    window.analysis.span_edit.setText("200 s")
    window.analysis.span_edit.editingFinished.emit()
    qtbot.waitUntil(
        lambda: (
            window.current_result is not None
            and float(window.current_result.time[-1]) == pytest.approx(200.0)
        ),
        timeout=5000,
    )
    assert not window.analysis.span_note.isVisibleTo(window.analysis)


def test_new_parts_survive_saving_and_loading(tmp_path: Path) -> None:
    window_circuit = Circuit.starter_loop()
    stack = CircuitCommandStack(window_circuit)
    for kind, value in (("lamp", 12.0), ("battery", 6.0), ("voltmeter", 0.0), ("switch", 0.0)):
        stack.add_loose_component(kind, value, (100.0, 100.0))
    path = tmp_path / "parts.circuitcanvas"

    save_circuit(path, window_circuit)
    loaded = load_circuit(path)

    assert {component.kind.value for component in loaded.components.values()} == {
        "lamp",
        "battery",
        "voltmeter",
        "switch",
    }
    assert not loaded.components["S1"].closed
    # Two-letter prefixes keep counting after a load.
    assert loaded.next_id("LP") == "LP2"
    assert loaded.next_id("VM") == "VM2"


# ----- Autosave, recovery and recent files -------------------------------------------


def test_unsaved_work_is_autosaved_and_offered_back(qtbot, tmp_path: Path, monkeypatch) -> None:
    store = SessionStore(tmp_path)
    window = _window(qtbot, store=store, autosave_ms=60_000)
    window.add_component("lamp")
    window.autosave_now()
    assert store.pending_recovery() is not None

    # The app stopped without closing: a new window finds the copy.
    later = _window(qtbot, store=SessionStore(tmp_path), autosave_ms=60_000)
    monkeypatch.setattr(MainWindow, "_ask_recover", lambda self, recovery: True)

    assert later.offer_recovery()
    assert [component.kind.value for component in later.circuit.components.values()] == ["lamp"]
    assert later.has_unsaved_changes
    assert "Untitled" in later.windowTitle()


def test_declining_recovery_forgets_the_copy(qtbot, tmp_path: Path, monkeypatch) -> None:
    store = SessionStore(tmp_path)
    window = _window(qtbot, store=store, autosave_ms=60_000)
    window.add_component("lamp")
    window.autosave_now()
    monkeypatch.setattr(MainWindow, "_ask_recover", lambda self, recovery: False)

    assert not _window(qtbot, store=SessionStore(tmp_path)).offer_recovery()
    assert store.pending_recovery() is None


def test_saving_or_closing_removes_the_autosave(qtbot, tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "data")
    window = _window(qtbot, store=store, autosave_ms=60_000)
    window.add_component("lamp")
    window.autosave_now()

    assert window._write_circuit(tmp_path / "mine.circuitcanvas")
    assert store.pending_recovery() is None
    window.add_component("resistor")
    window.autosave_now()
    window.close()
    assert store.pending_recovery() is None


def test_opened_and_saved_files_are_listed_as_recent(qtbot, tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "data")
    window = _window(qtbot, store=store)
    first = tmp_path / "first.circuitcanvas"
    second = tmp_path / "second.circuitcanvas"
    save_circuit(first, Circuit.starter_loop())
    window._write_circuit(second)

    window.open_path(first)

    assert store.recent_files() == [first.resolve(), second.resolve()]
    window._rebuild_recent_menu()
    names = [action.text() for action in window.recent_menu.actions()]
    assert names[:2] == ["first.circuitcanvas", "second.circuitcanvas"]
    assert SessionStore(tmp_path / "data").recent_files() == store.recent_files()

    window._clear_recent()
    assert store.recent_files() == []


# ----- Fixes from the second review ---------------------------------------------------


def test_autosave_waits_while_the_recovery_question_is_open(
    qtbot, tmp_path: Path, monkeypatch
) -> None:
    store = SessionStore(tmp_path)
    window = _window(qtbot, store=store, autosave_ms=60_000)
    window.add_component("lamp")
    window.autosave_now()

    later = _window(qtbot, store=SessionStore(tmp_path), autosave_ms=20)
    assert not later.autosave_timer.isActive()

    def slow_answer(self, recovery) -> bool:
        # The student reads the question for a while; the timer must not fire.
        qtbot.wait(150)
        assert self.store.pending_recovery() is not None
        return True

    monkeypatch.setattr(MainWindow, "_ask_recover", slow_answer)
    assert later.offer_recovery()
    assert [part.kind.value for part in later.circuit.components.values()] == ["lamp"]
    assert later.autosave_timer.isActive()


def test_discarding_changes_forgets_the_autosave(qtbot, tmp_path: Path, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    store = SessionStore(tmp_path / "data")
    window = _window(qtbot, store=store, autosave_ms=60_000)
    window.add_component("lamp")
    window.autosave_now()
    other = tmp_path / "other.circuitcanvas"
    save_circuit(other, Circuit.starter_loop())
    monkeypatch.setattr(
        MainWindow, "_ask_save_changes", lambda self: QMessageBox.StandardButton.Discard
    )

    assert window.open_document(other)
    assert store.pending_recovery() is None


def test_a_second_copy_of_the_app_keeps_no_autosave(tmp_path: Path) -> None:
    from circuitcanvas.app import session_store

    first, lock = session_store(tmp_path)
    second, second_lock = session_store(tmp_path)

    assert lock is not None and second_lock is None
    assert first.autosave_path is not None
    assert second.autosave_path is None
    lock.unlock()


def test_reversing_a_battery_turns_it_against_the_main_one(qtbot) -> None:
    window = _window(qtbot)
    resistor = window.add_component("resistor")
    battery = window.add_component("battery")
    _solved(qtbot, window)
    assert float(window.current_result.branches[resistor].voltage[-1]) == pytest.approx(18.0)
    window.scene.select_only(battery)
    assert not window.inspector.reverse_button.isHidden()

    window.inspector.reverse_button.click()
    _solved(qtbot, window)

    assert float(window.current_result.branches[resistor].voltage[-1]) == pytest.approx(6.0)
    # The battery now takes energy: its current out of + is negative.
    assert float(window.current_result.branches[battery].current[-1]) < 0.0
    window.undo()
    _solved(qtbot, window)
    assert float(window.current_result.branches[resistor].voltage[-1]) == pytest.approx(18.0)


def test_recalculating_also_retires_the_equations_and_the_time_slider(qtbot, monkeypatch) -> None:
    window = _window(qtbot)
    resistor = window.add_component("resistor")
    _solved(qtbot, window)
    window.sidebar_tabs.setCurrentWidget(window.equations)
    assert window.time_bar.isEnabled()
    assert window.equations.tree.topLevelItemCount() > 0
    # Hold the next solve back, to look at the window while it is pending.
    monkeypatch.setattr(window.controller, "request", lambda revision, snapshot: None)

    window._update_value(resistor, 220.0)

    assert window.current_result is None
    assert not window.time_bar.isEnabled()
    assert window.equations.tree.topLevelItemCount() == 0
    assert window.view.banner.isHidden()


def test_moving_a_part_keeps_the_readings(qtbot) -> None:
    window = _window(qtbot)
    resistor = window.add_component("resistor")
    _solved(qtbot, window)
    result = window.current_result

    window.scene.rotate_component(resistor)

    assert window.current_result is result
    assert window.details.status_label.text() != "Recalculating…"


def test_an_ammeter_across_a_part_gets_a_note(qtbot) -> None:
    window = _window(qtbot)
    window.add_component("resistor")
    second = window.add_component("resistor")
    window.scene.duplicate_parallel(second, "ammeter")
    qtbot.waitUntil(lambda: "in series" in window.details.status_label.text(), timeout=3000)

    assert "A1 is connected across" in window.details.status_label.text()
    assert not window.view.banner.isHidden()
