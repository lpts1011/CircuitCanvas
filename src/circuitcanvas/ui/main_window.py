"""Main CircuitCanvas desktop window."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QGuiApplication,
    QKeySequence,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.domain.circuit import Circuit, CircuitSnapshot
from circuitcanvas.domain.components import Capacitor, Inductor, Switch, flip_time
from circuitcanvas.domain.layout import BATTERY_POSITION
from circuitcanvas.domain.phases import phases
from circuitcanvas.domain.serialization import CircuitFileError, load_circuit, save_circuit
from circuitcanvas.examples import EXAMPLES, Example, load_example
from circuitcanvas.formatting import format_si
from circuitcanvas.solver.equations import EquationLine, build_equation_report
from circuitcanvas.solver.results import BranchResult, SimulationResult
from circuitcanvas.solver.validation import Diagnostic
from circuitcanvas.solver.wire_flow import reconstruct_wire_flows
from circuitcanvas.study.notation import (
    NotationError,
    TypedCircuit,
    build_circuit,
    parse_circuit,
    write_circuit,
)
from circuitcanvas.study.worked import solve_by_hand

from .analysis_panel import AnalysisPanel
from .circuit_bar import CircuitBar
from .circuit_scene import CircuitScene
from .circuit_view import CircuitView
from .details_panel import DetailsPanel
from .equation_panel import EquationPanel
from .export import export_all_branches_csv, export_branch_csv, export_scene_png
from .goal_dialog import GoalDialog
from .help import ABOUT_HTML, QUICK_START_HTML, HelpDialog, shortcuts_html
from .icons import icon
from .inspector import ComponentInspector
from .messages import describe, describe_zero_readings
from .palette import ComponentPalette
from .playback import PlaybackController
from .report import export_solution_pdf
from .session_store import Recovery, SessionStore
from .simulation_controller import SimulationController
from .solution_html import solution_text
from .theme import KIND_NAMES
from .time_bar import TimeBar


class MainWindow(QMainWindow):
    """Canvas in the middle, components on the left, details on the right, graphs below."""

    #: How often unsaved work is copied to the autosave file.
    AUTOSAVE_MS = 30_000

    def __init__(
        self,
        *,
        debounce_ms: int | None = None,
        store: SessionStore | None = None,
        autosave_ms: int | None = None,
    ) -> None:
        super().__init__()
        # Recent files and autosave. Without a store nothing is written to disk.
        self.store = store if store is not None else SessionStore()
        #: A recovered autosave counts as unsaved work until it is saved.
        self._recovered = False
        self.setMinimumSize(1000, 640)
        self._fit_to_screen(1440, 900)
        self.circuit = Circuit.starter_loop(12.0)
        self.current_result: SimulationResult | None = None
        # The circuit as it was when ``current_result`` was solved. Edits made while
        # the next solve runs must not be mixed with the older numbers.
        self._result_snapshot: CircuitSnapshot | None = None
        self._requested_snapshot: CircuitSnapshot | None = None
        self.current_time_index = 0
        self._current_path: Path | None = None
        self._source_edit_session = 0
        self._untitled_name = "Untitled"
        self._help_dialog: HelpDialog | None = None
        self._goal_dialog: GoalDialog | None = None
        self._initial_fit_done = False

        self.scene = CircuitScene(self.circuit)
        self.view = CircuitView(self.scene)
        self.analysis = AnalysisPanel()
        self.circuit_bar = CircuitBar()
        self.component_palette = ComponentPalette()
        self.inspector = ComponentInspector()
        self.details = DetailsPanel(self.inspector)
        self.source_voltage = self.details.source_voltage
        self.status_label = self.details.status_label
        self.equations = EquationPanel()
        self.time_bar = TimeBar()
        self.controller = SimulationController(debounce_ms=debounce_ms, parent=self)
        self.playback = PlaybackController(self)

        self._build_actions()
        self._build_menus()
        self._build_toolbar()
        self._build_status_bar()
        self._build_layout()
        self._connect_signals()
        self._update_title()
        self.details.set_status("info", "Working out the circuit…")
        self.details.clear_readings(0)
        self._request_solve(self.circuit.revision, self.circuit.snapshot())

        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(self.AUTOSAVE_MS if autosave_ms is None else autosave_ms)
        self.autosave_timer.timeout.connect(self.autosave_now)
        # Work left by an earlier session must not be overwritten (or, as this
        # window is still clean, deleted) before the student is asked about it.
        self._recovery_settled = self.store.pending_recovery() is None
        if self._recovery_settled:
            self.autosave_timer.start()

    def _fit_to_screen(self, width: int, height: int) -> None:
        """Open at the preferred size, but never larger than the screen's free area."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(width, height)
            return
        available = screen.availableGeometry()
        size = QSize(min(width, available.width() - 24), min(height, available.height() - 24))
        self.resize(size)
        self.move(
            available.x() + (available.width() - self.width()) // 2,
            available.y() + (available.height() - self.height()) // 2,
        )

    # ----- Actions, toolbar, menus ------------------------------------------------------

    def _action(
        self,
        text: str,
        slot: Callable[[], object],
        tip: str,
        shortcuts: Sequence[QKeySequence | QKeySequence.StandardKey | str] = (),
        *,
        button_text: str | None = None,
        icon_name: str | None = None,
    ) -> QAction:
        """Create an action; ``text`` is the menu label, ``button_text`` the toolbar label."""
        action = QAction(text, self)
        if button_text is not None:
            action.setIconText(button_text)
        if icon_name is not None:
            action.setIcon(icon(icon_name))
        # Some standard keys have no binding on some platforms (e.g. Save As on Windows).
        keys: list[QKeySequence] = []
        for shortcut in shortcuts:
            key = QKeySequence(shortcut)
            if not key.isEmpty() and key not in keys:
                keys.append(key)
        action.setShortcuts(keys)
        if keys:
            hint = keys[0].toString(QKeySequence.SequenceFormat.NativeText)
            tip = f"{tip} ({hint})"
        action.setToolTip(tip)
        action.setStatusTip(tip)
        action.triggered.connect(slot)
        return action

    def _build_actions(self) -> None:
        standard = QKeySequence.StandardKey
        self.new_action = self._action(
            "New", self.reset_circuit, "Start a new circuit", [standard.New], icon_name="new"
        )
        self.open_action = self._action(
            "Open…",
            self.open_file,
            "Open a saved circuit",
            [standard.Open],
            button_text="Open",
            icon_name="open",
        )
        self.save_action = self._action(
            "Save", self.save_file, "Save the circuit", [standard.Save], icon_name="save"
        )
        self.save_as_action = self._action(
            "Save As…",
            self.save_file_as,
            "Save the circuit to a new file",
            [standard.SaveAs, "Ctrl+Shift+S"],
            button_text="Save As",
        )
        self.undo_action = self._action(
            "Undo", self.undo, "Undo the last edit", [standard.Undo], icon_name="undo"
        )
        self.redo_action = self._action(
            "Redo", self.redo, "Redo the last undone edit", [standard.Redo], icon_name="redo"
        )
        self.rotate_action = self._action(
            "Rotate",
            self.scene.rotate_selected,
            "Rotate the selected component 90°",
            ["R"],
            icon_name="rotate",
        )
        self.delete_action = self._action(
            "Delete",
            self._delete_selected,
            "Delete the selected components, wires, junctions, or bends",
            [QKeySequence(Qt.Key.Key_Delete), QKeySequence(Qt.Key.Key_Backspace)],
            icon_name="trash",
        )
        self.deselect_action = self._action(
            "Deselect", self._escape, "Stop drawing a wire, or deselect everything", ["Esc"]
        )
        self.play_action = self._action(
            "Play or Pause", self.time_bar.play_button.toggle, "Play or pause", ["Space"]
        )
        self.fit_action = self._action(
            "Fit View", self.view.fit_circuit, "Show the whole circuit", ["Ctrl+0"], icon_name="fit"
        )
        self.zoom_in_action = self._action(
            "Zoom In",
            self.view.zoom_in,
            "Zoom in",
            [standard.ZoomIn, "Ctrl+="],
            icon_name="zoom-in",
        )
        self.zoom_out_action = self._action(
            "Zoom Out", self.view.zoom_out, "Zoom out", [standard.ZoomOut], icon_name="zoom-out"
        )
        self.export_png_action = self._action(
            "Export Picture (PNG)…",
            self.export_png,
            "Save a picture of the circuit",
            button_text="Export PNG",
        )
        self.export_csv_action = self._action(
            "Export Data (CSV)…",
            self.export_csv,
            "Save the time-series data as a spreadsheet: the selected component, "
            "or every component when nothing is selected",
            button_text="Export CSV",
        )
        self.export_pdf_action = self._action(
            "Export Solution (PDF)…",
            self.export_pdf,
            "Save the circuit with its answers and worked steps",
        )
        self.copy_solution_action = self._action(
            "Copy Solution",
            self.copy_solution,
            "Copy the worked steps and answers as text",
            ["Ctrl+Shift+C"],
        )
        self.type_circuit_action = self._action(
            "Type a Circuit…",
            self.circuit_bar.focus_text,
            "Write the circuit as text, such as 12 V: 100 + (200 || 300)",
            ["Ctrl+L"],
        )
        self.tidy_action = self._action(
            "Tidy Layout", self.tidy_layout, "Redraw the circuit neatly, with the same parts"
        )
        self.find_value_action = self._action(
            "Find a Value…",
            self.find_value,
            "Work backwards: which value gives the current, voltage or power you want",
            ["Ctrl+F"],
        )
        self.quit_action = self._action(
            "Quit CircuitCanvas", self.close, "Quit CircuitCanvas", [standard.Quit]
        )
        self.quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.quick_start_action = self._action(
            "Quick Start Guide",
            self.show_quick_start,
            "How to build and read a circuit",
            [standard.HelpContents, "F1"],
            button_text="Help",
            icon_name="help",
        )
        self.shortcuts_action = self._action(
            "Keyboard Shortcuts", self.show_shortcuts, "Every shortcut and mouse gesture"
        )
        self.about_action = self._action(
            "About CircuitCanvas", self.show_about, "Version and license"
        )
        self.about_action.setMenuRole(QAction.MenuRole.AboutRole)
        # Shortcuts work anywhere in the window, whether or not a menu shows the action.
        self.addActions(self._all_actions())

    def _build_toolbar(self) -> None:
        self.toolbar = toolbar = QToolBar("Main")
        toolbar.setObjectName("mainToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(18, 18))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(toolbar)
        toolbar.addActions([self.new_action, self.open_action, self.save_action])
        toolbar.addSeparator()
        toolbar.addActions([self.undo_action, self.redo_action])
        toolbar.addSeparator()
        self.time_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(self.time_bar)
        toolbar.addSeparator()
        examples = QToolButton()
        examples.setText("Examples")
        examples.setIcon(icon("examples"))
        examples.setToolButtonStyle(toolbar.toolButtonStyle())
        examples.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        examples.setToolTip("Open an example circuit")
        examples.setMenu(self.examples_menu)
        toolbar.addWidget(examples)
        toolbar.addAction(self.quick_start_action)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        # Leave the scrubber, speed, Examples and Help accessible on small laptops.
        self.toolbar.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly
            if event.size().width() < 1160
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.state_label = QLabel()
        self.method_label = QLabel()
        self.samples_label = QLabel()
        self.solve_time_label = QLabel()
        self.solve_time_label.setToolTip("Time spent in the transient solver")
        # Hover hints and file confirmations temporarily replace the state.
        bar.addWidget(self.state_label, 1)
        for label in (self.method_label, self.samples_label, self.solve_time_label):
            label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
            bar.addPermanentWidget(label)

    def _update_status_bar(self, state: str) -> None:
        self.state_label.setText(state)
        result = self.current_result
        self.play_action.setEnabled(result is not None)
        for label in (self.method_label, self.samples_label, self.solve_time_label):
            label.setVisible(result is not None)
        if result is None:
            self.method_label.clear()
            self.samples_label.clear()
            self.solve_time_label.clear()
            return
        method = self.circuit.settings.method
        method_name = "Trapezoidal" if method == "trapezoidal" else "Backward Euler"
        self.method_label.setText(
            method_name
            + (
                " (adaptive)"
                if self.circuit.settings.adaptive and self._changes_with_time()
                else ""
            )
        )
        self.samples_label.setText(f"{len(result.time):,} samples")
        self.solve_time_label.setText(f"Solve {self.controller.last_solve_ms:.1f} ms")

    def _playing_changed(self, playing: bool) -> None:
        self.time_bar.set_playing(playing)
        if self.current_result is not None:
            self.state_label.setText("Playing" if playing else "Solved")

    def _build_menus(self) -> None:
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("&File")
        file_menu.addActions([self.new_action, self.open_action])
        self.recent_menu = file_menu.addMenu("Open Recent")
        self.recent_menu.aboutToShow.connect(self._rebuild_recent_menu)
        self._rebuild_recent_menu()
        self.examples_menu = file_menu.addMenu("Open Example")
        for example in EXAMPLES:
            action = self.examples_menu.addAction(example.title)
            action.setToolTip(example.description)
            action.setStatusTip(example.description)
            action.triggered.connect(
                lambda checked=False, chosen=example: self.open_example(chosen)
            )
        self.examples_menu.setToolTipsVisible(True)
        file_menu.addSeparator()
        file_menu.addActions([self.save_action, self.save_as_action])
        file_menu.addSeparator()
        file_menu.addActions(
            [self.export_pdf_action, self.export_png_action, self.export_csv_action]
        )
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        edit_menu = menu_bar.addMenu("&Edit")
        edit_menu.addActions([self.undo_action, self.redo_action])
        edit_menu.addSeparator()
        edit_menu.addActions([self.rotate_action, self.delete_action, self.deselect_action])
        edit_menu.addSeparator()
        edit_menu.addAction(self.copy_solution_action)

        view_menu = menu_bar.addMenu("&View")
        view_menu.addActions([self.zoom_in_action, self.zoom_out_action, self.fit_action])
        view_menu.addSeparator()
        view_menu.addAction(self.play_action)
        self.gpu_action = QAction("OpenGL waveform rendering", self)
        self.gpu_action.setCheckable(True)
        self.gpu_action.triggered.connect(self._toggle_gpu)
        view_menu.addAction(self.gpu_action)

        tools_menu = menu_bar.addMenu("&Tools")
        tools_menu.addActions([self.type_circuit_action, self.tidy_action])
        tools_menu.addSeparator()
        tools_menu.addAction(self.find_value_action)
        self.adaptive_action = QAction("Adaptive time steps", self)
        self.adaptive_action.setCheckable(True)
        self.adaptive_action.setChecked(self.circuit.settings.adaptive)
        self.adaptive_action.triggered.connect(self._set_adaptive)
        tools_menu.addAction(self.adaptive_action)

        help_menu = menu_bar.addMenu("&Help")
        help_menu.addActions([self.quick_start_action, self.shortcuts_action])
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    def _toggle_gpu(self, enabled: bool) -> None:
        if not self.analysis.set_gpu(enabled):
            self.gpu_action.setChecked(False)
            self.statusBar().showMessage("OpenGL unavailable. Using software rendering.", 5000)

    def _all_actions(self) -> list[QAction]:
        return [
            self.new_action,
            self.open_action,
            self.save_action,
            self.save_as_action,
            self.undo_action,
            self.redo_action,
            self.rotate_action,
            self.delete_action,
            self.deselect_action,
            self.play_action,
            self.type_circuit_action,
            self.find_value_action,
            self.copy_solution_action,
            self.zoom_in_action,
            self.zoom_out_action,
            self.fit_action,
            self.quick_start_action,
            self.quit_action,
        ]

    def _show_help(self, title: str, html: str) -> HelpDialog:
        if self._help_dialog is not None:
            self._help_dialog.close()
        self._help_dialog = HelpDialog(title, html, self)
        self._help_dialog.show()
        return self._help_dialog

    def show_quick_start(self) -> HelpDialog:
        return self._show_help("Quick Start Guide", QUICK_START_HTML)

    def show_shortcuts(self) -> HelpDialog:
        return self._show_help("Keyboard Shortcuts", shortcuts_html(self._all_actions()))

    def show_about(self) -> HelpDialog:
        return self._show_help("About CircuitCanvas", ABOUT_HTML)

    # ----- Layout -------------------------------------------------------------------------

    def _build_layout(self) -> None:
        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self.component_palette)

        self.center_split = QSplitter(Qt.Orientation.Vertical)
        self.center_split.setHandleWidth(4)
        self.center_split.setChildrenCollapsible(False)
        canvas = QWidget()
        canvas_layout = QVBoxLayout(canvas)
        canvas_layout.setContentsMargins(0, 0, 0, 0)
        canvas_layout.setSpacing(0)
        canvas_layout.addWidget(self.circuit_bar)
        canvas_layout.addWidget(self.view, 1)
        self.center_split.addWidget(canvas)
        # Two readable plots, their header and the numbers row, even on a 700 px screen.
        self.analysis.setMinimumHeight(270)
        self.center_split.addWidget(self.analysis)
        self.center_split.setStretchFactor(0, 3)
        self.center_split.setStretchFactor(1, 2)
        self.center_split.setSizes([460, 360])

        side = QWidget()
        side.setObjectName("sidePanel")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        side.setMinimumWidth(300)
        side.setMaximumWidth(400)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        self.sidebar_tabs = QTabWidget()
        self.sidebar_tabs.addTab(self.details, "Details")
        self.sidebar_tabs.addTab(self.equations, "Kirchhoff's laws")
        self.sidebar_tabs.setTabToolTip(0, "The circuit, or the component you selected")
        self.sidebar_tabs.setTabToolTip(
            1, "Kirchhoff's laws for this circuit, with the solved numbers filled in"
        )
        side_layout.addWidget(self.sidebar_tabs)

        self.main_split = QSplitter(Qt.Orientation.Horizontal)
        self.main_split.setHandleWidth(4)
        self.main_split.setChildrenCollapsible(False)
        self.main_split.addWidget(self.center_split)
        self.main_split.addWidget(side)
        self.main_split.setStretchFactor(0, 1)
        self.main_split.setSizes([1040, 320])
        root_layout.addWidget(self.main_split, 1)
        self.setCentralWidget(root)

    def _connect_signals(self) -> None:
        self.component_palette.component_clicked.connect(self.add_component)
        self.circuit_bar.build_requested.connect(self.build_typed)
        self.circuit_bar.find_requested.connect(self.find_value)
        self.analysis.steps.step_selected.connect(self.scene.highlight_parts)
        self.analysis.copy_requested.connect(self.copy_solution)
        self.analysis.pdf_requested.connect(self.export_pdf)
        self.scene.circuit_changed.connect(self._circuit_changed)
        self.scene.selection_changed.connect(self._selection_changed)
        self.scene.component_activated.connect(self.edit_component)
        self.scene.source_activated.connect(self._edit_source_voltage)
        self.scene.hint_requested.connect(lambda text: self.statusBar().showMessage(text, 6000))
        self.view.edit_requested.connect(self.edit_component)
        self.view.parallel_requested.connect(self._duplicate_parallel)
        self.inspector.value_changed.connect(self._update_value)
        self.inspector.value_adjusted.connect(self._adjust_value)
        self.inspector.flip_time_changed.connect(self._set_switch_time)
        self.inspector.delete_requested.connect(self._delete_component)
        self.inspector.rotate_requested.connect(self.scene.rotate_component)
        self.inspector.reverse_requested.connect(self.scene.reverse_component)
        self.inspector.parallel_requested.connect(self._duplicate_parallel)
        self.details.back_requested.connect(self.scene.clearSelection)
        self.inspector.slider.sliderReleased.connect(self.controller.flush)
        self.source_voltage.valueChanged.connect(self._source_changed)
        self.source_voltage.editingFinished.connect(self._end_source_edit)
        self.controller.result_ready.connect(self._apply_result)
        self.controller.diagnostics_ready.connect(self._apply_diagnostics)
        self.equations.equation_selected.connect(self._equation_selected)
        self.sidebar_tabs.currentChanged.connect(self._sidebar_tab_changed)
        self.time_bar.play_toggled.connect(self.playback.set_playing)
        self.time_bar.speed_changed.connect(self.playback.set_speed)
        self.time_bar.time_index_changed.connect(self._scrubbed)
        self.analysis.cursor_index_changed.connect(self._scrubbed)
        self.analysis.auto_span_requested.connect(self._use_auto_span)
        self.analysis.manual_span_requested.connect(self._use_manual_span)
        self.playback.playing_changed.connect(self._playing_changed)
        self.playback.animation_tick.connect(self.scene.advance_arrows)
        self.playback.time_index_changed.connect(self._show_time_index)

    # ----- Editing ----------------------------------------------------------------------

    def add_component(self, kind: str) -> str:
        """Add a component with one click, somewhere it has room, and keep it in view."""
        if self.circuit.wires:
            component_id = self.scene.add_component_in_series(kind)
            self.view.show_all_if_hidden()
            return component_id
        # No wire to join (every wire was deleted): put it beside the battery, clear
        # of anything already there, for the student to wire up.
        spot = self.scene.clear_loose_position(
            QPointF(BATTERY_POSITION[0] + 240.0, BATTERY_POSITION[1])
        )
        component_id = self.scene.insert_component_at(kind, spot)
        self.view.show_all_if_hidden()
        return component_id

    # ----- Typing a circuit, tidying, and working backwards -----------------------------

    def build_typed(self, typed: TypedCircuit) -> None:
        """Draw a typed circuit in place of the current one, as one undoable edit."""
        circuit = build_circuit(typed, self.circuit.source.voltage, self.circuit.settings)
        self.scene.clearSelection()
        self.scene.command_stack.replace_contents(circuit)
        self._end_source_edit()
        self._sync_source_control()
        self.scene.rebuild()
        self.view.fit_circuit()
        self.view.setFocus()
        self._circuit_changed(self.circuit.revision)

    def tidy_layout(self) -> None:
        text = write_circuit(self.circuit.snapshot())
        if text is None:
            self.statusBar().showMessage(
                "Only circuits made of series and parallel parts can be tidied.", 6000
            )
            return
        try:
            typed = parse_circuit(text)
        except NotationError as problem:  # More parts than a typed circuit may have, say.
            self.statusBar().showMessage(f"Cannot tidy this circuit. {problem}", 6000)
            return
        self.build_typed(typed)

    def find_value(self) -> None:
        if self.current_result is None or not self.circuit.components:
            self.statusBar().showMessage("Complete the circuit first, then find a value.", 6000)
            return
        if self._goal_dialog is not None:
            self._goal_dialog.close()
        stages = phases(self.circuit.snapshot())
        note = (
            f"This is about the circuit as it starts, before {stages[1].cause.split()[0]} flips."
            if len(stages) > 1
            else ""
        )
        dialog = GoalDialog(stages[0].snapshot, self.scene.selected_component_id(), self, note)
        dialog.value_chosen.connect(self._use_found_value)
        self._goal_dialog = dialog
        # Blocks edits to the circuit it is about, but returns at once.
        dialog.open()

    def _use_found_value(self, name: str, value: float) -> None:
        if name == self.circuit.source.id:
            self._end_source_edit()
            self._source_changed(value)
            self._end_source_edit()
            self._sync_source_control()
        else:
            self._update_value(name, value)
            self._selection_changed(self.scene.selected_component_id() or "")

    def _refresh_solution(self) -> None:
        snapshot = self._result_snapshot
        if snapshot is None:
            return
        self.analysis.defer_solution(
            lambda: solve_by_hand(snapshot), dynamic=self._changes_with_time()
        )

    def _changes_with_time(self) -> bool:
        """Only capacitors, inductors and switches that flip make anything vary."""
        return any(
            isinstance(part, Capacitor | Inductor) or flip_time(part) is not None
            for part in self.circuit.components.values()
        )

    def copy_solution(self) -> None:
        solution = self.analysis.ensure_solution() if self.current_result is not None else None
        if self.current_result is None or solution is None:
            self.statusBar().showMessage("There is no worked solution to copy.", 6000)
            return
        QGuiApplication.clipboard().setText(
            solution_text(solution, write_circuit(self.circuit.snapshot()))
        )
        self.statusBar().showMessage("Copied the steps and answers.", 4000)

    def _request_solve(self, revision: int, snapshot: CircuitSnapshot, delay: int = 0) -> None:
        """Ask for a new solve, remembering exactly which snapshot it is for."""
        self.circuit_bar.show_circuit(write_circuit(snapshot), empty=not snapshot.components)
        self._update_status_bar("Solving…")
        self._requested_snapshot = snapshot
        if delay:
            self.controller.request(revision, snapshot, delay=delay)
        else:
            self.controller.request(revision, snapshot)

    def _circuit_changed(self, revision: int, *, delay: int = 0) -> None:
        self.circuit = self.scene.circuit
        self._update_title()
        snapshot = self.circuit.snapshot()
        if (
            self.current_result is not None
            and self._result_snapshot is not None
            and snapshot.same_electrics(self._result_snapshot)
        ):
            # Moved, rotated or rerouted: the numbers still hold, so keep them
            # (and keep playing) instead of blanking everything for a re-solve.
            self._result_snapshot = snapshot
            self._show_time_index(self.current_time_index)
            return
        self._show_recalculating()
        self._request_solve(revision, snapshot, delay)

    def _show_recalculating(self) -> None:
        """Retire the numbers of the circuit as it was until the edited one is solved.

        Readings, status and playback belong to one circuit; showing R1's current
        under a just-added C1, or "solved" for a circuit nobody has solved yet,
        would teach the wrong thing.
        """
        if self.current_result is None:
            return
        self.current_result = None
        self._result_snapshot = None
        self.playback.set_playing(False)
        self.scene.clear_results()
        self.time_bar.clear()
        self.equations.clear()
        self.view.hide_banner()
        self.details.set_status("info", "Recalculating…")
        self.details.clear_readings(len(self.circuit.components), "Recalculating…")
        self.analysis.set_stale("Recalculating…")

    def _selection_changed(self, component_id: str) -> None:
        component = self.circuit.components.get(component_id)
        if component is None:
            self.inspector.clear_component()
            self.details.show_overview()
        else:
            self.inspector.set_component(component)
            self.details.show_component(component)
            self.equations.reveal_component(component_id)
        self._refresh_graph()
        self._update_readings()

    def edit_component(self, component_id: str) -> None:
        """Select a component and put the cursor in its value field (a switch flips)."""
        if component_id not in self.scene.component_items:
            return
        component = self.circuit.components[component_id]
        self.scene.select_only(component_id)
        if isinstance(component, Switch):
            self._update_value(component_id, 0.0 if component.closed else 1.0)
            return
        self.sidebar_tabs.setCurrentWidget(self.details)
        self.inspector.focus_value()

    def _escape(self) -> None:
        if self.scene.drawing_wire:
            self.scene.cancel_wire()
        else:
            self.scene.clearSelection()

    def _edit_source_voltage(self) -> None:
        self.scene.clearSelection()
        self.sidebar_tabs.setCurrentWidget(self.details)
        self.source_voltage.setFocus(Qt.FocusReason.OtherFocusReason)
        self.source_voltage.selectAll()

    def _equations_visible(self) -> bool:
        return self.sidebar_tabs.currentWidget() is self.equations

    def _equation_selected(self, line: EquationLine | None) -> None:
        # Outline an equation's elements only while the user is reading equations.
        self.scene.highlight_equation(line if self._equations_visible() else None)

    def _sidebar_tab_changed(self, _index: int) -> None:
        if self._equations_visible():
            self._refresh_equations()
        self._equation_selected(self.equations.current_line())

    def _refresh_part(self, component_id: str, *, dragging: bool = False) -> None:
        item = self.scene.component_items.get(component_id)
        if item is None:
            self.scene.rebuild()
            return
        component = self.circuit.components[component_id]
        item.component = component
        item.update()
        if item.isSelected():
            if dragging:
                self.inspector.component = component
            else:
                self.inspector.set_component(component)
            self.details.show_component(component)

    def _update_value(self, component_id: str, value: float) -> None:
        self.scene.command_stack.update_value(component_id, value)
        self._refresh_part(component_id)
        self._circuit_changed(self.circuit.revision)

    def _set_switch_time(self, component_id: str, flips_at: float | None) -> None:
        self.scene.command_stack.set_switch_time(component_id, flips_at)
        self.scene.rebuild()
        self._circuit_changed(self.circuit.revision)

    def _adjust_value(self, component_id: str, value: float, session: int) -> None:
        """Apply a slider move; one continuous drag becomes one undo step."""
        self.scene.command_stack.update_value(
            component_id, value, merge_key=("value", component_id, session)
        )
        self._refresh_part(component_id, dragging=True)
        self._circuit_changed(self.circuit.revision, delay=16)

    def _delete_component(self, component_id: str) -> None:
        self.scene.command_stack.delete(component_id)
        self.inspector.clear_component()
        self.scene.rebuild()
        self._circuit_changed(self.circuit.revision)

    def _delete_selected(self) -> None:
        self.scene.delete_selected()

    def _duplicate_parallel(self, component_id: str) -> None:
        if self.scene.uses_free_wiring():
            self.scene.duplicate_parallel(component_id)
            self.view.show_all_if_hidden()
            return
        component = self.circuit.components[component_id]
        self.scene.insert_unwired_component(component.kind, parallel_to=component_id)

    def _source_changed(self, voltage: float) -> None:
        # Typing "17" fires 1 then 17; arrow clicks fire repeatedly. Merge them
        # into one undo step until the field finishes editing.
        self.scene.command_stack.set_source_voltage(
            voltage, merge_key=("source", self._source_edit_session)
        )
        if self.scene.battery_item is not None:
            self.scene.battery_item.set_voltage(voltage)
        self._circuit_changed(self.circuit.revision, delay=80)

    def _end_source_edit(self) -> None:
        self._source_edit_session += 1
        self.controller.flush()

    def _sync_source_control(self) -> None:
        """Show the circuit's battery voltage and time-span mode after undo, redo, or open."""
        self.source_voltage.blockSignals(True)
        self.source_voltage.setValue(self.circuit.source.voltage)
        self.source_voltage.blockSignals(False)
        settings = self.circuit.settings
        self.adaptive_action.setChecked(settings.adaptive)
        # In auto mode the real span arrives with the next result.
        span = self.analysis.time_span if settings.auto_duration else settings.duration
        self.analysis.show_time_span(span, auto=settings.auto_duration)

    def _set_adaptive(self, enabled: bool) -> None:
        settings = replace(self.circuit.settings, adaptive=enabled)
        self.scene.command_stack.set_simulation_settings(settings)
        self._circuit_changed(self.circuit.revision)

    def _use_auto_span(self) -> None:
        settings = self.circuit.settings
        if settings.auto_duration:
            return
        self.scene.command_stack.set_simulation_settings(replace(settings, auto_duration=True))
        self._circuit_changed(self.circuit.revision)

    def _use_manual_span(self, seconds: float) -> None:
        settings = self.circuit.settings
        if not settings.auto_duration and math.isclose(settings.duration, seconds):
            return
        self.scene.command_stack.set_simulation_settings(
            replace(settings, duration=seconds, auto_duration=False)
        )
        self._circuit_changed(self.circuit.revision)

    # ----- Results ----------------------------------------------------------------------

    def _apply_result(self, revision: int, result: SimulationResult) -> None:
        if revision != self.circuit.revision or self._requested_snapshot is None:
            return
        self.current_result = result
        self._result_snapshot = self._requested_snapshot
        self._update_status_bar("Solved")
        index = len(result.time) - 1
        self.playback.set_timeline(
            samples=len(result.time),
            duration=float(result.time[-1]),
            times=result.time if self.circuit.settings.adaptive else None,
        )
        self.time_bar.set_timeline(result.time)
        self.analysis.show_time_span(
            float(result.time[-1]),
            auto=self.circuit.settings.auto_duration,
            shortened=bool(result.metrics.get("span_shortened", 0.0)),
        )
        self.scene.set_problem_components(())
        solved = "✓ Circuit solved. " + (
            "Press <b>Play</b> or drag the time slider to watch it change."
            if self._changes_with_time()
            else "<b>Steps</b>, below the circuit, shows how to work it out by hand."
        )
        stages = phases(self._result_snapshot)
        self.analysis.set_flips(
            [(stage.start, stage.cause) for stage in stages[1:] if stage.start < result.time[-1]]
        )
        later = [
            f"{stage.cause} at {format_si(stage.start, 's')}"
            + ("" if stage.start < result.time[-1] else ", after the end of the time span")
            for stage in stages[1:]
        ]
        if later:
            solved += f"<br><br>{'; '.join(later)}. Move the slider to compare before and after."
        note = describe_zero_readings(self.circuit.snapshot())
        if note:
            # Solved, but a zero reading with no explanation looks like a bug.
            self.view.show_banner("info", note)
            self.details.set_status("info", f"{solved}<br><br>ℹ {note}")
        else:
            self.view.hide_banner()
            self.details.set_status("ok", solved)
        self._refresh_graph()
        self._refresh_solution()
        self._show_time_index(index)
        if not self._equations_visible():
            self._refresh_equations()

    def _apply_diagnostics(self, revision: int, diagnostics: tuple[Diagnostic, ...]) -> None:
        if revision != self.circuit.revision:
            return
        problem = describe(diagnostics[0], has_components=bool(self.circuit.components))
        self.current_result = None
        self._result_snapshot = None
        self.playback.set_playing(False)
        self.time_bar.clear()
        self.equations.clear()
        self.scene.clear_results()
        self.scene.set_problem_components(problem.component_ids)
        if problem.show_on_canvas:
            self.view.show_banner(problem.kind, problem.text)
            self.view.reveal(problem.component_ids)
        else:
            self.view.hide_banner()
        mark = "⚠ " if problem.kind == "problem" else ""
        self._update_status_bar("Check circuit" if problem.kind == "problem" else "Ready")
        self.details.set_status(problem.kind, mark + problem.text)
        self.details.clear_readings(
            len(self.circuit.components), "No readings until the circuit is complete"
        )
        self.analysis.show_placeholder(
            "Graphs appear here once the circuit is complete."
            if self.circuit.components
            else "Add a component to see how it behaves over time."
        )

    def _scrubbed(self, index: int) -> None:
        """The user picked a moment on the time slider or a graph."""
        self.playback.seek(index)
        self._show_time_index(index)

    def _show_time_index(self, index: int) -> None:
        result = self.current_result
        if result is None:
            return
        index = max(0, min(index, len(result.time) - 1))
        self.current_time_index = index
        self.time_bar.set_index(index)
        self.analysis.set_cursor_index(index)
        self.scene.set_result(result, index)
        snapshot = self._result_snapshot
        if snapshot is None:
            return
        flows = reconstruct_wire_flows(snapshot, result, index)
        self.scene.set_wire_currents(dict(flows.currents))
        if self._equations_visible():
            self._refresh_equations()
        self._update_readings()

    def _refresh_equations(self) -> None:
        if self.current_result is not None and self._result_snapshot is not None:
            self.equations.set_report(
                build_equation_report(
                    self._result_snapshot, self.current_result, self.current_time_index
                )
            )

    def _battery_series(self, result: SimulationResult) -> BranchResult:
        """The battery as a branch: positive current and power while it delivers energy."""
        voltage = np.full_like(result.time, self.circuit.source.voltage)
        voltage[0] = 0.0
        current = -np.asarray(result.source_current)
        power = -np.asarray(result.source_power)
        return BranchResult(voltage, current, power, np.zeros_like(result.time))

    def _refresh_graph(self) -> None:
        result = self.current_result
        if result is None:
            return
        selected = self.scene.selected_component_id()
        if selected is not None and selected in result.branches:
            kind = KIND_NAMES[self.circuit.components[selected].kind.value].lower()
            self.analysis.set_branch(
                selected,
                result.time,
                result.branches[selected],
                title=f"{selected} ({kind}) over time",
            )
        else:
            self.analysis.set_branch(
                "Battery",
                result.time,
                self._battery_series(result),
                title="Battery over time",
            )
        self.analysis.set_cursor_index(self.current_time_index)

    def _moment_text(self) -> str:
        result = self.current_result
        if result is None:
            return ""
        index = self.current_time_index
        if not self._changes_with_time():
            return "The same at every moment"
        moment = f"At t = {format_si(float(result.time[index]), 's', digits=3)}"
        return moment + (" (end of the time span)" if index == len(result.time) - 1 else "")

    def _update_readings(self) -> None:
        result = self.current_result
        if result is None:
            return
        index = max(0, min(self.current_time_index, len(result.time) - 1))
        when = self._moment_text()
        selected = self.scene.selected_component_id()
        if selected is not None and selected in result.branches:
            branch = result.branches[selected]
            self.details.set_component_readings(
                when,
                format_si(float(branch.voltage[index]), "V"),
                format_si(float(branch.current[index]), "A"),
                format_si(float(branch.power[index]), "W"),
                format_si(float(branch.energy[index]), "J"),
            )
        solution = self.analysis.steps.solution
        energy = sum(float(branch.energy[index]) for branch in result.branches.values())
        self.details.set_circuit_readings(
            when,
            format_si(-float(result.source_current[index]), "A"),
            format_si(-float(result.source_power[index]), "W"),
            format_si(energy, "J"),
            len(self.circuit.components),
            resistance=(
                None
                if solution is None or not solution.resistive
                else format_si(solution.equivalent_resistance, "Ω")
                if solution.equivalent_resistance is not None
                else "—"
            ),
        )

    def undo(self) -> None:
        if self.scene.command_stack.undo():
            self._end_source_edit()
            self._sync_source_control()
            self.scene.rebuild()
            self._circuit_changed(self.circuit.revision)

    def redo(self) -> None:
        if self.scene.command_stack.redo():
            self._end_source_edit()
            self._sync_source_control()
            self.scene.rebuild()
            self._circuit_changed(self.circuit.revision)

    # ----- Documents: new, open, save, close -------------------------------------

    @property
    def has_unsaved_changes(self) -> bool:
        return self._recovered or not self.scene.command_stack.is_clean

    # ----- Recent files and autosave ------------------------------------------------

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        recent = self.store.recent_files()
        for path in recent:
            action = self.recent_menu.addAction(path.name)
            action.setToolTip(str(path))
            action.setStatusTip(str(path))
            action.triggered.connect(lambda checked=False, chosen=path: self.open_recent(chosen))
        if not recent:
            empty = self.recent_menu.addAction("No recent files")
            empty.setEnabled(False)
            return
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("Clear Recent Files", self._clear_recent)
        self.recent_menu.setToolTipsVisible(True)

    def _clear_recent(self) -> None:
        self.store.clear_recent()
        self._rebuild_recent_menu()

    def open_recent(self, path: Path) -> bool:
        if not path.exists():
            QMessageBox.warning(self, "File not found", f"{path} is no longer there.")
            self._rebuild_recent_menu()
            return False
        return self.open_document(path)

    def _document_name(self) -> str:
        return self._current_path.name if self._current_path is not None else self._untitled_name

    def autosave_now(self) -> None:
        """Copy unsaved work aside, so a crash or flat battery loses a minute at most."""
        if not self._recovery_settled:
            return  # The earlier session's copy is still waiting for an answer.
        if self.has_unsaved_changes:
            self.store.write_autosave(self.circuit, self._current_path, self._document_name())
        else:
            self.store.clear_autosave()

    def _ask_recover(self, recovery: Recovery) -> bool:
        """Ask whether to restore unsaved work. Tests replace this to avoid a dialog."""
        answer = QMessageBox.question(
            self,
            "Recover unsaved work?",
            f"CircuitCanvas closed before you saved {recovery.name}.\n\n"
            "Do you want to continue where you left off?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    def offer_recovery(self) -> bool:
        """At start-up, offer back the work an earlier session never saved."""
        try:
            return self._offer_recovery()
        finally:
            self._recovery_settled = True
            if not self.autosave_timer.isActive():
                self.autosave_timer.start()

    def _offer_recovery(self) -> bool:
        recovery = self.store.pending_recovery()
        if recovery is None:
            return False
        if not self._ask_recover(recovery):
            self.store.clear_autosave()
            return False
        try:
            circuit = load_circuit(recovery.autosave)
        except CircuitFileError:
            self.store.clear_autosave()
            return False
        self._replace_circuit(circuit)
        self._current_path = recovery.source
        self._untitled_name = recovery.name
        self._recovered = True
        self._update_title()
        self.statusBar().showMessage("Recovered your unsaved work. Save it to keep it.", 8000)
        return True

    def _update_title(self) -> None:
        name = self._current_path.name if self._current_path is not None else self._untitled_name
        self.setWindowTitle(f"{name}[*] — CircuitCanvas")
        self.setWindowModified(self.has_unsaved_changes)

    def _ask_save_changes(self) -> QMessageBox.StandardButton:
        """Ask whether to keep unsaved edits. Tests replace this to avoid a modal dialog."""
        name = self._current_path.name if self._current_path is not None else "this circuit"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unsaved changes")
        box.setText(f"Do you want to save the changes to {name}?")
        box.setInformativeText("Your changes will be lost if you don't save them.")
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        return QMessageBox.StandardButton(box.exec())

    def _confirm_discard_changes(self) -> bool:
        """Return True when it is safe to replace or close the current circuit."""
        if not self.has_unsaved_changes:
            return True
        answer = self._ask_save_changes()
        if answer == QMessageBox.StandardButton.Save:
            return self.save_file()
        if answer == QMessageBox.StandardButton.Discard:
            # Thrown away on purpose: a crash now must not offer it back.
            if self._recovery_settled:
                self.store.clear_autosave()
            return True
        return False

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._confirm_discard_changes():
            self.playback.set_playing(False)
            self.autosave_timer.stop()
            # Closed on purpose, saved or discarded: nothing left to recover.
            self.store.clear_autosave()
            event.accept()
        else:
            event.ignore()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._initial_fit_done:
            self._initial_fit_done = True
            # Wait for the splitters to settle so the fit uses the final canvas size.
            QTimer.singleShot(0, self.view, self.view.fit_circuit)
            # Not the text field, or single-key shortcuts such as R would be typed there.
            self.view.setFocus()

    def reset_circuit(self) -> None:
        if not self._confirm_discard_changes():
            return
        self._current_path = None
        self._untitled_name = "Untitled"
        self._replace_circuit(Circuit.starter_loop(self.source_voltage.value()))

    def _replace_circuit(self, circuit: Circuit) -> None:
        self._recovered = False
        self.circuit = circuit
        self.details.clear_readings(len(circuit.components), "Recalculating…")
        self.details.set_status("info", "Recalculating…")
        self.current_result = None
        self._result_snapshot = None
        self.playback.set_playing(False)
        self.scene.replace_circuit(circuit)
        self.inspector.clear_component()
        self.details.show_overview()
        self.analysis.clear()
        self.time_bar.clear()
        self.view.hide_banner()
        self.equations.clear()
        self._end_source_edit()
        self._sync_source_control()
        self.view.fit_circuit()
        self._update_title()
        self._request_solve(circuit.revision, circuit.snapshot())

    def save_file(self) -> bool:
        """Save to the current file, asking for a name the first time. Returns success."""
        if self._current_path is None:
            return self.save_file_as()
        return self._write_circuit(self._current_path)

    def save_file_as(self) -> bool:
        suggested = (
            str(self._current_path.with_suffix(".circuitcanvas"))
            if self._current_path is not None
            else "circuit.circuitcanvas"
        )
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save circuit", suggested, "CircuitCanvas (*.circuitcanvas)"
        )
        if not filename:
            return False
        path = Path(filename)
        if not path.suffix:
            path = path.with_suffix(".circuitcanvas")
        return self._write_circuit(path)

    def _write_circuit(self, path: Path) -> bool:
        try:
            save_circuit(path, self.circuit)
        except OSError as exc:
            QMessageBox.warning(
                self, "Could not save circuit", f"CircuitCanvas could not write {path}:\n{exc}"
            )
            return False
        self._current_path = path
        self._recovered = False
        self.scene.command_stack.mark_clean()
        self.store.add_recent(path)
        self.store.clear_autosave()
        self._update_title()
        self.statusBar().showMessage(f"Saved {path.name}", 4000)
        return True

    def open_file(self) -> None:
        if not self._confirm_discard_changes():
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open circuit", "", "CircuitCanvas (*.circuitcanvas *.json)"
        )
        if filename:
            self.open_path(Path(filename))

    def open_example(self, example: Example) -> bool:
        """Open a bundled example as an untitled copy, so Save never overwrites it."""
        if not self._confirm_discard_changes():
            return False
        try:
            circuit = load_example(example)
        except CircuitFileError as exc:
            QMessageBox.warning(self, "Could not open example", str(exc))
            return False
        self._current_path = None
        self._untitled_name = f"{example.title} (example)"
        self._replace_circuit(circuit)
        # Keep longer explanations legible beside the permanent solver readouts.
        self.statusBar().showMessage(f"Opened {example.title}", 3000)
        return True

    def open_document(self, path: Path) -> bool:
        """Open a file chosen outside the app (Finder, command line), asking to save first."""
        if not self._confirm_discard_changes():
            return False
        return self.open_path(path)

    def open_path(self, path: Path) -> bool:
        try:
            circuit = load_circuit(path)
        except CircuitFileError as exc:
            QMessageBox.warning(self, "Could not open circuit", str(exc))
            return False
        self._replace_circuit(circuit)
        self._current_path = path
        self.store.add_recent(path)
        self._update_title()
        return True

    # ----- Exports ----------------------------------------------------------------

    def export_png(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export circuit image", "circuit.png", "PNG image (*.png)"
        )
        if not filename:
            return
        try:
            export_scene_png(filename, self.scene)
        except OSError as exc:
            QMessageBox.warning(self, "Could not export image", str(exc))
            return
        self.statusBar().showMessage(f"Exported {Path(filename).name}", 4000)

    def export_pdf(self) -> None:
        solution = self.analysis.ensure_solution() if self.current_result is not None else None
        if self.current_result is None or solution is None:
            QMessageBox.information(
                self,
                "No worked solution",
                "There are no steps to export for this circuit. Complete it first; circuits "
                "with several capacitors or inductors have graphs instead of steps.",
            )
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export solution", "solution.pdf", "PDF document (*.pdf)"
        )
        if not filename:
            return
        # The picture should show the circuit, not what happens to be selected.
        self.scene.clearSelection()
        self.scene.highlight_parts(())
        name = Path(self._document_name()).stem
        try:
            export_solution_pdf(
                filename,
                self.scene,
                solution,
                title="Circuit solution" if name.startswith("Untitled") else name,
                typed=write_circuit(self.circuit.snapshot()),
            )
        except OSError as exc:
            QMessageBox.warning(self, "Could not export solution", str(exc))
            return
        self.statusBar().showMessage(f"Exported {Path(filename).name}", 4000)

    def export_csv(self) -> None:
        """Export the selected component's data, or every component when none is selected."""
        result = self.current_result
        if result is None:
            QMessageBox.information(
                self,
                "Nothing to export yet",
                "The circuit has no result yet. Follow the message above the circuit "
                "to complete it, then export again.",
            )
            return
        selected = self.scene.selected_component_id()
        default_name = f"{selected}.csv" if selected is not None else "circuit-data.csv"
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export transient data", default_name, "CSV data (*.csv)"
        )
        if not filename:
            return
        try:
            if selected is not None:
                export_branch_csv(filename, result, selected)
            else:
                export_all_branches_csv(filename, result)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not export data", str(exc))
            return
        self.statusBar().showMessage(f"Exported {Path(filename).name}", 4000)
