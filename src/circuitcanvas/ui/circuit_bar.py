"""The line above the canvas for typing a whole circuit at once."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from circuitcanvas.study.notation import NotationError, TypedCircuit, parse_circuit

EXAMPLE = "12 V: 100 + (200 || 300)"


class CircuitBar(QWidget):
    build_requested = Signal(object)  # TypedCircuit
    find_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("circuitBar")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        label = QLabel("Circuit:")
        label.setObjectName("sectionTitle")
        row.addWidget(label)
        self.edit = QLineEdit()
        self.edit.setToolTip(
            "The circuit as text. Change it, or type a new one, and press Enter.\n\n"
            "  +   in series          ||   in parallel          ( )   group\n\n"
            "Parts: 100, 4.7k (resistors), 10uF, 22mH, lamp 12, battery 6V,\n"
            "switch open, switch opens 50ms, ammeter, voltmeter.\n"
            "Name them if you like: R1 = 100."
        )
        label.setBuddy(self.edit)
        row.addWidget(self.edit, 1)
        self.build_button = QPushButton("Build")
        self.build_button.setObjectName("primaryButton")
        self.build_button.setToolTip("Draw the typed circuit (Undo brings the old one back)")
        row.addWidget(self.build_button)
        self.find_button = QPushButton("Find value…")
        self.find_button.setToolTip("Work backwards: which resistor gives the current you want?")
        row.addWidget(self.find_button)
        layout.addLayout(row)
        self.error = QLabel()
        self.error.setObjectName("errorText")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)

        self.edit.returnPressed.connect(self._build)
        self.edit.textEdited.connect(lambda _text: self._show_error(""))
        self.build_button.clicked.connect(self._build)
        self.find_button.clicked.connect(self.find_requested.emit)
        self.show_circuit(None, empty=True)

    def show_circuit(self, text: str | None, *, empty: bool = False) -> None:
        """Show the drawn circuit as text, unless someone is in the middle of typing."""
        if self.edit.hasFocus() and self.edit.isModified():
            return
        self._show_error("")
        self.edit.setText(text or "")
        self.edit.setCursorPosition(0)
        self.edit.setPlaceholderText(
            f"Type a circuit, e.g. {EXAMPLE}"
            if empty or text
            else f"Not only series and parallel. Type a new one, e.g. {EXAMPLE}"
        )

    def focus_text(self) -> None:
        self.edit.setFocus()
        self.edit.selectAll()

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _build(self) -> None:
        try:
            typed: TypedCircuit = parse_circuit(self.edit.text())
        except NotationError as problem:
            self._show_error(str(problem))
            return
        self._show_error("")
        self.edit.setModified(False)
        self.build_requested.emit(typed)
