"""Export the worked solution as a PDF: picture, answers and every step."""

from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QUrl
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import QGraphicsScene

from circuitcanvas.study.worked import WorkedSolution

from .export import render_scene
from .solution_html import answers_html, steps_html
from .theme import FONT


def export_solution_pdf(
    path: str | Path,
    scene: QGraphicsScene,
    solution: WorkedSolution,
    *,
    title: str,
    typed: str | None,
) -> None:
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(16, 14, 16, 14), QPageLayout.Unit.Millimeter)
    writer.setTitle(title)
    writer.setCreator("CircuitCanvas")
    writer.setResolution(96)

    document = QTextDocument()
    font = QFont(FONT)
    font.setStyleHint(QFont.StyleHint.TypeWriter)
    font.setPixelSize(12)
    document.setDefaultFont(font)
    page = writer.pageLayout().paintRectPixels(writer.resolution())
    document.setPageSize(page.size().toSizeF())
    picture = render_scene(scene)
    document.addResource(QTextDocument.ResourceType.ImageResource, QUrl("circuit"), picture)
    # Large enough to read, but never so tall that it takes the page from the answers.
    width = min(page.width() - 10, page.height() * 0.38 * picture.width() / picture.height())
    heading = f"<p>{escape(typed)}</p>" if typed else ""
    document.setHtml(
        f"<h2>{escape(title)}</h2>{heading}"
        f'<p align="center"><img src="circuit" width="{int(width)}"></p>'
        f"<h3>Answers</h3>{answers_html(solution)}"
        f"<h3>Solution steps</h3>{steps_html(solution, links=False)}"
    )
    document.print_(writer)
    if not Path(path).exists() or Path(path).stat().st_size == 0:
        raise OSError(f"{path} could not be written")
