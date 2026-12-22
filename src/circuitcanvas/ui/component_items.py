"""Vector schematic items used by the circuit scene."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (
    QGraphicsObject,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)

from circuitcanvas.domain.components import Battery, Component, Lamp, Switch, flip_time
from circuitcanvas.domain.wiring import TerminalRef
from circuitcanvas.formatting import format_component_value, format_si

from .icons import draw_component_symbol
from .theme import (
    ACCENT,
    BORDER,
    COMPONENT_COLORS,
    CURRENT,
    CURRENT_BG,
    CURRENT_TEXT,
    DANGER,
    DANGER_BG,
    INFO_BG,
    INFO_BORDER,
    INFO_TEXT,
    KIND_NAMES,
    LAMP_GLOW,
    TEXT,
    TEXT_MUTED,
    VOLTAGE,
    VOLTAGE_BG,
    VOLTAGE_TEXT,
    WINDOW,
)
from .wire_items import TerminalItem

HIGHLIGHT_FILL = "#fef3c7"
HIGHLIGHT_EDGE = "#d97706"


def _font(point_size: float, *, bold: bool = False) -> QFont:
    font = QFont()
    font.setPixelSize(round(point_size * 4 / 3))
    font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    return font


def _draw_chip(
    painter: QPainter, center: QPointF, text: str, fill: str, color: str, font: QFont
) -> None:
    metrics = QFontMetricsF(font)
    width = metrics.horizontalAdvance(text) + 12
    height = metrics.height() + 4
    rect = QRectF(center.x() - width / 2, center.y() - height / 2, width, height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(fill))
    painter.drawRect(rect)
    painter.setPen(QColor(color))
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class BatteryItem(QGraphicsObject):
    def __init__(self, voltage: float, source_id: str = "V1") -> None:
        super().__init__()
        self.voltage = voltage
        self.highlighted = False
        self.terminals = {
            "a": TerminalItem(TerminalRef(source_id, "a"), self),
            "b": TerminalItem(TerminalRef(source_id, "b"), self),
        }
        self.terminals["a"].setPos(0, -70)
        self.terminals["b"].setPos(0, 70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_voltage(voltage)

    def set_voltage(self, voltage: float) -> None:
        self.voltage = voltage
        self.update()
        self.setToolTip(
            f"Battery: {format_si(voltage, 'V')} DC, switched on at t = 0.\n"
            "Double-click to change the voltage."
        )

    def boundingRect(self) -> QRectF:
        return QRectF(-42, -70, 136, 140)

    def set_highlighted(self, highlighted: bool) -> None:
        if highlighted != self.highlighted:
            self.highlighted = highlighted
            self.update()

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        del option, widget
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.highlighted:
            painter.setBrush(QColor(HIGHLIGHT_FILL))
            painter.setPen(QPen(QColor(HIGHLIGHT_EDGE), 2, Qt.PenStyle.DashLine))
            painter.drawRect(self.boundingRect().adjusted(1, 1, -1, -1))
        painter.setPen(QPen(QColor(VOLTAGE), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(-24, -14), QPointF(24, -14))
        painter.drawLine(QPointF(-14, 16), QPointF(14, 16))
        painter.drawLine(QPointF(0, -70), QPointF(0, -14))
        painter.drawLine(QPointF(0, 16), QPointF(0, 70))
        painter.setPen(QColor(VOLTAGE_TEXT))
        painter.setFont(_font(9, bold=True))
        painter.drawText(QRectF(-40, -24, 16, 16), Qt.AlignmentFlag.AlignCenter, "+")
        painter.drawText(QRectF(-40, 10, 16, 16), Qt.AlignmentFlag.AlignCenter, "−")
        # The voltage sits beside the plates so it never covers a wire.
        painter.setFont(_font(11, bold=True))
        painter.drawText(
            QRectF(32, -12, 62, 24),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            format_si(self.voltage, "V"),
        )


class GuideItem(QGraphicsObject):
    """A "start here" card shown on a circuit that has no components yet."""

    WIDTH = 600.0
    HEIGHT = 130.0
    LINES = (
        ("Start here", True),
        ("Have a problem to solve? Type the circuit in the box above.", False),
        ("Prefer to draw? Click Resistor, then Capacitor, on the left.", False),
        ("Examples has ready-made circuits. F1 opens Help.", False),
    )

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(10)

    def boundingRect(self) -> QRectF:
        return QRectF(-self.WIDTH / 2, -self.HEIGHT / 2, self.WIDTH, self.HEIGHT)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        del option, widget
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(BORDER), 1.5))
        painter.setBrush(QColor(WINDOW))
        painter.drawRect(self.boundingRect())
        y = -self.HEIGHT / 2 + 14
        for text, heading in self.LINES:
            painter.setFont(_font(16 if heading else 14, bold=heading))
            painter.setPen(QColor(INFO_TEXT if heading else TEXT))
            height = 29.0 if heading else 24.0
            painter.drawText(
                QRectF(-self.WIDTH / 2 + 20, y, self.WIDTH - 40, height),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )
            y += height


class DropTargetItem(QGraphicsObject):
    def boundingRect(self) -> QRectF:
        return QRectF(-94, -36, 188, 72)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        del option, widget
        pen = QPen(QColor(INFO_BORDER), 2, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QColor(INFO_BG))
        painter.drawRect(self.boundingRect().adjusted(1, 1, -1, -1))
        painter.setPen(QColor(INFO_TEXT))
        painter.drawText(self.boundingRect(), Qt.AlignmentFlag.AlignCenter, "Drop a component here")


class ComponentItem(QGraphicsObject):
    """A component card: name and value, schematic symbol, and live voltage/current chips."""

    moved = Signal(str, float, float)
    COLORS = COMPONENT_COLORS

    def __init__(self, component: Component) -> None:
        super().__init__()
        self.component = component
        self.voltage_text = "—"
        self.current_text = "—"
        self.measurement_text = "V —  ·  I —"
        #: How brightly a lamp shines, 0 to 1.
        self.glow = 0.0
        #: A switch as it is at the moment shown; one that flips starts as it is set.
        self.closed_now = isinstance(component, Switch) and component.closed
        # Equation highlight is separate from selection so it never changes
        # what Delete or Rotate act on.
        self.highlighted = False
        #: Outlined in red when the circuit cannot be solved because of this component.
        self.problem = False
        self.terminals = {
            "a": TerminalItem(TerminalRef(component.id, "a"), self),
            "b": TerminalItem(TerminalRef(component.id, "b"), self),
        }
        self.terminals["a"].setPos(-84, 0)
        self.terminals["b"].setPos(84, 0)
        self.setFlags(
            QGraphicsObject.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsObject.GraphicsItemFlag.ItemIsMovable
            | QGraphicsObject.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        if isinstance(component, Switch):
            action = "double-click to open or close it"
        elif component.kind.value in ("ammeter", "voltmeter"):
            action = "click to see its reading"
        else:
            action = "double-click to edit the value"
        if isinstance(component, Battery):
            signs = (
                "Signs: its voltage is the + end minus the − end, and its current is\n"
                "positive when it flows out of the + end (the small orange arrow), as\n"
                "for the main battery: positive power means it is giving energy."
            )
        else:
            signs = (
                "Signs: its voltage is the + end minus the − end, and its current is\n"
                "positive when it flows the way the small orange arrow points."
            )
        self.setToolTip(
            f"{KIND_NAMES[component.kind.value]} {component.id}: drag to move · {action} · "
            "right-click for more\n\n" + signs
        )

    @property
    def vertical(self) -> bool:
        return round(self.rotation()) % 180 == 90

    def boundingRect(self) -> QRectF:
        # Vertical components are drawn wider so upright labels fit beside the symbol.
        return QRectF(-84, -66, 168, 132) if self.vertical else QRectF(-84, -49, 168, 98)

    def itemChange(self, change: QGraphicsObject.GraphicsItemChange, value: object) -> object:
        if change == QGraphicsObject.GraphicsItemChange.ItemRotationChange:
            self.prepareGeometryChange()
        elif change == QGraphicsObject.GraphicsItemChange.ItemPositionHasChanged:
            scene = self.scene()
            if scene is not None and hasattr(scene, "component_dragging"):
                scene.component_dragging(self)
        return super().itemChange(change, value)

    def set_highlighted(self, highlighted: bool) -> None:
        if highlighted != self.highlighted:
            self.highlighted = highlighted
            self.update()

    def set_problem(self, problem: bool) -> None:
        if problem != self.problem:
            self.problem = problem
            self.update()

    def set_moment(self, moment: float) -> None:
        """Draw a switch that flips part-way through as it is at this moment."""
        if isinstance(self.component, Switch):
            self.closed_now = self.component.closed_at(moment)
            self.update()

    def set_measurement(self, voltage: float, current: float) -> None:
        self.voltage_text = format_si(voltage, "V")
        self.current_text = format_si(current, "A")
        self.measurement_text = f"{self.voltage_text}  ·  {self.current_text}"
        if isinstance(self.component, Lamp):
            # Brightness follows power; the square root matches how the eye sees it.
            share = abs(voltage * current) / Lamp.RATED_POWER
            self.glow = min(1.0, math.sqrt(share)) if share > 1e-6 else 0.0
        self.update()

    def clear_measurement(self) -> None:
        self.voltage_text = "—"
        self.current_text = "—"
        self.measurement_text = "V —  ·  I —"
        self.glow = 0.0
        self.update()

    @property
    def shows_voltage(self) -> bool:
        """An ammeter shows only its current; everything else shows its voltage."""
        return self.component.kind.value != "ammeter"

    @property
    def shows_current(self) -> bool:
        """A voltmeter shows only its voltage; everything else shows its current."""
        return self.component.kind.value != "voltmeter"

    def _card_colors(self) -> tuple[QColor, QPen]:
        _color, background = self.COLORS[self.component.kind.value]
        if self.problem:
            # A problem stays visible even on the selected component.
            fill = INFO_BG if self.isSelected() else DANGER_BG
            return QColor(fill), QPen(QColor(DANGER), 2.5, Qt.PenStyle.DashLine)
        if self.isSelected():
            return QColor(INFO_BG), QPen(QColor(ACCENT), 2.5)
        if self.highlighted:
            return QColor(HIGHLIGHT_FILL), QPen(QColor(HIGHLIGHT_EDGE), 2, Qt.PenStyle.DashLine)
        return QColor(background), QPen(QColor(BORDER), 1)

    def paint(
        self, painter: QPainter, option: QStyleOptionGraphicsItem, widget: QWidget | None = None
    ) -> None:
        del option, widget
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        fill, border = self._card_colors()
        painter.setBrush(fill)
        painter.setPen(border)
        painter.drawRect(self.boundingRect().adjusted(1, 1, -1, -1))
        color, _background = self.COLORS[self.component.kind.value]
        symbol = QPen(QColor(color), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        symbol.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(symbol)
        draw_component_symbol(
            painter,
            self.component.kind.value,
            closed=self.closed_now,
            glow=self.glow,
            glow_color=LAMP_GLOW,
            rotation=self.rotation(),
        )
        self._paint_current_arrow(painter)

        # Text is drawn upright whatever the item's rotation.
        painter.save()
        painter.rotate(-self.rotation())
        self._paint_polarity(painter)
        if self.vertical:
            self._paint_vertical_labels(painter)
        else:
            self._paint_horizontal_labels(painter)
        painter.restore()

    def _paint_current_arrow(self, painter: QPainter) -> None:
        """A small arrow on the lead by terminal a: the way positive current flows."""
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(CURRENT))
        if isinstance(self.component, Battery):
            # A battery's current is counted out of its + end, like the main battery.
            arrow = [QPointF(-77, 0), QPointF(-68, -5), QPointF(-68, 5)]
        else:
            arrow = [QPointF(-66, 0), QPointF(-75, -5), QPointF(-75, 5)]
        painter.drawPolygon(QPolygonF(arrow))
        painter.restore()

    def _paint_polarity(self, painter: QPainter) -> None:
        """ "+" by terminal a and "−" by terminal b: what the voltage reading compares.

        The painter is already turned back upright, so the marks are placed where
        the turned terminals are, and never read as "|" on an upright part.
        """
        turn = QTransform().rotate(self.rotation())
        painter.setPen(QColor(VOLTAGE))
        painter.setFont(_font(10, bold=True))
        for text, spot in (("+", QPointF(-74, -13)), ("−", QPointF(74, -13))):
            center = turn.map(spot)
            painter.drawText(
                QRectF(center.x() - 8, center.y() - 8, 16, 16), Qt.AlignmentFlag.AlignCenter, text
            )

    def _paint_horizontal_labels(self, painter: QPainter) -> None:
        painter.setPen(QColor(TEXT))
        title = self._title()
        size = next(
            (
                size
                for size in (10, 9, 8)
                if QFontMetricsF(_font(size, bold=True)).horizontalAdvance(title) <= 160
            ),
            7,
        )
        painter.setFont(_font(size, bold=True))
        painter.drawText(QRectF(-80, -45, 160, 20), Qt.AlignmentFlag.AlignCenter, title)
        chips = self._chips()
        # A meter has one reading: it gets a bigger chip.
        chip_font = _font(9 if len(chips) > 1 else 11, bold=len(chips) == 1)
        metrics = QFontMetricsF(chip_font)
        widths = [metrics.horizontalAdvance(text) + 12 for text, _fill, _color in chips]
        gap = 6.0
        left = -(sum(widths) + gap * (len(chips) - 1)) / 2
        for (text, fill, color), width in zip(chips, widths, strict=True):
            _draw_chip(painter, QPointF(left + width / 2, 33), text, fill, color, chip_font)
            left += width + gap

    def _chips(self) -> list[tuple[str, str, str]]:
        chips = []
        if self.shows_voltage:
            chips.append((self.voltage_text, VOLTAGE_BG, VOLTAGE_TEXT))
        if self.shows_current:
            chips.append((self.current_text, CURRENT_BG, CURRENT_TEXT))
        return chips

    def _paint_vertical_labels(self, painter: QPainter) -> None:
        # Terminals sit at the top and bottom, so labels go beside the symbol:
        # name and value on the left, voltage and current on the right.
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        painter.setPen(QColor(TEXT))
        painter.setFont(_font(10, bold=True))
        painter.drawText(QRectF(-66, -30, 50, 18), right, self.component.id)
        painter.setPen(QColor(TEXT_MUTED))
        painter.setFont(_font(9))
        # "opens at 50 ms" is too long for one line here: the time goes below.
        value, _, moment = self._setting().partition(" at ")
        painter.drawText(QRectF(-66, -10, 50, 18), right, value)
        painter.drawText(QRectF(-66, 6, 50, 18), right, moment)
        chips = self._chips()
        chip_font = _font(8 if len(chips) > 1 else 10, bold=len(chips) == 1)
        spots = (-12.0, 12.0) if len(chips) > 1 else (0.0,)
        for (text, fill, color), y in zip(chips, spots, strict=True):
            _draw_chip(painter, QPointF(40, y), text, fill, color, chip_font)

    def _setting(self) -> str:
        part = self.component
        return format_component_value(part.kind.value, part.value, flip_time(part))

    def _title(self) -> str:
        value = self._setting()
        return f"{self.component.id} · {value}" if value else self.component.id

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        position = self.scenePos()
        self.moved.emit(self.component.id, position.x(), position.y())
