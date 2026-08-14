"""Selected-component value editor with SI units and logarithmic slider."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.domain.components import (
    KINDS_WITH_VALUE,
    Battery,
    Component,
    ComponentKind,
    Switch,
    flip_time,
)
from circuitcanvas.formatting import BASE_UNITS, format_component_value, format_si, parse_quantity
from circuitcanvas.study.notation import FLIP_LIMITS

from .theme import DANGER

_UNITS = {
    "resistor": {"Ω": 1.0, "kΩ": 1e3, "MΩ": 1e6},
    "capacitor": {"pF": 1e-12, "nF": 1e-9, "μF": 1e-6, "mF": 1e-3, "F": 1.0},
    "inductor": {"μH": 1e-6, "mH": 1e-3, "H": 1.0},
    "lamp": {"Ω": 1.0, "kΩ": 1e3},
    "battery": {"mV": 1e-3, "V": 1.0},
}
_RANGES = {
    "resistor": (0.1, 10e6),
    "capacitor": (1e-12, 1.0),
    "inductor": (1e-6, 100.0),
    "lamp": (0.1, 10e3),
    "battery": (0.1, 100.0),
}
#: What a part without a value does, shown where the value field would be.
_NO_VALUE_NOTES = {
    "ammeter": "An ideal ammeter has no resistance. It shows the current through it, "
    "so connect it in series, in the path of the current you want to measure.",
    "voltmeter": "An ideal voltmeter lets no current through. It shows the voltage "
    "across it, so connect it across a part, in parallel with it.",
    "switch": "Closed, the switch is a wire; open, it is a gap and no current flows "
    "through it. Give it a time to flip it part-way through the run: capacitors keep "
    "their voltage and inductors their current as it does.",
}
#: Typed values may go beyond the slider, but not so far that the ideal circuit
#: produces meaningless currents or an ill-conditioned solve.
_TYPED_LIMITS = {
    "resistor": (1e-3, 1e9),
    "capacitor": (1e-15, 10.0),
    "inductor": (1e-9, 1e3),
    "lamp": (1e-3, 1e6),
    "battery": (1e-3, 1e3),
}


class WrappingLabel(QLabel):
    """A word-wrapped label that asks for the height its text needs at its width.

    Inside a panel that is only as tall as its contents, a plain wrapped QLabel is
    given the height of its unwrapped hint and its last lines are cut off.
    """

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setWordWrap(True)

    def _fit(self) -> None:
        needed = self.heightForWidth(self.width()) if self.text() else 0
        if needed > 0 and needed != self.minimumHeight():
            self.setMinimumHeight(needed)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def setText(self, text: str) -> None:
        super().setText(text)
        self._fit()


class ComponentInspector(QWidget):
    value_changed = Signal(str, float)
    # Slider moves carry a session number; equal numbers belong to one gesture
    # and are recorded as a single undo step.
    value_adjusted = Signal(str, float, int)
    delete_requested = Signal(str)
    rotate_requested = Signal(str)
    reverse_requested = Signal(str)
    parallel_requested = Signal(str)
    #: When a switch flips during the run, in seconds, or None for never.
    flip_time_changed = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.component: Component | None = None
        self._si_value = 0.0
        self._slider_session = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.heading = QLabel("SELECT A COMPONENT")
        self.heading.setObjectName("sectionTitle")
        layout.addWidget(self.heading)
        self.empty_hint = QLabel(
            "Click a component on the canvas to change its value, rotate it, "
            "or add a parallel copy.\n\nTip: double-click a component to jump "
            "straight to its value."
        )
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setObjectName("muted")
        layout.addWidget(self.empty_hint)

        self.editor = QWidget()
        outer_layout = QVBoxLayout(self.editor)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.editor)
        layout.addStretch()

        # A switch is set with one button instead of a number.
        self.switch_button = QPushButton()
        self.switch_button.setToolTip("Flip the switch (or double-click it on the canvas)")
        self.switch_button.clicked.connect(self._toggle_switch)
        outer_layout.addWidget(self.switch_button)
        self.flip_box = QWidget()
        flip_layout = QFormLayout(self.flip_box)
        flip_layout.setContentsMargins(0, 0, 0, 0)
        self.flip_edit = QLineEdit()
        self.flip_edit.setPlaceholderText("never")
        self.flip_edit.setToolTip(
            "When the switch flips, counted from the moment the battery is connected:\n"
            "50 ms, 2 s, 200u. Leave it empty for a switch that stays as it is."
        )
        self.flip_label = QLabel()
        flip_layout.addRow(self.flip_label, self.flip_edit)
        self.flip_error = QLabel("")
        self.flip_error.setWordWrap(True)
        self.flip_error.setStyleSheet(f"color:{DANGER};font-size:12px")
        self.flip_error.hide()
        flip_layout.addRow(self.flip_error)
        outer_layout.addWidget(self.flip_box)
        self.flip_edit.editingFinished.connect(self._commit_flip_time)
        self.reverse_button = QPushButton("Reverse + and −")
        self.reverse_button.setToolTip(
            "Turn the battery round, so it works against the other battery (or with it again)"
        )
        self.reverse_button.clicked.connect(self._reverse)
        outer_layout.addWidget(self.reverse_button)
        self.note_label = WrappingLabel("")
        self.note_label.setObjectName("hint")
        outer_layout.addWidget(self.note_label)

        # Value field, unit, slider and messages: hidden for parts without a value.
        self.value_box = QWidget()
        editor_layout = QVBoxLayout(self.value_box)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.addWidget(self.value_box)

        form = QFormLayout()
        self.value_edit = QLineEdit()
        self.value_edit.setPlaceholderText("e.g. 4.7k, 10u, 4k7")
        self.value_edit.setToolTip(
            "Type a number, optionally with a prefix or unit:\n"
            "4.7k or 4k7 = 4 700, 10u = 10 μ, 2.2M = 2.2 mega, 15m = 15 milli.\n"
            "A plain number uses the unit chosen on the right."
        )
        self.unit_combo = QComboBox()
        self.unit_combo.setToolTip("Unit for plain numbers typed on the left")
        value_row = QHBoxLayout()
        value_row.addWidget(self.value_edit, 1)
        value_row.addWidget(self.unit_combo)
        form.addRow("Value", value_row)
        editor_layout.addLayout(form)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setToolTip("Drag to sweep the value on a logarithmic scale")
        editor_layout.addWidget(self.slider)
        self.range_label = QLabel("")
        self.range_label.setObjectName("hint")
        editor_layout.addWidget(self.range_label)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color:{DANGER};font-size:12px")
        editor_layout.addWidget(self.error_label)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.parallel_button = QPushButton("Add parallel")
        self.parallel_button.setToolTip("Add a copy of this component connected in parallel")
        self.rotate_button = QPushButton("Rotate")
        self.rotate_button.setToolTip("Rotate 90° (R)")
        self.delete_button = QPushButton("Delete")
        self.delete_button.setToolTip("Remove this component (Delete or Backspace)")
        self.delete_button.setStyleSheet(f"color:{DANGER}")
        row.addWidget(self.parallel_button)
        row.addWidget(self.rotate_button)
        row.addWidget(self.delete_button)
        outer_layout.addLayout(row)

        self.value_edit.editingFinished.connect(self._commit_value)
        self.unit_combo.currentTextChanged.connect(self._unit_changed)
        self.slider.valueChanged.connect(self._slider_changed)
        self.slider.sliderPressed.connect(self._start_slider_session)
        self.delete_button.clicked.connect(self._delete)
        self.rotate_button.clicked.connect(self._rotate)
        self.parallel_button.clicked.connect(self._parallel)
        self.editor.hide()

    def set_component(self, component: Component) -> None:
        if self.component is None or self.component.id != component.id:
            self._start_slider_session()
        self.component = component
        self._si_value = component.value
        self.empty_hint.hide()
        self.editor.show()
        self.heading.setText(f"{component.id} · {component.kind.value.upper()}")
        has_value = component.kind in KINDS_WITH_VALUE
        self.value_box.setVisible(has_value)
        self.switch_button.setVisible(isinstance(component, Switch))
        self.reverse_button.setVisible(isinstance(component, Battery))
        self.flip_box.setVisible(isinstance(component, Switch))
        if isinstance(component, Switch):
            self.switch_button.setText(
                ("Open the switch" if component.closed else "Close the switch")
                if component.flips_at is None
                else ("Start open, then close" if component.closed else "Start closed, then open")
            )
            self.flip_label.setText("Opens at" if component.closed else "Closes at")
            self._show_flip_time()
        note = _NO_VALUE_NOTES.get(component.kind.value, "")
        self.note_label.setText(note)
        self.note_label.setVisible(bool(note))
        if not has_value:
            self.error_label.clear()
            return
        units = _UNITS[component.kind.value]
        self.unit_combo.blockSignals(True)
        self.unit_combo.clear()
        self.unit_combo.addItems(list(units))
        self.unit_combo.setCurrentText(self._preferred_unit(component.kind.value, component.value))
        self.unit_combo.blockSignals(False)
        self._show_si_value()
        self.sync_slider_to_value()
        low, high = _RANGES[component.kind.value]
        kind = component.kind.value
        self.range_label.setText(
            f"Slider range: {format_component_value(kind, low)}"
            f" – {format_component_value(kind, high)}"
        )
        self.error_label.clear()

    def clear_component(self) -> None:
        self.component = None
        self.heading.setText("SELECT A COMPONENT")
        self.value_edit.clear()
        self.range_label.clear()
        self.error_label.clear()
        self.editor.hide()
        self.empty_hint.show()

    def focus_value(self) -> None:
        """Put the cursor in the value field with its text selected, ready to type."""
        if self.component is not None:
            self.value_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            self.value_edit.selectAll()

    def _reverse(self) -> None:
        if self.component is not None:
            self.reverse_requested.emit(self.component.id)

    def _toggle_switch(self) -> None:
        if isinstance(self.component, Switch):
            self.value_changed.emit(self.component.id, 0.0 if self.component.closed else 1.0)

    def _show_flip_time(self) -> None:
        moment = None if self.component is None else flip_time(self.component)
        self.flip_edit.setText("" if moment is None else format_si(moment, "s", digits=6))
        self._say_flip_error("")

    def _say_flip_error(self, text: str) -> None:
        self.flip_error.setText(text)
        self.flip_error.setVisible(bool(text))

    def _commit_flip_time(self) -> None:
        if not isinstance(self.component, Switch):
            return
        text = self.flip_edit.text().strip()
        current = self.component.flips_at
        if text == ("" if current is None else format_si(current, "s", digits=6)):
            self._say_flip_error("")
            return  # Leaving the field without editing must not add an undo step.
        moment = None
        if text and text.lower() != "never":
            low, high = FLIP_LIMITS
            try:
                moment = parse_quantity(text, "s").value
            except ValueError:
                self._say_flip_error(f"Couldn't read “{text}”. Try 50 ms, 2 s or 200u.")
                return
            if not low <= moment <= high:
                self._say_flip_error(
                    f"Pick a time between {format_si(low, 's')} and {format_si(high, 's')}."
                )
                return
        self._say_flip_error("")
        if moment != current:
            self.flip_time_changed.emit(self.component.id, moment)

    @staticmethod
    def _preferred_unit(kind: str, value: float) -> str:
        if kind == ComponentKind.BATTERY:
            return "mV" if value < 1.0 else "V"
        if kind == "capacitor":
            if value < 1e-9:
                return "pF"
            if value < 1e-6:
                return "nF"
            if value < 1e-3:
                return "μF"
            if value < 1:
                return "mF"
            return "F"
        if kind == "inductor":
            if value < 1e-3:
                return "μH"
            if value < 1:
                return "mH"
            return "H"
        if value >= 1e6 and kind == "resistor":
            return "MΩ"
        if value >= 1e3:
            return "kΩ"
        return "Ω"

    def _show_si_value(self) -> None:
        if self.component is None or self.component.kind not in KINDS_WITH_VALUE:
            return
        factor = _UNITS[self.component.kind.value][self.unit_combo.currentText()]
        self.value_edit.setText(f"{self._si_value / factor:.12g}")

    def _unit_changed(self) -> None:
        self._show_si_value()

    def _commit_value(self) -> None:
        if self.component is None or self.component.kind not in KINDS_WITH_VALUE:
            return
        if not self.value_edit.text().strip():
            self._show_si_value()
            return
        kind = self.component.kind.value
        try:
            parsed = parse_quantity(self.value_edit.text(), BASE_UNITS[kind])
        except ValueError:
            self.error_label.setText(
                f"Couldn't read “{self.value_edit.text().strip()}”. Try 4.7k, 10u, 4k7 or 0.001."
            )
            return
        factor = _UNITS[kind][self.unit_combo.currentText()]
        value = parsed.value if parsed.scaled else parsed.value * factor
        if value <= 0:
            self.error_label.setText("The value must be greater than zero.")
            return
        low, high = _TYPED_LIMITS[kind]
        if not low <= value <= high:
            unit = BASE_UNITS[kind]
            self.error_label.setText(
                f"Pick a value between {format_si(low, unit)} and {format_si(high, unit)}."
            )
            return
        self.error_label.clear()
        if parsed.scaled:
            # "4.7n" typed while showing μF: switch the unit so the field reads 4.7 nF.
            self.unit_combo.blockSignals(True)
            self.unit_combo.setCurrentText(self._preferred_unit(kind, value))
            self.unit_combo.blockSignals(False)
        unchanged = math.isclose(value, self._si_value, rel_tol=1e-12)
        self._si_value = value
        self._show_si_value()
        if unchanged:
            # Leaving the field without editing must not add an undo step.
            return
        self._start_slider_session()
        self.sync_slider_to_value()
        self.value_changed.emit(self.component.id, value)

    def sync_slider_to_value(self) -> None:
        if self.component is None or self.component.kind not in KINDS_WITH_VALUE:
            return
        low, high = _RANGES[self.component.kind.value]
        clipped = min(high, max(low, self._si_value))
        position = round(
            1000 * (math.log10(clipped) - math.log10(low)) / (math.log10(high) - math.log10(low))
        )
        self.slider.blockSignals(True)
        self.slider.setValue(position)
        self.slider.blockSignals(False)

    def _slider_changed(self, position: int) -> None:
        if self.component is None or self.component.kind not in KINDS_WITH_VALUE:
            return
        low, high = _RANGES[self.component.kind.value]
        exponent = math.log10(low) + position / 1000 * (math.log10(high) - math.log10(low))
        # Three significant figures: the slider yields 120 Ω, not 123.0268770812 Ω.
        self._si_value = float(f"{10**exponent:.3g}")
        self._show_si_value()
        self.value_adjusted.emit(self.component.id, self._si_value, self._slider_session)

    def _start_slider_session(self) -> None:
        self._slider_session += 1

    def _delete(self) -> None:
        if self.component is not None:
            self.delete_requested.emit(self.component.id)

    def _rotate(self) -> None:
        if self.component is not None:
            self.rotate_requested.emit(self.component.id)

    def _parallel(self) -> None:
        if self.component is not None:
            self.parallel_requested.emit(self.component.id)
