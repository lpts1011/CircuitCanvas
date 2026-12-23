"""Tools > Find a Value: work backwards from the voltage, current or power wanted."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Ammeter, Resistor, Switch, Voltmeter
from circuitcanvas.formatting import format_component_value, format_si, parse_quantity
from circuitcanvas.study.goal import (
    MAIN,
    QUANTITIES,
    Goal,
    changeable,
    find_value,
    measure,
    standard_value,
    with_value,
)
from circuitcanvas.study.worked import time_constant

_UNITS = {"current": "A", "voltage": "V", "power": "W", "time constant": "s"}
_EXAMPLES = {"current": "20 mA", "voltage": "5 V", "power": "250 mW", "time constant": "10 ms"}


class GoalDialog(QDialog):
    #: Part name and the value to give it.
    value_chosen = Signal(str, float)

    def __init__(
        self, snapshot: CircuitSnapshot, selected: str | None, parent: QWidget, note: str = ""
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find a Value")
        self.setMinimumWidth(470)
        self.snapshot = snapshot
        self._kinds = {part.id: part.kind.value for part in snapshot.components}
        self._kinds[MAIN] = "battery"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.change = QComboBox()
        for name in changeable(snapshot):
            self.change.addItem(self._shown(name), name)
        self.quantity = QComboBox()
        for quantity in QUANTITIES:
            if quantity != "time constant" or time_constant(snapshot) is not None:
                self.quantity.addItem(quantity.capitalize(), quantity)
        self.of = QComboBox()
        self.target = QLineEdit()
        self.find_button = QPushButton("Find")
        self.find_button.setObjectName("primaryButton")
        self.find_button.setDefault(True)
        self.of_label = QLabel("Of")
        for row, (label, field) in enumerate(
            (
                (QLabel("Change the value of"), self.change),
                (QLabel("To get this"), self.quantity),
                (self.of_label, self.of),
                (QLabel("Equal to"), self.target),
            )
        ):
            grid.addWidget(label, row, 0)
            grid.addWidget(field, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        buttons = QHBoxLayout()
        buttons.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        buttons.addWidget(self.find_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        if note:
            hint = QLabel(note)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        self.answer = QLabel()
        self.answer.setWordWrap(True)
        layout.addWidget(self.answer)
        self.use_row = QHBoxLayout()
        layout.addLayout(self.use_row)
        self.use_buttons: list[QPushButton] = []

        # Start from the part that is selected; otherwise the first one after the battery.
        start = self.change.findData(selected) if selected else -1
        self.change.setCurrentIndex(start if start >= 0 else min(1, self.change.count() - 1))
        self.quantity.currentIndexChanged.connect(self._quantity_changed)
        self.change.currentIndexChanged.connect(lambda _index: self._clear_answer())
        self.of.currentIndexChanged.connect(lambda _index: self._clear_answer())
        self.target.textEdited.connect(lambda _text: self._clear_answer())
        self.find_button.clicked.connect(self.show_answer)
        self._quantity_changed()
        self.target.setFocus()

    def _shown(self, name: str) -> str:
        if name == MAIN:
            return f"Battery ({format_si(self.snapshot.source.voltage, 'V')})"
        part = next(part for part in self.snapshot.components if part.id == name)
        value = format_component_value(part.kind.value, part.value)
        return f"{name} ({value})" if value else name

    def _quantity_changed(self) -> None:
        """Offer only parts that have this quantity (a voltmeter has no current)."""
        quantity = self.quantity.currentData()
        without = {
            "current": Voltmeter,
            "voltage": Ammeter,
            "power": Ammeter | Voltmeter | Switch,
            "time constant": object,
        }[quantity]
        kept = self.of.currentData()
        self.of.clear()
        for part in self.snapshot.components:
            if not isinstance(part, without):
                self.of.addItem(self._shown(part.id), part.id)
        if quantity in ("current", "power"):
            self.of.addItem(self._shown(MAIN), MAIN)
        self.of.setCurrentIndex(max(0, self.of.findData(kept)))
        self.of.setVisible(quantity != "time constant")
        self.of_label.setVisible(quantity != "time constant")
        self.target.setPlaceholderText(f"e.g. {_EXAMPLES[quantity]}")
        self._clear_answer()

    def _clear_answer(self) -> None:
        self.answer.clear()
        for button in self.use_buttons:
            self.use_row.removeWidget(button)
            button.deleteLater()
        self.use_buttons = []

    def show_answer(self) -> None:
        self._clear_answer()
        quantity, change = self.quantity.currentData(), self.change.currentData()
        unit = _UNITS[quantity]
        try:
            target = parse_quantity(self.target.text(), unit).value
        except ValueError:
            target = 0.0
        if target <= 0.0:
            self.answer.setText(f"Type the {quantity} you want, such as {_EXAMPLES[quantity]}.")
            return
        goal = Goal(change, quantity, self.of.currentData() or "", target)
        found = find_value(self.snapshot, goal)
        what = "time constant" if quantity == "time constant" else f"{quantity} of {goal.of}"
        what = what.replace(MAIN, "the battery")
        name = "the battery" if change == MAIN else change
        if found is None:
            self.answer.setText(f"Changing {name} makes no difference to the {what}.")
            return
        if not found.values:
            low, high = found.reachable
            text = (
                f"No value of {name} gives that. The {what} can only be between "
                f"{format_si(low, unit, digits=3)} and {format_si(high, unit, digits=3)}."
            )
            if found.best is not None:
                text += f" It is largest when {name} = {self._value(change, found.best)}."
                self._offer(change, found.best)
            self.answer.setText(text)
            return
        lines = [
            f"<b>{name} = {self._value(change, value)}</b> gives {format_si(target, unit)}."
            for value in found.values
        ]
        for value in found.values:
            self._offer(change, value)
        part = next((part for part in self.snapshot.components if part.id == change), None)
        if isinstance(part, Resistor):
            for value in found.values:
                nearest = standard_value(value)
                if abs(nearest / value - 1.0) < 1e-6:
                    continue
                got = measure(with_value(self.snapshot, change, nearest), quantity, goal.of)
                if got is not None:
                    lines.append(
                        f"Nearest resistor you can buy (E24): {self._value(change, nearest)}, "
                        f"which gives {format_si(got, unit)}."
                    )
                    self._offer(change, nearest)
        self.answer.setText("<br>".join(lines))

    def _value(self, name: str, value: float) -> str:
        return format_component_value(self._kinds[name], value)

    def _offer(self, name: str, value: float) -> None:
        button = QPushButton(f"Use {self._value(name, value)}")
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._use(name, value))
        self.use_row.addWidget(button)
        self.use_buttons.append(button)

    def _use(self, name: str, value: float) -> None:
        self.value_chosen.emit(name, value)
        self.close()
