"""Classic toolbar icons and component symbols drawn with QPainter.

Icons use a 24 × 24 design grid and are rendered at 2× for high-density screens.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from .theme import ACCENT_DARK, COMPONENT_COLORS

_SCALE = 2


def _path(*points: tuple[float, float]) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(QPointF(*point))
    return path


def _fill(p: QPainter, color: str, outline: str | None = None) -> None:
    fill = QColor(color)
    pen = QPen(QColor(outline) if outline else fill.darker(155), 1.3)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(fill)


def _new(p: QPainter) -> None:
    _fill(p, "#ffffff", "#47648b")
    p.drawPath(_path((4, 2), (14, 2), (19, 7), (19, 22), (4, 22), (4, 2)))
    p.drawPath(_path((14, 2), (14, 7), (19, 7)))
    p.setPen(QPen(QColor("#278420"), 2.5))
    p.drawLine(QPointF(11, 10), QPointF(11, 18))
    p.drawLine(QPointF(7, 14), QPointF(15, 14))


def _open(p: QPainter) -> None:
    _fill(p, "#e5a53c")
    p.drawPath(_path((2, 5), (9, 5), (11, 7), (20, 7), (20, 20), (2, 20), (2, 5)))
    _fill(p, "#ffdb65", "#a16d0c")
    p.drawPath(_path((2, 20), (5, 10), (23, 10), (20, 20), (2, 20)))


def _save(p: QPainter) -> None:
    _fill(p, "#4979c6")
    p.drawPath(_path((3, 3), (17, 3), (21, 7), (21, 21), (3, 21), (3, 3)))
    p.fillRect(QRectF(7, 4, 9, 6), QColor("#e4e4e4"))
    p.fillRect(QRectF(12, 4, 2, 5), QColor("#404040"))
    p.fillRect(QRectF(6, 13, 12, 7), QColor("#ffffff"))
    p.drawLine(QPointF(8, 16), QPointF(16, 16))


def _undo(p: QPainter) -> None:
    _fill(p, "#4181d2")
    path = _path((2, 10), (11, 3), (11, 7))
    path.cubicTo(19, 7, 23, 12, 21, 21)
    path.cubicTo(19, 15, 16, 13, 11, 13)
    path.lineTo(11, 17)
    path.closeSubpath()
    p.drawPath(path)


def _redo(p: QPainter) -> None:
    p.translate(24, 0)
    p.scale(-1, 1)
    _undo(p)


def _play(p: QPainter) -> None:
    _fill(p, "#3b9f32")
    p.drawPolygon(QPolygonF([QPointF(5, 3), QPointF(21, 12), QPointF(5, 21)]))


def _pause(p: QPainter) -> None:
    _fill(p, "#db8421")
    for x in (5, 14):
        p.drawRect(QRectF(x, 3, 5, 18))


def _help(p: QPainter) -> None:
    _fill(p, "#2a6fc9")
    p.drawEllipse(QPointF(12, 12), 10, 10)
    font = QFont()
    font.setPixelSize(18)
    font.setBold(True)
    p.setFont(font)
    p.setPen(Qt.GlobalColor.white)
    p.drawText(QRectF(2, 2, 20, 20), Qt.AlignmentFlag.AlignCenter, "?")


def _examples(p: QPainter) -> None:
    _fill(p, "#ffcf36", "#9c6700")
    p.drawEllipse(QPointF(12, 9), 7, 7)
    p.drawRect(QRectF(9, 15, 6, 3))
    p.setPen(QPen(QColor("#555555"), 2))
    p.drawLine(QPointF(9, 20), QPointF(15, 20))
    p.drawLine(QPointF(10, 22), QPointF(14, 22))


def _rotate(p: QPainter) -> None:
    path = QPainterPath()
    path.arcMoveTo(QRectF(5, 5, 14, 14), 60)
    path.arcTo(QRectF(5, 5, 14, 14), 60, 280)
    p.drawPath(path)
    p.drawPath(_path((14, 3), (16, 6.5), (12.5, 8)))


def _parallel(p: QPainter) -> None:
    # "Duplicate": the parallel copy is a second component of the same kind.
    p.drawRoundedRect(QRectF(9, 9, 11, 11), 2, 2)
    p.drawPath(_path((15, 9), (15, 4), (4, 4), (4, 15), (9, 15)))


def _trash(p: QPainter) -> None:
    p.drawLine(QPointF(4, 7), QPointF(20, 7))
    p.drawPath(_path((9, 7), (9, 4), (15, 4), (15, 7)))
    p.drawPath(_path((6, 7), (7, 20), (17, 20), (18, 7)))
    p.drawLine(QPointF(10, 11), QPointF(10, 16))
    p.drawLine(QPointF(14, 11), QPointF(14, 16))


def _magnifier(p: QPainter) -> None:
    p.setBrush(QColor("#cceaff"))
    p.drawEllipse(QPointF(10, 10), 7, 7)
    p.drawLine(QPointF(14.5, 14.5), QPointF(20, 20))


def _zoom_in(p: QPainter) -> None:
    _magnifier(p)
    p.drawLine(QPointF(7, 10), QPointF(13, 10))
    p.drawLine(QPointF(10, 7), QPointF(10, 13))


def _zoom_out(p: QPainter) -> None:
    _magnifier(p)
    p.drawLine(QPointF(7, 10), QPointF(13, 10))


def _fit(p: QPainter) -> None:
    for x, y, dx, dy in ((4, 4, 1, 1), (20, 4, -1, 1), (4, 20, 1, -1), (20, 20, -1, -1)):
        p.drawPath(_path((x, y + 5 * dy), (x, y), (x + 5 * dx, y)))


def _edit(p: QPainter) -> None:
    p.drawPath(_path((5, 19), (6, 15), (16, 5), (19, 8), (9, 18), (5, 19)))
    p.drawLine(QPointF(14, 7), QPointF(17, 10))


_ICONS: dict[str, Callable[[QPainter], None]] = {
    "new": _new,
    "open": _open,
    "save": _save,
    "undo": _undo,
    "redo": _redo,
    "play": _play,
    "pause": _pause,
    "help": _help,
    "examples": _examples,
    "rotate": _rotate,
    "parallel": _parallel,
    "trash": _trash,
    "zoom-in": _zoom_in,
    "zoom-out": _zoom_out,
    "fit": _fit,
    "edit": _edit,
}

ICON_NAMES = tuple(_ICONS)


@cache
def icon(name: str, color: str = ACCENT_DARK, size: int = 24) -> QIcon:
    """An icon drawn on the 24 × 24 grid, e.g. ``icon("undo")``."""
    pixmap = QPixmap(size * _SCALE, size * _SCALE)
    pixmap.setDevicePixelRatio(_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    painter.scale(size / 24, size / 24)
    pen = QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _ICONS[name](painter)
    painter.end()
    return QIcon(pixmap)


def _meter(painter: QPainter, half: float, letter: str, rotation: float) -> None:
    painter.drawLine(QPointF(-half, 0), QPointF(-20, 0))
    painter.drawLine(QPointF(20, 0), QPointF(half, 0))
    painter.save()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(0, 0), 20, 20)
    font = QFont()
    font.setPixelSize(22)
    font.setBold(True)
    painter.setFont(font)
    # The letter stays upright whatever way the part is turned.
    painter.rotate(-rotation)
    painter.drawText(QRectF(-20, -20, 40, 40), Qt.AlignmentFlag.AlignCenter, letter)
    painter.restore()


def draw_component_symbol(
    painter: QPainter,
    kind: str,
    width: float = 124.0,
    *,
    closed: bool = False,
    glow: float = 0.0,
    glow_color: str = "#facc15",
    rotation: float = 0.0,
) -> None:
    """Draw a part's schematic symbol centred on the origin, terminal a on the left.

    ``closed`` sets a switch's lever; ``glow`` (0 to 1) lights a lamp; ``rotation``
    is how far the part is turned, so a meter's letter can stay upright.
    """
    half = width / 2
    if kind == "lamp":
        painter.drawLine(QPointF(-half, 0), QPointF(-18, 0))
        painter.drawLine(QPointF(18, 0), QPointF(half, 0))
        painter.save()
        if glow > 0.0:
            halo = QColor(glow_color)
            halo.setAlphaF(min(1.0, 0.25 + 0.75 * glow))
            painter.setBrush(halo)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, 0), 18 + 10 * glow, 18 + 10 * glow)
        painter.restore()
        painter.drawEllipse(QPointF(0, 0), 18, 18)
        painter.drawLine(QPointF(-12.7, -12.7), QPointF(12.7, 12.7))
        painter.drawLine(QPointF(-12.7, 12.7), QPointF(12.7, -12.7))
    elif kind == "battery":
        # Long plate +, short plate −; terminal a (left) is the + end.
        painter.drawLine(QPointF(-half, 0), QPointF(-7, 0))
        painter.drawLine(QPointF(-7, -20), QPointF(-7, 20))
        painter.drawLine(QPointF(7, -10), QPointF(7, 10))
        painter.drawLine(QPointF(7, 0), QPointF(half, 0))
    elif kind in ("ammeter", "voltmeter"):
        _meter(painter, half, "A" if kind == "ammeter" else "V", rotation)
    elif kind == "switch":
        painter.drawLine(QPointF(-half, 0), QPointF(-22, 0))
        painter.drawLine(QPointF(22, 0), QPointF(half, 0))
        painter.save()
        painter.setBrush(painter.pen().color())
        painter.drawEllipse(QPointF(-22, 0), 3, 3)
        painter.drawEllipse(QPointF(22, 0), 3, 3)
        painter.restore()
        if closed:
            painter.drawLine(QPointF(-22, 0), QPointF(22, 0))
        else:
            painter.drawLine(QPointF(-22, 0), QPointF(18, -18))
    elif kind == "capacitor":
        painter.drawLine(QPointF(-8, -12), QPointF(-8, 12))
        painter.drawLine(QPointF(8, -12), QPointF(8, 12))
        painter.drawLine(QPointF(-half, 0), QPointF(-8, 0))
        painter.drawLine(QPointF(8, 0), QPointF(half, 0))
    elif kind == "inductor":
        path = QPainterPath(QPointF(-half, 0))
        path.lineTo(-48, 0)
        for center in (-38.0, -14.0, 10.0, 34.0):
            path.cubicTo(center - 10, -18, center + 10, -18, center + 14, 0)
        path.lineTo(half, 0)
        painter.drawPath(path)
    else:
        path = QPainterPath(QPointF(-half, 0))
        zigzag = (-50.0, -42.0, -28.0, -14.0, 0.0, 14.0, 28.0, 42.0, 50.0)
        heights = (0.0, -12.0, 12.0, -12.0, 12.0, -12.0, 12.0, -12.0, 0.0)
        for x, y in zip(zigzag, heights, strict=True):
            path.lineTo(x, y)
        path.lineTo(half, 0)
        painter.drawPath(path)


@cache
def component_icon(kind: str) -> QIcon:
    """A coloured schematic symbol for the component palette."""
    width, height = 56, 24
    pixmap = QPixmap(width * _SCALE, height * _SCALE)
    pixmap.setDevicePixelRatio(_SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(width / 2, height / 2)
    painter.scale(width / 132, width / 132)
    color, _background = COMPONENT_COLORS[kind]
    pen = QPen(QColor(color), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    draw_component_symbol(painter, kind)
    painter.end()
    return QIcon(pixmap)
