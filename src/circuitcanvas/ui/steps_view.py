"""The Steps view: the circuit solved by hand, with a table of every answer beside it."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from circuitcanvas.study.worked import WorkedSolution

from .solution_html import answers_html, steps_html

NO_STEPS = (
    "<p>There is no short method by hand for this circuit: it has several energy-storing "
    "parts that act on each other, or it never settles to one final state.</p>"
    "<p>The simulation still solves it exactly. Use <b>Graphs</b> to see how it behaves, and "
    "the <b>Kirchhoff's laws</b> tab for its equations.</p>"
)


def _pane(title: str) -> tuple[QFrame, QTextBrowser]:
    """A white, sunken text area under a title bar, like the steps in Integral Calculator."""
    frame = QFrame()
    frame.setObjectName("textPane")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    bar = QLabel(title)
    bar.setObjectName("paneTitle")
    layout.addWidget(bar)
    browser = QTextBrowser()
    browser.setObjectName("paneText")
    browser.setOpenLinks(False)
    browser.document().setDocumentMargin(0)
    layout.addWidget(browser, 1)
    return frame, browser


class StepsView(QWidget):
    #: The parts a clicked step is about.
    step_selected = Signal(tuple)
    #: Below this width both columns would be cramped: one column, answers first.
    NARROW = 720

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.solution: WorkedSolution | None = None
        self._narrow = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        steps_pane, self.steps = _pane("Solution steps")
        self.steps.setToolTip("Click a step's title to outline its parts in the circuit")
        self.steps.anchorClicked.connect(self._step_clicked)
        self.answers_pane, self.answers = _pane("Answers")
        layout.addWidget(steps_pane, 11)
        layout.addWidget(self.answers_pane, 9)
        self._dimming = QGraphicsOpacityEffect(self)
        self._dimming.setOpacity(1.0)
        self.setGraphicsEffect(self._dimming)

    def set_solution(self, solution: WorkedSolution | None) -> None:
        same = solution == self.solution and self.steps.toPlainText()
        self.solution = solution
        self.set_dimmed(False)
        if not same:
            self._render()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if (event.size().width() < self.NARROW) != self._narrow:
            self._narrow = not self._narrow
            self._render()

    def _render(self) -> None:
        solution = self.solution
        # Changing a value redraws the same steps with new numbers: stay where the
        # reader was instead of jumping back to the top.
        place = self.steps.verticalScrollBar().value()
        self.answers_pane.setVisible(solution is not None and not self._narrow)
        if solution is None:
            self.steps.setHtml(f'<div style="margin:10px">{NO_STEPS}</div>')
            self.answers.clear()
            return
        html = steps_html(solution)
        if self._narrow:
            html = f"{answers_html(solution)}{html}"
        self.steps.setHtml(html)
        self.answers.setHtml(answers_html(solution))
        self.steps.verticalScrollBar().setValue(place)

    def set_dimmed(self, dimmed: bool) -> None:
        self._dimming.setOpacity(0.35 if dimmed else 1.0)

    def _step_clicked(self, link: QUrl) -> None:
        if self.solution is None:
            return
        number = int(link.path())
        self.step_selected.emit(self.solution.steps[number].component_ids)
