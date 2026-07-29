"""Interactive ordinary and differential Kirchhoff equation browser."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.solver.equations import EquationLine, EquationReport

_LAW_NAMES = {
    "R": "Ohm's law",
    "LP": "Ohm's law",
    "C": "capacitor law",
    "L": "inductor law",
    "B": "battery",
    "A": "no voltage",
    "VM": "no current",
    "S": "switch",
}


def line_name(line: EquationLine, position: int) -> str:
    """A readable name such as "Junction 2", "Loop 1", or "R1: Ohm's law"."""
    if line.kind == "kcl":
        return f"Junction {position}"
    if line.kind == "kvl":
        return f"Loop {position}"
    component_id = line.id.removeprefix("LAW-")
    return f"{component_id}: {_LAW_NAMES.get(component_id.rstrip('0123456789'), 'component law')}"


class EquationPanel(QWidget):
    # Emits the EquationLine to highlight, or None when nothing should be highlighted.
    equation_selected = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._report: EquationReport | None = None
        self._lines: dict[str, EquationLine] = {}
        self._items: dict[str, tuple[QTreeWidgetItem, str]] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(8)

        caption = QLabel(
            "Kirchhoff's laws for this circuit, with the solved numbers filled in. "
            "Currents into every junction add up to zero, and voltages around every loop "
            "add up to zero. ✓ means the numbers balance. Click a line to outline its "
            "parts on the canvas."
        )
        caption.setWordWrap(True)
        caption.setObjectName("hint")
        layout.addWidget(caption)
        toggle = QHBoxLayout()
        self.ordinary_button = QPushButton("With numbers")
        self.differential_button = QPushButton("Matrix form")
        for button in (self.ordinary_button, self.differential_button):
            button.setCheckable(True)
            toggle.addWidget(button)
        self.ordinary_button.setChecked(True)
        self.ordinary_button.setToolTip(
            "Each equation with the solved values substituted, at the time shown on the graph"
        )
        self.differential_button.setToolTip(
            "The whole circuit as one matrix differential equation, C·x′ + G·x = b"
        )
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.ordinary_button)
        self.mode_group.addButton(self.differential_button)
        layout.addLayout(toggle)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(140)
        layout.addWidget(self.tree)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMinimumHeight(110)
        self.detail.setStyleSheet("font-size:12px")
        layout.addWidget(self.detail)

        self.tree.currentItemChanged.connect(self._tree_selection_changed)
        self.ordinary_button.clicked.connect(self._show_ordinary)
        self.differential_button.clicked.connect(self._show_differential)

    def set_report(self, report: EquationReport) -> None:
        previous = self._report
        self._report = report
        lines = {line.id: line for line in (*report.kcl, *report.kvl, *report.laws)}
        if previous is not None and tuple(lines) == tuple(self._lines):
            # Scrubbing changes values, not the tree. Keep expansion, selection
            # and scroll position, and repaint only changed balance indicators.
            for line_id, line in lines.items():
                old = self._lines[line_id]
                child, name = self._items[line_id]
                if old.symbolic != line.symbolic:
                    child.setToolTip(0, line.symbolic)
                if (abs(old.residual) <= 1e-9) != (abs(line.residual) <= 1e-9):
                    self._set_balance(child, name, line.residual)
            self._lines = lines
            if self.ordinary_button.isChecked():
                self._show_ordinary()
            elif (previous.differential_text, previous.descriptor_text) != (
                report.differential_text,
                report.descriptor_text,
            ):
                self._show_differential()
            return

        current = self.tree.currentItem()
        previous_id = str(current.data(0, Qt.ItemDataRole.UserRole)) if current else None
        self._lines = lines
        self._items.clear()
        self.tree.clear()
        for title, group in (
            ("Junctions: current law (KCL)", report.kcl),
            ("Loops: voltage law (KVL)", report.kvl),
            ("Each component's own law", report.laws),
        ):
            parent = QTreeWidgetItem([title])
            self.tree.addTopLevelItem(parent)
            for position, line in enumerate(group, start=1):
                child = QTreeWidgetItem()
                name = line_name(line, position)
                self._items[line.id] = child, name
                self._set_balance(child, name, line.residual)
                child.setToolTip(0, line.symbolic)
                child.setData(0, Qt.ItemDataRole.UserRole, line.id)
                parent.addChild(child)
            parent.setExpanded(True)
        if self.ordinary_button.isChecked() and self._lines:
            self.select_equation(
                previous_id if previous_id in self._lines else next(iter(self._lines))
            )
        else:
            self._show_differential()

    @staticmethod
    def _set_balance(child: QTreeWidgetItem, name: str, residual: float) -> None:
        balanced = abs(residual) <= 1e-9
        child.setText(0, f"✓ {name}" if balanced else f"⚠ {name}")
        child.setForeground(0, Qt.GlobalColor.darkGreen if balanced else Qt.GlobalColor.red)

    def clear(self) -> None:
        self._report = None
        self._lines = {}
        self._items.clear()
        self.tree.clear()
        self.detail.clear()
        self.equation_selected.emit(None)

    def current_line(self) -> EquationLine | None:
        """The equation whose elements should be highlighted on the canvas, if any."""
        if not self.ordinary_button.isChecked():
            return None
        current = self.tree.currentItem()
        if current is None:
            return None
        return self._lines.get(str(current.data(0, Qt.ItemDataRole.UserRole)))

    def visible_text(self) -> str:
        return self.detail.toPlainText()

    def select_equation(self, equation_id: str) -> None:
        if equation_id in self._items:
            child, _ = self._items[equation_id]
            self.tree.setCurrentItem(child)

    def reveal_component(self, component_id: str) -> None:
        for line in self._lines.values():
            if component_id in line.component_ids:
                self.select_equation(line.id)
                return

    def _tree_selection_changed(
        self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None
    ) -> None:
        del previous
        if current is None or not self.ordinary_button.isChecked():
            return
        equation_id = current.data(0, Qt.ItemDataRole.UserRole)
        line = self._lines.get(str(equation_id))
        if line is None:
            # A category heading: no equation is chosen, so nothing stays outlined.
            self.detail.clear()
            self.equation_selected.emit(None)
            return
        text = "\n".join((line.symbolic, line.substituted, line.result))
        if self.detail.toPlainText() != text:
            self.detail.setPlainText(text)
        self.equation_selected.emit(line)

    def _show_ordinary(self) -> None:
        current = self.tree.currentItem()
        if current is not None:
            self._tree_selection_changed(current, None)

    def _show_differential(self) -> None:
        self.equation_selected.emit(None)
        if self._report is None:
            self.detail.clear()
            return
        self.detail.setPlainText(
            self._report.differential_text + "\n\n" + self._report.descriptor_text
        )
