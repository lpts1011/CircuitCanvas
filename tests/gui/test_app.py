from pathlib import Path

from PySide6.QtGui import QFileOpenEvent
from PySide6.QtWidgets import QApplication

from circuitcanvas.app import (
    FileOpenHandler,
    application_icon,
    configure_application,
    paths_from_arguments,
)
from circuitcanvas.domain.serialization import save_circuit
from circuitcanvas.examples import EXAMPLES, load_example


def _saved_example(tmp_path: Path) -> Path:
    path = tmp_path / "rc.circuitcanvas"
    save_circuit(path, load_example(next(e for e in EXAMPLES if e.filename == "rc-charge.json")))
    return path


def test_application_icon_is_bundled(qapp) -> None:
    icon = application_icon()

    assert not icon.isNull()
    configure_application(qapp)
    assert not qapp.windowIcon().isNull()


def test_command_line_paths_skip_macos_process_serial_number() -> None:
    arguments = ["CircuitCanvas", "-psn_0_12345", "my circuit.circuitcanvas"]

    assert paths_from_arguments(arguments) == [Path("my circuit.circuitcanvas")]


def test_finder_file_open_event_opens_the_circuit(qtbot, tmp_path) -> None:
    from circuitcanvas.ui.main_window import MainWindow

    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    handler = FileOpenHandler(window)
    path = _saved_example(tmp_path)

    QApplication.instance().installEventFilter(handler)
    try:
        QApplication.sendEvent(QApplication.instance(), QFileOpenEvent(str(path)))
    finally:
        QApplication.instance().removeEventFilter(handler)

    assert set(window.circuit.components) == {"R1", "C1"}
    assert window.windowTitle().startswith("rc.circuitcanvas")


def test_open_document_respects_cancel_on_unsaved_changes(qtbot, tmp_path, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    from circuitcanvas.ui.main_window import MainWindow

    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    component_id = window.add_component("inductor")
    monkeypatch.setattr(window, "_ask_save_changes", lambda: QMessageBox.StandardButton.Cancel)

    assert not window.open_document(_saved_example(tmp_path))

    assert component_id in window.circuit.components


def test_classic_desktop_keeps_the_toolbar_accessible_on_small_screens(qapp, qtbot) -> None:
    from PySide6.QtGui import QFont, QPalette
    from PySide6.QtWidgets import QToolButton

    from circuitcanvas.ui.main_window import MainWindow

    configure_application(qapp)
    assert qapp.font().family() == "Courier New"
    assert qapp.font().styleHint() == QFont.StyleHint.TypeWriter
    assert qapp.palette().color(QPalette.ColorRole.Window).name() == "#c0c0c0"
    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    window.resize(1024, 700)
    window.show()
    qtbot.waitExposed(window)
    examples = next(
        button for button in window.toolbar.findChildren(QToolButton) if button.text() == "Examples"
    )
    assert examples.menu() is window.examples_menu
    assert examples.isVisible()
    assert window.toolbar.widgetForAction(window.quick_start_action).isVisible()
    assert window.time_bar.speed.isVisible()
    assert window.time_bar.slider.width() >= 100
    assert all(button.isVisible() for button in window.component_palette.buttons.values())


def test_status_tracks_playback_and_retires_readings_on_open(qtbot) -> None:
    from circuitcanvas.ui.main_window import MainWindow

    window = MainWindow(debounce_ms=0)
    qtbot.addWidget(window)
    window.open_example(EXAMPLES[0])
    qtbot.waitUntil(lambda: window.current_result is not None)
    assert window.state_label.text() == "Solved"
    assert window.method_label.text() == "Trapezoidal"
    assert window.samples_label.text() == f"{len(window.current_result.time):,} samples"
    assert window.solve_time_label.text().endswith(" ms")
    window.time_bar.play_button.click()
    assert window.state_label.text() == "Playing"

    window.controller.timer.setInterval(10_000)
    window.open_example(EXAMPLES[1])
    assert window.state_label.text() == "Solving…"
    assert not window.play_action.isEnabled()
    assert window.method_label.text() == window.solve_time_label.text() == ""
    assert window.details.battery_current.value.text() == "—"
    assert "Recalculating" in window.status_label.text()
