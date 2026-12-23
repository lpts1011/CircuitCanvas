"""Render the README screenshot: a typed circuit with its worked solution.

    python scripts/capture_screenshot.py

Renders off screen at 2x so the image stays sharp on high-density displays.
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_SCALE_FACTOR", "2")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from circuitcanvas.app import configure_application
from circuitcanvas.study.notation import parse_circuit
from circuitcanvas.ui.main_window import MainWindow

TARGET = Path("docs/images/circuitcanvas-main.png")


def main() -> int:
    app = QApplication([])
    configure_application(app)
    window = MainWindow(debounce_ms=0)
    window.resize(1500, 900)
    window.show()
    window.build_typed(parse_circuit("9 V: 100 + (220 || 330 || (100 + 47)) + 68"))

    def prepare_capture() -> None:
        window.statusBar().clearMessage()
        window.view.fit_circuit()
        QTimer.singleShot(300, capture)

    def capture() -> None:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        window.repaint()
        app.processEvents()
        if not window.grab().save(str(TARGET)):
            raise RuntimeError(f"Could not save {TARGET}")
        print(f"Saved {TARGET}")
        window.scene.command_stack.mark_clean()
        app.quit()

    QTimer.singleShot(1500, prepare_capture)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
