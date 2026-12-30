"""Graphs of voltage and current over time, with a time cursor, plus the data table."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import cast

import numpy as np
import pyqtgraph as pg  # type: ignore[import-untyped]
from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QOpenGLContext, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.formatting import format_si, parse_quantity
from circuitcanvas.solver.results import BranchResult
from circuitcanvas.study.worked import WorkedSolution

from .steps_view import StepsView
from .theme import (
    BORDER,
    CURRENT,
    DANGER,
    INFO_TEXT,
    SURFACE,
    TEXT,
    TEXT_MUTED,
    TEXT_SECONDARY,
    VOLTAGE,
    WINDOW,
)

_INVALID_INDEX = QModelIndex()


class TransientTableModel(QAbstractTableModel):
    HEADERS = ("Time", "Voltage", "Current", "Power", "Energy")
    UNITS = ("s", "V", "A", "W", "J")

    def __init__(self) -> None:
        super().__init__()
        self._columns = [np.array([], dtype=float) for _ in self.HEADERS]

    def set_data(self, time: np.ndarray, branch: BranchResult) -> None:
        self.beginResetModel()
        self._columns = [time, branch.voltage, branch.current, branch.power, branch.energy]
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._columns[0])

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        value = float(self._columns[index.column()][index.row()])
        return format_si(value, self.UNITS[index.column()], digits=6)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object | None:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.HEADERS[section]
        return cast(object, super().headerData(section, orientation, role))


class _ElidedLabel(QLabel):
    """A one-line label that ends in "…" when narrower than its text; the tooltip has it all."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt naming
        del event
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        elided = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, rect.width()
        )
        painter.drawText(rect, int(self.alignment()), elided)


def _styled_plot(plot: pg.PlotItem, label: str, units: str, color: str) -> None:
    plot.showGrid(x=True, y=True, alpha=0.32)
    plot.setMenuEnabled(False)
    plot.hideButtons()
    plot.setMouseEnabled(x=False, y=False)
    # The name floats in the plot's top-left corner instead of taking a row of its
    # own: on a small screen every pixel of height goes to the curve and its axis
    # labels. The rotated axis label carries only the unit (with its prefix, e.g. mA).
    name = pg.LabelItem(label, color=color, size="12px", bold=True)
    name.setParentItem(plot.getViewBox())
    name.anchor(itemPos=(0, 0), parentPos=(0, 0), offset=(4, -2))
    plot.setLabel("left", units=units, color=color)
    for side in ("left", "bottom"):
        axis = plot.getAxis(side)
        axis.setPen(pg.mkPen(BORDER))
        axis.setTextPen(pg.mkPen(TEXT_SECONDARY))
    # Equal widths keep the two plots' time axes exactly aligned.
    plot.getAxis("left").setWidth(64)


def _show_zero(plot: pg.PlotItem, values: np.ndarray) -> None:
    """Fit the vertical axis to ``values`` with zero always in view, off the edge.

    A charging curve starts at 0. pyqtgraph draws a tick label only when the
    whole label fits inside the axis, so on a short plot a 0 right at the edge
    loses its label; a fifth of the range below (and above) keeps it.
    """
    low = min(0.0, float(np.min(values))) if len(values) else 0.0
    high = max(0.0, float(np.max(values))) if len(values) else 1.0
    if high - low <= 0.0:
        low, high = low - 1.0, high + 1.0
    span = high - low
    # More room above, where the plot's name sits.
    plot.setYRange(low - 0.2 * span, high + 0.5 * span, padding=0.0)


class AnalysisPanel(QWidget):
    """Shows how one thing (a component, or the battery) behaves over the simulated time."""

    #: The user dragged the time cursor on a graph to this sample.
    cursor_index_changed = Signal(int)
    auto_span_requested = Signal()
    manual_span_requested = Signal(float)

    MIN_SPAN_S = 1e-9
    MAX_SPAN_S = 1e5
    _PLACEHOLDER, _GRAPHS, _TABLE, _STEPS = range(4)
    copy_requested = Signal()
    pdf_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("graphPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._time = np.array([], dtype=float)
        self._moving_cursor = False
        self._cursor_index = 0
        self._branch_title = "Over time"
        self._branch_metrics = ""
        # The view last picked for circuits that change with time (True) and for
        # those that do not (False). A resistor's graph is a flat line, so until
        # someone chooses otherwise those circuits open on the worked steps.
        self._dynamic = True
        self._preferred: dict[bool, int] = {True: self._GRAPHS, False: self._STEPS}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.title = _ElidedLabel("Over time")
        self.title.setObjectName("sectionTitle")
        # The title takes the free width and shortens with "…" on a narrow window,
        # instead of pushing the buttons off or being cut mid-word.
        header.addWidget(self.title, 1)
        # The numbers get a row of their own, the panel's full width, so they still
        # fit beside nothing on a small laptop screen.
        self.metrics = _ElidedLabel("")
        self.metrics.setObjectName("muted")

        self.steps_button = QToolButton()
        self.steps_button.setText("Steps")
        self.steps_button.setToolTip("How to solve this circuit by hand, and every answer")
        self.graphs_button = QToolButton()
        self.graphs_button.setText("Graphs")
        self.table_button = QToolButton()
        self.table_button.setText("Table")
        self.view_group = QButtonGroup(self)
        for button in (self.steps_button, self.graphs_button, self.table_button):
            button.setObjectName("segment")
            button.setCheckable(True)
            self.view_group.addButton(button)
            header.addWidget(button)
        self.graphs_button.setChecked(True)
        self.table_button.setToolTip("Every simulated sample as numbers")

        self._span_seconds = 0.1
        self._span_auto = True
        self._shortened = False
        self.span_label = QLabel("Time span")
        self.span_label.setObjectName("muted")
        self.span_edit = QLineEdit()
        self.span_edit.setFixedWidth(84)
        self.span_edit.setToolTip(
            "How much time to simulate after the battery is connected.\n"
            "Type a value such as 50 ms, 2 s or 200u."
        )
        self.span_auto = QCheckBox("Auto")
        self.span_auto.setChecked(True)
        self.span_auto.setToolTip(
            "Pick the time span from the circuit's time constants, so a charge or\n"
            "decay is shown until it settles. A circuit that rings for a long time\n"
            "gets a shorter span, so its oscillation stays visible: type a longer\n"
            "span to watch it die away."
        )
        header.addWidget(self.span_label)
        header.addWidget(self.span_edit)
        header.addWidget(self.span_auto)
        self.copy_button = QPushButton("Copy")
        self.copy_button.setToolTip("Copy the steps and answers as text")
        self.pdf_button = QPushButton("Save PDF…")
        self.pdf_button.setToolTip("Save the circuit, answers and steps as a PDF")
        self.copy_button.clicked.connect(self.copy_requested.emit)
        self.pdf_button.clicked.connect(self.pdf_requested.emit)
        header.addWidget(self.copy_button)
        header.addWidget(self.pdf_button)
        layout.addLayout(header)
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(8)
        metrics_row.addWidget(self.metrics, 1)
        # Shown when Auto shortened the span: the end of the graph is not the end
        # of the story.
        self.span_note = QLabel("Shorter span for ringing")
        self.span_note.setStyleSheet(f"color:{INFO_TEXT};font-size:11px")
        self.span_note.setToolTip(
            "This circuit rings for a long time. To keep each swing visible, Auto\n"
            "simulates only the start of it, so it has not settled by the end.\n"
            "Type a longer time span to watch the oscillation die away."
        )
        self.span_note.hide()
        metrics_row.addWidget(self.span_note)
        layout.addLayout(metrics_row)

        self.body = QStackedWidget()
        self.placeholder = QLabel()
        self.placeholder.setObjectName("plotPlaceholder")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setStyleSheet(f"color:{TEXT_MUTED};font-size:13px")
        self.body.addWidget(self.placeholder)

        self.plots = pg.GraphicsLayoutWidget()
        # Two plots stay readable even when the window is small.
        self.plots.setMinimumHeight(190)
        self.plots.setObjectName("plots")
        self.plots.setBackground(SURFACE)
        self.plots.ci.setSpacing(4)
        self.voltage_plot = self.plots.addPlot(row=0, col=0)
        self.current_plot = self.plots.addPlot(row=1, col=0)
        self.current_plot.setXLink(self.voltage_plot)
        _styled_plot(self.voltage_plot, "Voltage", "V", VOLTAGE)
        _styled_plot(self.current_plot, "Current", "A", CURRENT)
        self.voltage_plot.getAxis("bottom").setStyle(showValues=False)
        self.current_plot.setLabel("bottom", "Time", units="s", color=TEXT_SECONDARY)
        self.voltage_curve = self.voltage_plot.plot(pen=pg.mkPen(VOLTAGE, width=2), antialias=True)
        self.current_curve = self.current_plot.plot(pen=pg.mkPen(CURRENT, width=2), antialias=True)
        self.cursors = []
        for plot in (self.voltage_plot, self.current_plot):
            cursor = pg.InfiniteLine(
                angle=90,
                movable=True,
                pen=pg.mkPen(TEXT_MUTED, width=1, style=Qt.PenStyle.DashLine),
                hoverPen=pg.mkPen(TEXT, width=2),
            )
            cursor.setToolTip("Drag to see the circuit at another moment")
            cursor.sigPositionChanged.connect(self._cursor_dragged)
            plot.addItem(cursor)
            self.cursors.append(cursor)
        self._flip_lines: list[tuple[pg.PlotItem, pg.InfiniteLine]] = []
        # Dimmed while the curves belong to a circuit that has since been edited.
        self._stale = False
        self.body.addWidget(self.plots)

        self.table_model = TransientTableModel()
        self.table = QTableView()
        self.table.setModel(self.table_model)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setMinimumSectionSize(104)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.body.addWidget(self.table)
        self._pending_solution: Callable[[], WorkedSolution | None] | None = None
        self.steps = StepsView()
        self.body.addWidget(self.steps)
        layout.addWidget(self.body, 1)

        self.view_group.buttonClicked.connect(lambda _button: self._view_chosen())
        self.span_edit.editingFinished.connect(self._span_edited)
        self.span_auto.clicked.connect(self._span_auto_clicked)
        self.show_time_span(self._span_seconds, auto=True)
        self.clear()

    # ----- Content ------------------------------------------------------------------

    def set_gpu(self, enabled: bool) -> bool:
        if enabled:
            if QGuiApplication.platformName() in {"offscreen", "minimal"}:
                return False
            context = QOpenGLContext()
            if not context.create() or not context.isValid():
                return False
        try:
            self.plots.useOpenGL(enabled)
        except (ImportError, RuntimeError, AttributeError):
            self.plots.useOpenGL(False)
            return False
        return True

    def defer_solution(
        self, factory: Callable[[], WorkedSolution | None], *, dynamic: bool
    ) -> None:
        # Static circuits also use the equivalent resistance in the side panel.
        if not dynamic or self._preferred[dynamic] == self._STEPS:
            self.set_solution(factory(), dynamic=dynamic)
            return
        self._pending_solution = factory
        self.steps.set_solution(None)
        self._dynamic = dynamic
        button = (
            self.table_button if self._preferred[dynamic] == self._TABLE else self.graphs_button
        )
        button.setChecked(True)
        self._show_current_view()

    def ensure_solution(self) -> WorkedSolution | None:
        if self._pending_solution is not None:
            factory = self._pending_solution
            self._pending_solution = None
            self.set_solution(factory(), dynamic=self._dynamic)
        return self.steps.solution

    def set_solution(self, solution: WorkedSolution | None, *, dynamic: bool) -> None:
        """Show the worked steps, and open the view that says most about this circuit."""
        self._pending_solution = None
        self.steps.set_solution(solution)
        self.copy_button.setEnabled(solution is not None)
        self.pdf_button.setEnabled(solution is not None)
        if dynamic != self._dynamic:
            self._dynamic = dynamic
            buttons = {
                self._STEPS: self.steps_button,
                self._GRAPHS: self.graphs_button,
                self._TABLE: self.table_button,
            }
            buttons[self._preferred[dynamic]].setChecked(True)
        self._show_current_view()

    def _view_chosen(self) -> None:
        self._preferred[self._dynamic] = self._checked_view()
        if self.steps_button.isChecked():
            self.ensure_solution()
        self._show_current_view()

    def _checked_view(self) -> int:
        if self.steps_button.isChecked():
            return self._STEPS
        return self._TABLE if self.table_button.isChecked() else self._GRAPHS

    def set_flips(self, flips: Sequence[tuple[float, str]]) -> None:
        """Mark when switches flip, each with what happens ("S1 opens")."""
        for plot, line in self._flip_lines:
            plot.removeItem(line)
        self._flip_lines = []
        for moment, text in flips:
            for plot in (self.voltage_plot, self.current_plot):
                line = pg.InfiniteLine(
                    pos=moment,
                    angle=90,
                    pen=pg.mkPen(DANGER, width=1),
                    label=text if plot is self.voltage_plot else None,
                    labelOpts={"position": 0.92, "color": DANGER, "anchors": [(0, 0), (0, 0)]},
                )
                line.setZValue(-1)
                plot.addItem(line, ignoreBounds=True)
                self._flip_lines.append((plot, line))

    def set_branch(
        self, name: str, time: np.ndarray, branch: BranchResult, *, title: str | None = None
    ) -> None:
        """Plot one component (or the battery) and fill the table with its samples."""
        self._time = time
        self._cursor_index = 0
        self._set_dimmed(False)
        self._branch_title = title or f"{name} over time"
        # PyQtGraph estimates visible indices assuming a uniform time grid.
        downsample = len(time) > 4096 and np.allclose(np.diff(time), time[1] - time[0], atol=0)
        for curve in (self.voltage_curve, self.current_curve):
            curve.setDownsampling(auto=bool(downsample), method="peak")
        self.voltage_curve.setData(time, branch.voltage)
        self.current_curve.setData(time, branch.current)
        self.voltage_plot.setXRange(0.0, float(time[-1]) if len(time) else 1.0, padding=0.01)
        _show_zero(self.voltage_plot, branch.voltage)
        _show_zero(self.current_plot, branch.current)
        self.table_model.set_data(time, branch)
        peak = float(np.max(np.abs(branch.current))) if len(time) else 0.0
        last = float(branch.voltage[-1]) if len(time) else 0.0
        # "At end of span", not "final": a ringing circuit may not have settled yet.
        self._branch_metrics = (
            f"Peak current {format_si(peak, 'A')}  ·  Voltage at end {format_si(last, 'V')}"
        )
        self._show_current_view()

    def show_placeholder(self, text: str) -> None:
        """Replace stale graphs with a short explanation."""
        self._time = np.array([], dtype=float)
        self._set_dimmed(False)
        self._branch_title, self._branch_metrics = "Over time", ""
        self._label_view(steps=False)
        self.set_flips(())
        self.voltage_curve.setData([], [])
        self.current_curve.setData([], [])
        empty = np.array([], dtype=float)
        self.table_model.set_data(empty, BranchResult(empty, empty, empty, empty))
        self.placeholder.setText(text)
        self.body.setCurrentIndex(self._PLACEHOLDER)

    def set_stale(self, text: str) -> None:
        """Keep the old curves in view, dimmed, until the edited circuit is solved.

        Swapping them for a placeholder on every slider step would make the panel
        flicker; dimming them says just as clearly that they are out of date.
        """
        if not len(self._time):
            return
        self._set_dimmed(True)
        self.metrics.setText(text)

    @property
    def is_stale(self) -> bool:
        return self._stale

    def _set_dimmed(self, dimmed: bool) -> None:
        self._stale = dimmed
        # Painted over the curves, because a widget effect leaves an OpenGL plot blank.
        veil = QColor(WINDOW)
        veil.setAlphaF(0.65)
        self.plots.setForegroundBrush(QBrush(veil) if dimmed else QBrush())
        self.steps.set_dimmed(dimmed)
        self.table.setEnabled(not dimmed)

    def clear(self) -> None:
        self.show_placeholder("Add a component to see how it behaves over time.")

    @property
    def showing_placeholder(self) -> bool:
        return self.body.currentIndex() == self._PLACEHOLDER

    def _show_current_view(self) -> None:
        if not len(self._time):
            return
        view = self._checked_view()
        self.body.setCurrentIndex(view)
        self._label_view(steps=view == self._STEPS)
        self.set_cursor_index(self._cursor_index)

    def _label_view(self, *, steps: bool) -> None:
        """The heading, numbers and controls that go with the view on screen."""
        for control in (self.span_label, self.span_edit, self.span_auto):
            control.setVisible(not steps)
        for button in (self.copy_button, self.pdf_button):
            button.setVisible(steps)
        if not steps:
            self.metrics.show()
            self.title.setText(self._branch_title)
            self.metrics.setText(self._branch_metrics)
            self.span_note.setVisible(self._shortened)
            return
        # The facts go in the heading, so the steps get the row the numbers would take.
        self.span_note.hide()
        self.metrics.hide()
        solution = self.steps.solution
        facts = []
        if solution is not None and solution.equivalent_resistance is not None:
            facts.append(f"Total resistance {format_si(solution.equivalent_resistance, 'Ω')}")
        if solution is not None and solution.time_constant is not None:
            facts.append(f"Time constant {format_si(solution.time_constant, 's')}")
        self.title.setText(" · ".join(facts or ["Solved by hand"]))

    # ----- Time cursor --------------------------------------------------------------

    def set_cursor_index(self, index: int) -> None:
        """Move the dashed time line to a sample without emitting ``cursor_index_changed``."""
        if not len(self._time):
            return
        self._cursor_index = max(0, min(index, len(self._time) - 1))
        if self.body.currentIndex() == self._TABLE:
            self.table.selectRow(self._cursor_index)
            return
        position = float(self._time[self._cursor_index])
        self._moving_cursor = True
        try:
            for cursor in self.cursors:
                cursor.setValue(position)
        finally:
            self._moving_cursor = False

    def _cursor_dragged(self, line: pg.InfiniteLine) -> None:
        if self._moving_cursor or not len(self._time):
            return
        # Simulation times are increasing. Only the two neighbours can be closest.
        moment = float(line.value())
        index = min(int(self._time.searchsorted(moment)), len(self._time) - 1)
        if index and moment - self._time[index - 1] <= self._time[index] - moment:
            index -= 1
        self.set_cursor_index(index)
        self.cursor_index_changed.emit(index)

    # ----- Time span ----------------------------------------------------------------

    def show_time_span(self, seconds: float, *, auto: bool, shortened: bool = False) -> None:
        """Display the span used by the latest simulation without emitting requests."""
        self._shortened = auto and shortened
        self.span_note.setVisible(self._shortened and not self.steps_button.isChecked())
        self._span_seconds = seconds
        self._span_auto = auto
        self.span_edit.setText(format_si(seconds, "s", digits=3))
        self.span_auto.blockSignals(True)
        self.span_auto.setChecked(auto)
        self.span_auto.blockSignals(False)
        self.span_edit.setStyleSheet("")

    @property
    def time_span(self) -> float:
        return self._span_seconds

    def _span_edited(self) -> None:
        text = self.span_edit.text()
        if text == format_si(self._span_seconds, "s", digits=3):
            return
        try:
            parsed = parse_quantity(text, "s")
        except ValueError:
            self.span_edit.setStyleSheet(f"border:1px solid {DANGER}")
            self.span_edit.setToolTip("Could not read that time. Try 50 ms, 2 s or 200u.")
            return
        # A bare number keeps the unit that was on screen ("50" after "25 ms" is 50 ms),
        # but scientific notation such as 2e-1 is already in seconds.
        in_seconds = parsed.scaled or "e" in text.lower()
        seconds = parsed.value if in_seconds else parsed.value * self._display_factor()
        seconds = min(self.MAX_SPAN_S, max(self.MIN_SPAN_S, seconds))
        self.show_time_span(seconds, auto=False)
        self.manual_span_requested.emit(seconds)

    def _display_factor(self) -> float:
        unit = format_si(self._span_seconds, "s", digits=3).split()[-1]
        return parse_quantity(f"1 {unit}", "s").value

    def _span_auto_clicked(self, checked: bool) -> None:
        if checked:
            self.auto_span_requested.emit()
        else:
            self.manual_span_requested.emit(self._span_seconds)
