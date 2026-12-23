"""Built-in help: quick start guide, keyboard shortcuts, and About."""

from __future__ import annotations

from collections.abc import Iterable
from html import escape

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout, QWidget

from circuitcanvas import __version__

REPOSITORY_URL = "https://github.com/lpts1011/CircuitCanvas"

_STYLE = """
<style>
  body { color: #000000; line-height: 1.45; }
  h2 { margin: 4px 0 8px 0; }
  h3 { margin: 16px 0 6px 0; color: #003c74; }
  li { margin-bottom: 5px; }
  code { background: #e0e0e0; padding: 1px 4px; }
  td { padding: 4px 14px 4px 0; vertical-align: top; }
  .muted { color: #404040; }
</style>
"""

QUICK_START_HTML = (
    _STYLE
    + """
<h2>Solve a problem</h2>
<ol>
  <li><b>Type the circuit</b> in the box above the canvas and press Enter:
  <code>12 V: 100 + (200 || 300)</code>. <code>+</code> means in series, <code>||</code>
  means in parallel, and brackets group.</li>
  <li><b>Read the steps</b> below it. They solve the circuit the way you would on paper,
  with every answer in a table. Click a step's title to outline its parts.
  <b>Copy</b> and <b>Save PDF</b> keep the whole solution.</li>
  <li><b>Work backwards</b> with <b>Find value…</b>: say which part may change and the
  current, voltage, power or time constant you want. For a resistor you also get the
  nearest one sold (E24 series).</li>
</ol>
<p>Parts you can type: <code>100</code> or <code>4.7k</code> (resistors),
<code>10uF</code>, <code>22mH</code>, <code>lamp 12</code>, <code>battery 6V</code>
(<code>battery -6V</code> works against the main one), <code>switch open</code>,
<code>switch opens 50ms</code>, <code>ammeter</code>, <code>voltmeter</code>. Name them if you like:
<code>R1 = 100</code>. The box always shows the drawn circuit as text, as long as it is
made of series and parallel parts.</p>

<h2>Build a circuit by hand</h2>
<ol>
  <li><b>Add a component.</b> Click a part on the left: <i>Resistor</i>, <i>Lamp</i>,
  <i>Capacitor</i>, <i>Inductor</i>, <i>Battery</i>, <i>Switch</i>, <i>Ammeter</i> or
  <i>Voltmeter</i>. It is placed in series where there is room, and the loop grows when it
  gets crowded. You can also drag it onto the exact wire you want.</li>
  <li><b>Set its value.</b> Double-click the component, or select it and use the
  <i>Details</i> panel on the right. Type values such as <code>4.7k</code>,
  <code>10u</code> or <code>4k7</code>, or drag the slider.</li>
  <li><b>Watch it work.</b> Press <b>Play</b> at the top, or drag the time slider next to
  it. Every component shows its voltage (blue) and current (orange) at that moment, and
  <b>Graphs</b>, below the canvas, shows the whole response over time.</li>
</ol>

<h3>Wiring by hand</h3>
<ul>
  <li>Drag from a terminal dot (orange = not connected yet) towards another dot or a wire.
  The wire snaps on when you get close and the target turns <b>green</b>; release there.
  Releasing anywhere else adds nothing, and Esc cancels.</li>
  <li>Ending on a wire joins it with a junction dot. Wires that merely cross are
  <i>not</i> connected.</li>
  <li>A wire with a loose end shows an orange dot there: drag that dot onto a dot or a
  wire to finish it. Shift-drag a junction dot to start a new wire from it. Double-click
  a wire to add a bend that you can drag.</li>
  <li><b>Parallel copy</b> (in the Details panel, or right-click) adds a copy of the
  selected component side by side with it, already wired.</li>
  <li>Select anything and press <b>Delete</b> to remove it, or right-click it for more
  choices. Deleting a component in series closes the wire behind it, so the circuit
  stays complete. Every edit can be undone.</li>
</ul>

<h3>Lamps, batteries, meters and switches</h3>
<ul>
  <li>A <b>lamp</b> is a resistor that glows brighter the more power it takes (fully at
  12 W). Two lamps in series share the battery and shine less. Its resistance stays
  the same however hot it gets, which a real filament's does not.</li>
  <li>An extra <b>battery</b> goes in with its + end (the long plate) facing on round the
  loop, so it adds to the main battery. Click <b>Reverse + and −</b> (or right-click
  it) to turn it against the main battery. Batteries here are ideal: no internal
  resistance, so their voltage never sags.</li>
  <li>An <b>ammeter</b> has no resistance and shows only current: put it in series. A
  <b>voltmeter</b> lets no current through and shows only voltage: connect it across a
  part. An ammeter across a battery or across a part, or a voltmeter in series, gets
  a message saying what happens and why. Like real meters, a voltmeter across a part
  that no current reaches reads 0 V.</li>
  <li>Double-click a <b>switch</b> to open or close it. Closed it is a wire, open it is a
  gap; the circuit is worked out again from the moment the battery is connected. Two
  closed switches side by side share the current equally.</li>
  <li>To <b>flip a switch part-way through</b>, select it and type a time in
  <i>Details</i>, or type <code>switch opens 50ms</code> or <code>switch closes 2 s</code>
  in the circuit box. Capacitors keep their voltage and inductors their current as it
  flips, so you can charge a capacitor and then watch it discharge. The graphs mark the
  moment, and <b>Steps</b> solves each part in turn. Try the example <i>Charging, then
  discharging, a capacitor</i>.</li>
</ul>

<h3>Understanding what you see</h3>
<ul>
  <li><b>Signs</b>: every part has a small blue <b>+</b> and <b>−</b> by its ends and an
  orange arrow on one lead. Its voltage is the + end minus the − end, and its current
  is positive when it flows the way the arrow points. A negative reading just means
  the other way round. Batteries are the exception, so they read like the main
  battery: a battery's arrow points out of its + end, and its current and power are
  positive while it gives energy.</li>
  <li><b>Time span</b>: <i>Auto</i> simulates long enough for capacitors to charge and
  inductor currents to settle (about five time constants). A circuit that rings for
  a long time gets a shorter span, so the oscillation stays visible; it may not have
  settled by the end. Type your own value to override it.</li>
  <li><b>Kirchhoff's laws tab</b>: the current law (KCL) for every junction, the voltage
  law (KVL) for every loop, and each component's own law, with the solved numbers
  filled in. ✓ means the equation balances.</li>
  <li>If the circuit cannot be solved, a message above the circuit says what to fix and
  the component that causes it is outlined in red.</li>
  <li><b>Your work is kept safe</b>: unsaved changes are copied aside every 30 seconds,
  and offered back if CircuitCanvas closes before you save. <b>File ▸ Open Recent</b>
  lists the circuits you opened or saved lately.</li>
</ul>

<h3>Moving around</h3>
<p>Scroll to pan. Zoom with ⌘/Ctrl + scroll or a trackpad pinch. ⌘/Ctrl 0 fits the whole
circuit. For ready-made circuits, choose <b>File ▸ Open Example</b>.</p>
"""
)

_GESTURES = (
    ("Click a palette button", "Add that component in series"),
    ("Drag a palette button onto a wire", "Insert the component there"),
    ("Drag from a terminal dot", "Draw a wire"),
    ("Drag an orange loose wire end", "Continue that wire"),
    ("Shift + drag a junction dot", "Draw a wire from a junction"),
    ("Double-click a wire", "Add a draggable bend"),
    ("Double-click a component", "Edit its value (a switch opens or closes)"),
    ("Double-click the battery", "Edit the battery voltage"),
    ("Scroll / two-finger swipe", "Pan the canvas"),
    ("⌘/Ctrl + scroll, or pinch", "Zoom"),
)


def shortcuts_html(actions: Iterable[QAction]) -> str:
    """Build the shortcut table from the live actions so it never goes stale."""
    rows = []
    for action in actions:
        shortcuts = [
            shortcut.toString(QKeySequence.SequenceFormat.NativeText)
            for shortcut in action.shortcuts()
            if not shortcut.isEmpty()
        ]
        if shortcuts:
            name = action.text().replace("&", "").rstrip("…").rstrip(".")
            rows.append((" or ".join(shortcuts), name))
    keyboard = "".join(f"<tr><td><b>{escape(k)}</b></td><td>{escape(v)}</td></tr>" for k, v in rows)
    mouse = "".join(
        f"<tr><td><b>{escape(k)}</b></td><td>{escape(v)}</td></tr>" for k, v in _GESTURES
    )
    return (
        _STYLE
        + "<h2>Keyboard shortcuts</h2><table>"
        + keyboard
        + "</table><h3>Mouse and trackpad</h3><table>"
        + mouse
        + "</table>"
    )


ABOUT_HTML = (
    _STYLE
    + f"""
<h2>CircuitCanvas {escape(__version__)}</h2>
<p>Type or draw a circuit and get the answer with its working: resistors, lamps,
capacitors, inductors, batteries, switches and meters.</p>
<p class="muted">Circuits are solved with Modified Nodal Analysis and implicit
trapezoidal integration, with no external simulator.</p>
<p>Released under the MIT License.<br>
<a href="{REPOSITORY_URL}">{REPOSITORY_URL}</a></p>
"""
)


class HelpDialog(QDialog):
    """A small non-modal window that shows rich help text."""

    def __init__(self, title: str, html: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 620)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setHtml(html)
        layout.addWidget(self.browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
