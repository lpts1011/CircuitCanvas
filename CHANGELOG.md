# Changelog

## 0.7.0

Circuits with capacitors and inductors now calculate much faster, and editing them is
smoother. The answers are the same as in 0.6.0. Your saved circuits still open, and files saved
in 0.7 also open in 0.6, without the new adaptive setting.

### Added

- **Adaptive time steps**, under **Tools**. The app takes smaller steps where a voltage or
  current changes quickly, and larger ones where little happens. The setting is saved with
  the circuit. It is off by default, and circuits with a timed switch always use even steps.
- **OpenGL waveform rendering**, under **View**, draws the graphs with your graphics card. It
  is off by default. If your computer does not support it, the app goes back to normal drawing.

### Changed

- **Faster calculation.** Circuits that change over time are now solved by a small built-in
  library written in Rust. In our test, a resistor and capacitor with 2,001 points calculated
  more than 20 times faster. Circuits with a timed switch, or with a loop made only of wires,
  do not use the new library.
- **Smoother editing.** Changing a value updates just that part instead of redrawing the whole
  circuit, and a calculation that is no longer needed is stopped early.
- For circuits that change over time, **Steps** is worked out when you open it, so it no
  longer slows down every edit.

## 0.6.0

Charge a capacitor, then watch it discharge: a switch can now flip part-way through a run,
with the working for each part. This version also corrects readings that were wrong in some
circuits with capacitors, so updating is recommended.

### Added

- **A switch can flip part-way through the run.** Type `switch opens 50ms` or
  `switch closes 2 s`, or give a switch a time in the Details panel. Capacitors keep their
  voltage and inductors their current as it flips, so a capacitor can charge and then
  discharge. The graphs mark the moment, the switch on the canvas moves, Kirchhoff's laws
  follow it, and **Steps** solves each part with its own time constant and formula. Files
  with such a switch need version 0.6 or newer; other files still open in 0.5.
- A new example, *Charging, then discharging, a capacitor*.
- **Steps** combines capacitors, and inductors, in series and in parallel, and shares the
  answer out again. **Find a Value** works for them too.
- More ways to type a circuit: `4R7`, `100R`, `1,000`, `12 volts: 100` and
  `12V 100 + 200`. A value such as `0.1u` asks for its unit.

### Changed

- A flat app icon on plain dark blue.

### Fixed

- A capacitor connected straight across a battery (such as `12 V: 100 || 10uF`) made the
  battery's current swing between large positive and negative values at every sample. It
  now reads the steady current.
- Parts in series could show slightly different currents at the same moment while a
  capacitor charged. Every reading now belongs to exactly the moment shown, and agrees
  with the formula in **Steps** to all the digits on screen.
- An open circuit with an inductor, capacitors and a voltmeter in series could show
  enormous voltages and currents instead of zero.
- Two ammeters or closed switches side by side no longer upset very small currents
  elsewhere in the circuit.
- **Find a Value** finds the answers either side of a balance point (a balanced bridge, or
  two batteries that nearly cancel) instead of saying there are none.
- Dragging one of several selected parts moves all of them, as one undo step, instead of
  the others jumping back when the mouse is released.
- **Parallel copy** no longer fails after every wire has been deleted, or in an old file
  that does not say where its parts go.
- Opening a damaged file, or one that is not a circuit, shows a message instead of failing
  silently. Files saved with a byte-order mark now open.
- Values with an absurd exponent (`1e999999k`) are reported as unreadable, and **Tidy
  Layout** explains when a circuit has too many parts.
- **Steps** finds the resistance a capacitor sees by series and parallel when a dead end
  (a voltmeter or open switch branch) hangs off the circuit, writes "+ 6 V" rather than
  "− −6 V" in node equations, and appears for circuits that mix very fast and very slow parts.
- A typed circuit may start with `v1 = 12 V:` in any case, with or without spaces.
- **Steps** says that a part is shorted instead of calling it a dead end.
- A message above the circuit no longer covers the part it is about.

## 0.5.0

CircuitCanvas now solves circuit problems, not only simulates them: type a circuit, read
the worked steps, and save them as a PDF. It also has a new look and eight kinds of part.

### Added

- **Steps**: the circuit solved by hand, with a table of every answer. Series and parallel,
  node voltages for circuits that do not reduce, time constants and formulas, and RLC
  damping. Each solution is checked against the matrix solver before it is shown. Circuits
  that do not change with time open on it, instead of on flat graphs.
- **Type a circuit**: `12 V: 100 + (200 || 300)` draws a tidy circuit, and a drawn one is
  shown as text. **Tidy Layout** redraws a circuit neatly.
- **Find a Value** works backwards from a current, voltage, power or time constant, and
  suggests the nearest standard (E24) resistor.
- **Export Solution (PDF)** and **Copy Solution**.
- A Windows 95 look that matches Integral Calculator.
- New parts for the classroom: a **lamp** that glows with the power it takes, extra
  **batteries** (added with their + end on round the loop, so they add up), an ideal
  **ammeter** and **voltmeter**, and a **switch** you open or close with a double-click.
  An open switch, or a voltmeter in series, still solves and says why no current flows;
  an ammeter across a battery, or two batteries side by side, is explained as a short.
- Every part shows a blue + and − by its ends and an orange arrow on one lead, so the
  sign of its voltage and current is clear; the tooltip and help explain the convention.
- **Open Recent** in the File menu, and an **autosave** every 30 seconds that offers
  unsaved work back if the app closes before you save.
- When Auto shortens the time span to keep a ringing circuit's oscillation visible, a
  note beside the graph numbers says so.
- **Reverse + and −** for an extra battery (Details panel or right-click), so it can
  work against the main battery. Rotating only turns the picture.
- Four new examples: lamps in series and parallel, measuring with meters, an open
  switch, and two batteries in series.
- An ammeter connected across a part (the way a voltmeter goes) gets a note saying it
  shorts that part out and should go in series.
- Two closed switches (or ammeters) side by side now work, sharing the current,
  instead of being rejected.

### Fixed

- Kirchhoff's laws show values with units ("40 mA") instead of "0.0399777".
- The whole circuit no longer slips under the zoom buttons when it is fitted.
- The autosave could delete the unsaved work it was offering back if the recovery
  question stayed open for 30 seconds. Autosave now waits for the answer; choosing
  Discard forgets the copy; a second copy of the app keeps no autosave of its own, so
  two windows never overwrite one copy; and the recent-files list is saved atomically.
  A file double-clicked while recovery is offered still opens afterwards.
- A branch behind an open switch with a voltmeter in it no longer stops the whole
  circuit from solving; it reads 0 V and 0 A, like a real dead branch. A voltmeter whose
  other end touches nothing no longer shows the battery voltage.
- Extra batteries now read like the main battery: current out of the + end, positive
  current and power while giving energy (and the arrow on the card says so). The CSV
  export's battery columns follow the same convention, as `battery_current_a` and
  `battery_power_w`.
- "Recalculating…" now also clears Kirchhoff's laws, the time slider and the banner;
  moving, rotating or rerouting no longer blanks the readings, since nothing changed
  electrically.
- Files with the new parts are saved as schema version 3, so CircuitCanvas 0.4 reports
  them as needing a newer version rather than as malformed; other files stay version 2.
- The voltmeter's and ammeter's note in the Details panel is no longer cut off, and the
  Parallel / Rotate / Delete buttons fit a narrow panel.

- A part dropped on a wire's end (beside the battery, at a corner or a junction) now sits
  where it fits whole, with bare wire on both sides, instead of covering the battery or
  sticking out past the corner. Where a wire has no room, the part stays loose beside it,
  and only a wire with room lights up while you drag.
- After an edit, the readings, status and graph of the old circuit are no longer shown as
  if they belonged to the new one: readings show "—", the status says "Recalculating…",
  the graph is dimmed and playback stops until the edited circuit is solved.
- A spare ring of wire no longer adds an empty "0 = 0" current law to Kirchhoff's laws.
- Parts added after deleting every wire no longer overlap each other, and the status names
  them as unconnected instead of saying the loop is open.
- The graph's numbers have a row of their own and fit on a 1024 × 700 screen; the plots
  are taller there and always label 0 on the vertical axis.
- "Final voltage" is now "Voltage at end": a ringing circuit's automatic span is shortened
  to keep the oscillation visible, so the end of the span need not be the steady state.
  The Auto tooltip, help, README and mathematics notes say so.

## 0.4.2

Fixes for crashes and wrong results that ordinary exploration could reach. This is the first
download since 0.4.0, so it also brings the tidier building from 0.4.1: added parts never
land on top of each other, parallel copies stack neatly, and deleting a part keeps the
circuit complete.

### Fixed

- Dropping a part on the very end of a wire, or right-clicking "Add … here" next to a dot,
  now puts it into the wire instead of failing.
- Clicking a palette part after deleting every wire adds it beside the battery.
- Editing while the circuit plays no longer mixes the new circuit with the old numbers.
- Opening a document while another is still being solved can no longer show the old
  document's results.
- A file whose wires point at missing parts is refused with a clear message, and the open
  circuit stays as it was.
- A spare ring of wire joined to nothing no longer makes the whole circuit unsolvable.
- The automatic time span shows the ringing of a lightly damped RLC circuit, and no longer
  misses a slow part beside a much faster one.
- The "bypassed" note no longer suggests dragging the part onto the wire, which did nothing.
- Choosing an equation group in Kirchhoff's laws clears the previous equation and outline.
- Saving writes the whole file first and then swaps it in, so a crash cannot leave it half
  written.
- Typing `2e-1` as the time span means 0.2 s; the table shows values with units; typed part
  values far outside a sensible range are refused.
- The graph header shortens with "…" on small windows, and the plots keep a usable height.

## 0.4.1

Building a circuit no longer leaves you with a mess to clean up.

### Changed

- **Added components never land on top of each other.** Clicking Resistor, Capacitor, or
  Inductor puts the new part on a clear stretch of wire. When the loop is full it grows wider
  to make room, and one Undo takes back both the part and the extra room.
- **Parallel copies stack neatly.** A parallel copy sits beside the original on empty canvas,
  joined by two straight leads, instead of on top of whatever was nearby.
- **Deleting a part keeps the circuit complete.** The wire closes up behind a part that was
  in series, a parallel branch disappears together with its leads, and no wire is left
  ending in empty space.
- **A loose wire end is an orange dot you can drag** onto a dot or a wire to finish it. No
  Shift key is needed, and the wire simply gets longer.
- The view zooms out by itself when a part the app placed would be off screen.
- A new part faces along its wire, so no wire runs hidden underneath it.
- Current arrows are evenly spaced and move at the same pace on every wire; short wires no
  longer carry a cluster of four.
- When a wire joins both ends of a part, a note above the circuit explains why that part
  reads 0 V and 0 A and how to fix it.

### Fixed

- The "Series and parallel resistors" example had wires running underneath a resistor. All
  five examples are redrawn with the same layout the app produces
  (`scripts/make_examples.py`).

## 0.4.0

The "usable by anyone" release: CircuitCanvas now explains itself, picks sensible
simulation settings, protects your work, and ships as a downloadable app.

### New

- **Download and run** without Python: a macOS (Apple silicon) app and a Windows app are
  built for every release, plus a Python wheel for everything else.
- **Automatic time span.** The simulation covers about five of the circuit's slowest time
  constants, so an RC with τ = 10 s is simulated for 50 s instead of 0.1 s. Type your own
  span (`200 ms`, `2 s`) to override it.
- **Type values the way engineers write them:** `4.7k`, `10u`, `4k7`, `2.2 MΩ`, `330 ohm`.
- **Double-click to edit:** a component opens its value; the battery opens its voltage.
- **Menu bar** with File, Edit, View, and Help, including **File → Open Example** with five
  ready-made circuits and **Help → Quick Start Guide** (F1) and **Keyboard Shortcuts**.
- **"Start here" card** on an empty circuit, and tooltips on every control and canvas item.
- **Delete anything:** wires, junction dots, and wire bends, not only components.
- **Save As**, a file name in the title bar, and a prompt before New, Open, or Quit
  discards unsaved changes.
- **Export CSV** with nothing selected saves every component in one table.
- **Fit view** (⌘/Ctrl 0) and zoom shortcuts; the whole circuit is shown when a file opens.
- An app icon, and double-clicking a saved `.circuitcanvas` file in Finder opens it.

### Changed

- **A clearer layout.** Components to add are on the left, the circuit in the middle, and a
  Details panel on the right shows either the whole circuit or the selected component with
  large voltage, current, power, and energy readings. Graphs fill the bottom, with voltage and
  current in separate plots. Play and a time slider sit at the top with the current moment
  ("t = 10 ms of 50 ms"); the canvas, readings, graphs, and laws all follow it, and the dashed
  line on a graph can be dragged too.
- Voltage is always blue and current always orange, on the canvas and in the graphs.
- Play runs the whole time span in about six seconds (adjustable) and stops at the end; before,
  1× was real time, so a 25 ms circuit finished before you could see it.
- When the circuit cannot be solved, a plain-language message appears above it, the component
  causing it is outlined in red, and stale numbers and graphs are hidden.
- Right-click menus on components, wires, junctions, bends, the battery, and empty canvas.
- Drawing a wire feels direct: it follows the pointer with right-angle bends exactly as it will
  be drawn, snaps onto a dot or wire within reach (the target turns green; possible targets
  are ringed), can be started from just beside a dot, and never leaves a dangling end when
  released in empty space. Connecting to the middle of a wire is one undo step; Esc cancels.
- Dropping a component near a wire inserts it there (the target wire glows while you drag), and dragging a loose component onto a wire connects it.
- Kirchhoff's laws have readable names (Junction 1, Loop 1, R1: Ohm's law).
- Icons in the toolbar, symbols on the component buttons, a light theme, the system font, and
  upright labels on rotated components.
- Scrolling or a two-finger swipe now pans the canvas. Zoom with ⌘/Ctrl + scroll or a pinch;
  zoom is limited to 20–400 % so the circuit can no longer shrink out of sight.
- Values are shown with SI prefixes everywhere (`10 kΩ`, `4.7 nF`, `1.188 mA`) instead of
  `10000 Ω`, `2.2e+06 Ω`, or `6.969e-11 A`.
- One slider drag, or one battery-voltage edit, is a single undo step. The battery voltage and
  the time span are now part of undo history.
- Bundled examples were redrawn as tidy loops and live inside the package.

### Fixed

- The Inspector's **Rotate** button did nothing.
- Every recalculation made the Equations panel select components on the canvas, so Delete or
  Rotate could act on components you never chose. Equation highlighting is now a separate
  outline, shown only on the Equations tab.
- Adding a component left the previously selected one selected too, so the Inspector could
  edit the wrong component and Delete removed both.
- The Inspector kept showing a component after it was deselected.
- On startup the battery was outside the visible canvas.
- Clicking a component marked the circuit as changed and added an undo step.
- The window could open larger than a small screen.
- Saving or exporting to a location that cannot be written crashed instead of showing a message.

## 0.3.1

- Delete or Backspace removes the selected component.

## 0.3.0

- Start from an editable closed loop; wires follow horizontal, vertical, or 45° paths.

## 0.2.0

- Free wiring with junctions, Kirchhoff equation browser, and animated current arrows.
