"""The window onto the canvas: panning, zooming, drops, menus and messages."""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QNativeGestureEvent,
    QPainter,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsItem,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QMenu,
    QToolButton,
    QWidget,
)

from circuitcanvas.domain.components import Battery

from .circuit_scene import CircuitScene
from .component_items import BatteryItem, ComponentItem
from .icons import icon
from .theme import DANGER, INFO_TEXT, KIND_NAMES, PALETTE_KINDS, WARNING_TEXT
from .wire_items import JunctionItem, RouteHandleItem, WireItem


class CircuitView(QGraphicsView):
    """Pannable, zoomable view that accepts component MIME drops.

    Plain wheel and two-finger trackpad scrolling pan the canvas. Zooming uses
    Ctrl/Cmd + wheel, a trackpad pinch, or the zoom actions, and stays between
    ``MIN_ZOOM`` and ``MAX_ZOOM`` so the circuit can never vanish.
    """

    MIN_ZOOM = 0.2
    MAX_ZOOM = 4.0
    FIT_MARGIN = 48.0

    #: Right-click "Edit value" and "Add parallel copy" on a component.
    edit_requested = Signal(str)
    parallel_requested = Signal(str)

    def __init__(self, scene: CircuitScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setObjectName("circuitView")
        self.setAcceptDrops(True)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setFrameShape(QFrame.Shape.NoFrame)
        # Scrolling and dragging still pan; the bars themselves are only clutter here.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._build_overlays()

    # ----- Overlays: problem banner and zoom buttons ---------------------------------

    def _build_overlays(self) -> None:
        self.banner = QFrame(self)
        self.banner.setObjectName("banner")
        banner_layout = QHBoxLayout(self.banner)
        banner_layout.setContentsMargins(12, 8, 12, 8)
        self.banner_label = QLabel()
        self.banner_label.setWordWrap(True)
        banner_layout.addWidget(self.banner_label)
        self.banner.hide()

        self.controls = QFrame(self)
        self.controls.setObjectName("canvasControls")
        controls_layout = QHBoxLayout(self.controls)
        controls_layout.setContentsMargins(3, 3, 3, 3)
        controls_layout.setSpacing(2)
        self.zoom_buttons: dict[str, QToolButton] = {}
        for name, tip, slot in (
            ("zoom-out", "Zoom out (⌘/Ctrl −)", self.zoom_out),
            ("zoom-in", "Zoom in (⌘/Ctrl +)", self.zoom_in),
            ("fit", "Show the whole circuit (⌘/Ctrl 0)", self.fit_circuit),
        ):
            button = QToolButton()
            button.setIcon(icon(name))
            button.setIconSize(QSize(18, 18))
            button.setToolTip(tip)
            button.clicked.connect(slot)
            controls_layout.addWidget(button)
            self.zoom_buttons[name] = button
        self._place_overlays()

    def show_banner(self, kind: str, text: str) -> None:
        """Show a message above the circuit; ``kind`` is "problem" or "info"."""
        color = WARNING_TEXT if kind == "problem" else INFO_TEXT
        mark = "⚠" if kind == "problem" else "ℹ"
        self.banner.setProperty("kind", kind)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner_label.setText(f"<span style='color:{color}'><b>{mark}</b>&nbsp; {text}</span>")
        self.banner.show()
        self._place_overlays()

    def hide_banner(self) -> None:
        self.banner.hide()

    def _place_overlays(self) -> None:
        width = min(620, max(200, self.width() - 40))
        layout = self.banner.layout()
        height = (
            layout.heightForWidth(width)
            if layout is not None and layout.hasHeightForWidth()
            else self.banner.sizeHint().height()
        )
        self.banner.setFixedSize(width, height)
        self.banner.move((self.width() - width) // 2, 12)
        self.controls.adjustSize()
        self.controls.move(
            self.width() - self.controls.width() - 12,
            self.height() - self.controls.height() - 12,
        )
        self.banner.raise_()
        self.controls.raise_()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place_overlays()

    def show_all_if_hidden(self) -> None:
        """Show the whole circuit again if part of it is off screen.

        Used after the app itself places something (a clicked component, a parallel
        copy), which may land outside the view or widen the circuit.
        """
        scene = self.scene()
        if scene is None:
            return
        bounds = scene.itemsBoundingRect()
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        if not visible.contains(bounds):
            self.fit_circuit()

    def reveal(self, component_ids: set[str] | tuple[str, ...]) -> None:
        """Scroll so the given components are on screen."""
        scene = self.scene()
        if not isinstance(scene, CircuitScene):
            return
        items = [scene.component_items[i] for i in component_ids if i in scene.component_items]
        if not items:
            return
        bounds = items[0].sceneBoundingRect()
        for item in items[1:]:
            bounds = bounds.united(item.sceneBoundingRect())
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        covered = not self.banner.isHidden() and self.mapFromScene(
            bounds
        ).boundingRect().intersects(self.banner.geometry())
        if covered or not visible.contains(bounds):
            # Show the whole circuit so the problem is seen in context.
            self.fit_circuit()

    # ----- Right-click menus ----------------------------------------------------------

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        menu = self.build_context_menu(event.pos())
        if menu is not None:
            menu.exec(event.globalPos())
            event.accept()

    def build_context_menu(self, view_pos: QPoint) -> QMenu | None:
        """The menu for whatever is under ``view_pos`` (kept separate so tests can inspect it)."""
        scene = self.scene()
        if not isinstance(scene, CircuitScene):
            return None
        scene_pos = self.mapToScene(view_pos)
        item: QGraphicsItem | None = scene.itemAt(scene_pos, self.transform())
        while item is not None and not isinstance(
            item, (ComponentItem, BatteryItem, WireItem, JunctionItem, RouteHandleItem)
        ):
            item = item.parentItem()
        menu = QMenu(self)
        if isinstance(item, ComponentItem):
            component_id = item.component.id
            scene.select_only(component_id)
            menu.addAction(
                icon("edit"), "Edit value…", lambda: self.edit_requested.emit(component_id)
            )
            menu.addAction(icon("rotate"), "Rotate", lambda: scene.rotate_component(component_id))
            if isinstance(item.component, Battery):
                menu.addAction("Reverse + and −", lambda: scene.reverse_component(component_id))
            menu.addAction(
                icon("parallel"),
                "Add parallel copy",
                lambda: self.parallel_requested.emit(component_id),
            )
            menu.addSeparator()
            menu.addAction(icon("trash", DANGER), "Delete", scene.delete_selected)
        elif isinstance(item, BatteryItem):
            menu.addAction(icon("edit"), "Change voltage…", scene.source_activated.emit)
        elif isinstance(item, WireItem):
            wire_item = item
            menu.addAction(
                "Add a bend here", lambda: scene.add_route_handle_at(wire_item.wire.id, scene_pos)
            )
            menu.addSeparator()
            menu.addAction(
                icon("trash", DANGER), "Delete wire", lambda: self._delete_only(wire_item)
            )
        elif isinstance(item, JunctionItem):
            junction = item
            menu.addAction(
                icon("trash", DANGER),
                "Delete junction and its wires",
                lambda: self._delete_only(junction),
            )
        elif isinstance(item, RouteHandleItem):
            handle = item
            menu.addAction(icon("trash", DANGER), "Remove bend", lambda: self._delete_only(handle))
        else:
            for kind in PALETTE_KINDS:
                menu.addAction(
                    f"Add {KIND_NAMES[kind].lower()} here",
                    lambda chosen=kind: scene.place_component(chosen, scene_pos),
                )
            menu.addSeparator()
            menu.addAction(icon("fit"), "Show the whole circuit", self.fit_circuit)
        return menu

    @staticmethod
    def _delete_only(item: QGraphicsItem) -> None:
        scene = item.scene()
        if not isinstance(scene, CircuitScene):
            return
        scene.clearSelection()
        item.setSelected(True)
        scene.delete_selected()

    @property
    def zoom_level(self) -> float:
        return self.transform().m11()

    def zoom_by(self, factor: float, *, under_mouse: bool = False) -> None:
        current = self.zoom_level
        target = min(self.MAX_ZOOM, max(self.MIN_ZOOM, current * factor))
        if math.isclose(target, current, rel_tol=1e-9):
            return
        anchor = (
            QGraphicsView.ViewportAnchor.AnchorUnderMouse
            if under_mouse
            else QGraphicsView.ViewportAnchor.AnchorViewCenter
        )
        previous_anchor = self.transformationAnchor()
        self.setTransformationAnchor(anchor)
        self.scale(target / current, target / current)
        self.setTransformationAnchor(previous_anchor)

    def zoom_in(self) -> None:
        self.zoom_by(1.25)

    def zoom_out(self) -> None:
        self.zoom_by(1 / 1.25)

    def fit_circuit(self) -> None:
        """Show the whole circuit, never magnifying a small one beyond 100 %."""
        scene = self.scene()
        if scene is None:
            return
        bounds = scene.itemsBoundingRect()
        if bounds.isEmpty():
            return
        margin = self.FIT_MARGIN
        bounds = bounds.adjusted(-margin, -margin, margin, margin)
        self.resetTransform()
        self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
        if not self.banner.isHidden():
            # Leave room for the problem banner so it never covers the circuit.
            reserve = (self.banner.height() + 16) / max(self.zoom_level, 1e-6)
            bounds = bounds.adjusted(0, -reserve, 0, 0)
        self._show_whole(bounds)
        circuit = self.mapFromScene(scene.itemsBoundingRect()).boundingRect()
        if circuit.intersects(self.controls.geometry()):
            # Likewise for the zoom buttons in the corner.
            covered = circuit.bottom() - self.controls.geometry().top() + 8
            self._show_whole(bounds.adjusted(0, 0, 0, 2 * covered / max(self.zoom_level, 1e-6)))

    def _show_whole(self, bounds: QRectF) -> None:
        self.resetTransform()
        self.fitInView(bounds, Qt.AspectRatioMode.KeepAspectRatio)
        fitted = self.zoom_level
        clamped = min(1.0, max(self.MIN_ZOOM, fitted))
        if not math.isclose(clamped, fitted, rel_tol=1e-9):
            self.resetTransform()
            self.scale(clamped, clamped)
        self.centerOn(bounds.center())

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y() or event.pixelDelta().y()
            if delta:
                self.zoom_by(1.15 ** (delta / 120.0), under_mouse=True)
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:
        if self._handle_pinch(event):
            return True
        return super().viewportEvent(event)

    def event(self, event: QEvent) -> bool:
        if self._handle_pinch(event):
            return True
        return super().event(event)

    def _handle_pinch(self, event: QEvent) -> bool:
        if event.type() != QEvent.Type.NativeGesture or not isinstance(event, QNativeGestureEvent):
            return False
        if event.gestureType() != Qt.NativeGestureType.ZoomNativeGesture:
            return False
        self.zoom_by(1.0 + event.value(), under_mouse=True)
        event.accept()
        return True

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat("application/x-circuitcanvas-component"):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def _snap_tolerance(self) -> float:
        """The snap distance in scene units, so it feels the same at any zoom."""
        return CircuitScene.SNAP_DISTANCE / max(self.zoom_level, 1e-6)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if not event.mimeData().hasFormat("application/x-circuitcanvas-component"):
            super().dragMoveEvent(event)
            return
        event.acceptProposedAction()
        scene = self.scene()
        if isinstance(scene, CircuitScene):
            scene.set_drop_highlight(
                scene.joinable_wire(
                    self.mapToScene(event.position().toPoint()), self._snap_tolerance()
                )
            )

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        scene = self.scene()
        if isinstance(scene, CircuitScene):
            scene.set_drop_highlight(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if not event.mimeData().hasFormat("application/x-circuitcanvas-component"):
            super().dropEvent(event)
            return
        payload = event.mimeData().data("application/x-circuitcanvas-component").data()
        kind = bytes(payload).decode()
        scene = self.scene()
        assert isinstance(scene, CircuitScene)
        scene_pos = self.mapToScene(event.position().toPoint())
        scene.set_drop_highlight(None)
        scene.place_component(kind, scene_pos, self._snap_tolerance())
        event.acceptProposedAction()
