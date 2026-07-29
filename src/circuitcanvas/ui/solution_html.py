"""A worked solution as HTML (for the Steps view and the PDF) and as plain text."""

from __future__ import annotations

import re
from html import escape

from circuitcanvas.study.worked import WorkedSolution

from .theme import ACCENT_DARK, BORDER, TEXT_SECONDARY, WINDOW

# "V_R1" and "ω_d" get real subscripts, and "e^(−t/10 ms)" a real superscript.
_SUBSCRIPT = re.compile(r"(?<=\w)_(\w+)")
_POWER = re.compile(r"\^(\((?:[^()]|\([^()]*\))*\))")


def _formula(text: str) -> str:
    text = _POWER.sub(lambda match: f"<sup>{match[1][1:-1]}</sup>", escape(text))
    return _SUBSCRIPT.sub(r"<sub>\1</sub>", text)


def steps_html(solution: WorkedSolution, *, links: bool = True) -> str:
    """Numbered steps; with ``links`` each title is clickable (``step:3``)."""
    rows = []
    for number, step in enumerate(solution.steps, start=1):
        title = _formula(step.title)
        if links and step.component_ids:
            title = (
                f'<a href="step:{number - 1}" style="color:{ACCENT_DARK};'
                f'text-decoration:none">{title}</a>'
            )
        lines = "".join(f"<div>{_formula(line)}</div>" for line in step.lines)
        rows.append(
            f'<tr><td bgcolor="{WINDOW}" align="center" width="34"><b>{number}</b></td>'
            f'<td><b style="color:{ACCENT_DARK}">{title}</b>{lines}</td></tr>'
        )
    return (
        f'<table width="100%" border="1" cellspacing="0" cellpadding="5" '
        f'style="border-collapse:collapse;border-color:{BORDER}">{"".join(rows)}</table>'
    )


def answers_html(solution: WorkedSolution) -> str:
    """The table of final voltages, currents and powers."""
    head = "".join(
        f'<td bgcolor="{WINDOW}"><b>{name}</b></td>' for name in ("Part", "Value", "V", "I", "P")
    )
    body = "".join(
        "<tr>"
        + "".join(
            # A value and its unit never part ("37.89" on one line, "mA" on the next).
            f"<td{' align=right' if index else ''}>"
            f"{escape(cell).replace(' ', '&nbsp;') or '&nbsp;'}</td>"
            for index, cell in enumerate(
                ("Battery" if row.component_id == "V1" else row.component_id,)
                + (row.value, row.voltage, row.current, row.power)
            )
        )
        + "</tr>"
        for row in solution.rows
    )
    return (
        f'<table width="100%" border="1" cellspacing="0" cellpadding="4" '
        f'style="border-collapse:collapse;border-color:{BORDER}"><tr>{head}</tr>{body}</table>'
        f'<p style="color:{TEXT_SECONDARY}">'
        + (
            "Negative means against the arrow on the part."
            if solution.resistive
            else "Final values, long after the battery is connected. Negative means against "
            "the arrow on the part."
        )
        + "</p>"
    )


def solution_text(solution: WorkedSolution, typed: str | None) -> str:
    """Plain text for pasting into a document or message."""
    blocks = [f"Circuit: {typed}"] if typed else []
    for number, step in enumerate(solution.steps, start=1):
        blocks.append("\n".join((f"{number}. {step.title}", *(f"   {x}" for x in step.lines))))
    header = ("Part", "Value", "V", "I", "P")
    table = [
        header,
        *(
            (row.component_id, row.value, row.voltage, row.current, row.power)
            for row in solution.rows
        ),
    ]
    widths = [max(len(row[column]) for row in table) for column in range(len(header))]
    blocks.append(
        "\n".join(
            "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
            for row in table
        )
    )
    return "\n\n".join(blocks) + "\n"
