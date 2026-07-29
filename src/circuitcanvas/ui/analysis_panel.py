"""Graphs of voltage and current over time, with a time cursor, plus the data table."""

from __future__ import annotations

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
from PySide6.QtGui import QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStackedWidget,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.solver.results import BranchResult

from .formatting import format_si, parse_quantity
from .theme import BORDER, CURRENT, DANGER, INFO_TEXT, TEXT_MUTED, TEXT_SECONDARY, VOLTAGE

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
    plot.showGrid(x=True, y=True, alpha=0.12)
    plot.setMenuEnabled(False)
    plot.hideButtons()
    plot.setMouseEnabled(x=False, y=False)
    # The name floats in the plot's top-left corner instead of taking a row of its
    # own: on a small screen every pixel of height goes to the curve and its axis
    # labels. The rotated axis label carries only the unit (with its prefix, e.g. mA).
    name = pg.LabelItem(label, color=color, size="9pt", bold=True)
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
    _PLACEHOLDER, _GRAPHS, _TABLE = range(3)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("graphPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._time = np.array([], dtype=float)
        self._moving_cursor = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.title = _ElidedLabel("Over time")
        self.title.setObjectName("sectionTitle")
        # The title takes the free width and shortens with "…" on a narrow window,
        # instead of pushing the buttons off or being cut mid-word.
        header.addWidget(self.title, 1)
        # The numbers get a row of their own, the panel's full width, so they still
        # fit beside nothing on a small laptop screen.
        self.metrics = _ElidedLabel("")
        self.metrics.setObjectName("muted")

        self.graphs_button = QToolButton()
        self.graphs_button.setText("Graphs")
        self.table_button = QToolButton()
        self.table_button.setText("Table")
        self.view_group = QButtonGroup(self)
        for button in (self.graphs_button, self.table_button):
            button.setObjectName("segment")
            button.setCheckable(True)
            self.view_group.addButton(button)
            header.addWidget(button)
        self.graphs_button.setChecked(True)
        self.table_button.setToolTip("Every simulated sample as numbers")
        header.addSpacing(14)

        self._span_seconds = 0.1
        self._span_auto = True
        span_label = QLabel("Time span")
        span_label.setObjectName("muted")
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
        header.addWidget(span_label)
        header.addWidget(self.span_edit)
        header.addWidget(self.span_auto)
        layout.addLayout(header)
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(8)
        metrics_row.addWidget(self.metrics, 1)
        # Shown when Auto shortened the span: the end of the graph is not the end
        # of the story.
        self.span_note = QLabel("Span shortened to show the ringing")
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
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.placeholder.setStyleSheet(f"color:{TEXT_MUTED};font-size:13px")
        self.body.addWidget(self.placeholder)

        self.plots = pg.GraphicsLayoutWidget()
        # Two plots stay readable even when the window is small.
        self.plots.setMinimumHeight(190)
        self.plots.setBackground("w")
        self.plots.ci.setSpacing(4)
        self.voltage_plot = self.plots.addPlot(row=0, col=0)
        self.current_plot = self.plots.addPlot(row=1, col=0)
        self.current_plot.setXLink(self.voltage_plot)
        _styled_plot(self.voltage_plot, "Voltage", "V", VOLTAGE)
        _styled_plot(self.current_plot, "Current", "A", CURRENT)
        self.voltage_plot.getAxis("bottom").setStyle(showValues=False)
        self.current_plot.setLabel("bottom", "Time", units="s", color=TEXT_SECONDARY)
        self.voltage_curve = self.voltage_plot.plot(pen=pg.mkPen(VOLTAGE, width=2))
        self.current_curve = self.current_plot.plot(pen=pg.mkPen(CURRENT, width=2))
        self.cursors = []
        for plot in (self.voltage_plot, self.current_plot):
            cursor = pg.InfiniteLine(
                angle=90,
                movable=True,
                pen=pg.mkPen("#64748b", width=1, style=Qt.PenStyle.DashLine),
                hoverPen=pg.mkPen("#0f172a", width=2),
            )
            cursor.setToolTip("Drag to see the circuit at another moment")
            cursor.sigPositionChanged.connect(self._cursor_dragged)
            plot.addItem(cursor)
            self.cursors.append(cursor)
        # Dimmed while the curves belong to a circuit that has since been edited.
        self._stale_effect = QGraphicsOpacityEffect(self.plots)
        self._stale_effect.setOpacity(1.0)
        self.plots.setGraphicsEffect(self._stale_effect)
        self.body.addWidget(self.plots)

        self.table_model = TransientTableModel()
        self.table = QTableView()
        self.table.setModel(self.table_model)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.body.addWidget(self.table)
        layout.addWidget(self.body, 1)

        self.view_group.buttonClicked.connect(lambda _button: self._show_current_view())
        self.span_edit.editingFinished.connect(self._span_edited)
        self.span_auto.clicked.connect(self._span_auto_clicked)
        self.show_time_span(self._span_seconds, auto=True)
        self.clear()

    # ----- Content ------------------------------------------------------------------

    def set_branch(
        self, name: str, time: np.ndarray, branch: BranchResult, *, title: str | None = None
    ) -> None:
        """Plot one component (or the battery) and fill the table with its samples."""
        self._time = time
        self._set_dimmed(False)
        self.title.setText(title or f"{name} over time")
        self.voltage_curve.setData(time, branch.voltage)
        self.current_curve.setData(time, branch.current)
        self.voltage_plot.setXRange(0.0, float(time[-1]) if len(time) else 1.0, padding=0.01)
        _show_zero(self.voltage_plot, branch.voltage)
        _show_zero(self.current_plot, branch.current)
        self.table_model.set_data(time, branch)
        peak = float(np.max(np.abs(branch.current))) if len(time) else 0.0
        last = float(branch.voltage[-1]) if len(time) else 0.0
        # "At end of span", not "final": a ringing circuit may not have settled yet.
        self.metrics.setText(
            f"Peak current {format_si(peak, 'A')}  ·  Voltage at end {format_si(last, 'V')}"
        )
        self._show_current_view()

    def show_placeholder(self, text: str) -> None:
        """Replace stale graphs with a short explanation."""
        self._time = np.array([], dtype=float)
        self._set_dimmed(False)
        self.title.setText("Over time")
        self.metrics.setText("")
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
        return self._stale_effect.opacity() < 1.0

    def _set_dimmed(self, dimmed: bool) -> None:
        self._stale_effect.setOpacity(0.35 if dimmed else 1.0)
        self.table.setEnabled(not dimmed)

    def clear(self) -> None:
        self.show_placeholder("Add a component to see how it behaves over time.")

    @property
    def showing_placeholder(self) -> bool:
        return self.body.currentIndex() == self._PLACEHOLDER

    def _show_current_view(self) -> None:
        if not len(self._time):
            return
        self.body.setCurrentIndex(self._TABLE if self.table_button.isChecked() else self._GRAPHS)

    # ----- Time cursor --------------------------------------------------------------

    def set_cursor_index(self, index: int) -> None:
        """Move the dashed time line to a sample without emitting ``cursor_index_changed``."""
        if not len(self._time):
            return
        position = float(self._time[max(0, min(index, len(self._time) - 1))])
        self._moving_cursor = True
        try:
            for cursor in self.cursors:
                cursor.setValue(position)
        finally:
            self._moving_cursor = False
        self.table.selectRow(index)

    def _cursor_dragged(self, line: pg.InfiniteLine) -> None:
        if self._moving_cursor or not len(self._time):
            return
        index = int(np.argmin(np.abs(self._time - float(line.value()))))
        self.set_cursor_index(index)
        self.cursor_index_changed.emit(index)

    # ----- Time span ----------------------------------------------------------------

    def show_time_span(self, seconds: float, *, auto: bool, shortened: bool = False) -> None:
        """Display the span used by the latest simulation without emitting requests."""
        self.span_note.setVisible(auto and shortened)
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
