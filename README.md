<img src="assets/icon/CircuitCanvas.png" alt="" width="96" align="right">

# CircuitCanvas

**Type or draw a circuit and get the answer with its working.** Write `12 V: 100 + (200 || 300)`, or click parts onto a battery loop. CircuitCanvas draws it, finds the voltage, current and power of every part, and shows the steps the way you would write them on paper: series and parallel, node voltages, time constants. It can also work backwards from the current you want to the resistor you need.

![CircuitCanvas with a typed circuit of six resistors drawn on the canvas, its numbered solution steps, and a table of the voltage, current and power of every part](docs/images/circuitcanvas-main.png)

## Download

Get the app from the [latest release](https://github.com/lpts1011/CircuitCanvas/releases/latest). No Python or setup is needed.

| Your computer | Download | The first time you open it |
|---|---|---|
| Mac with Apple silicon (M1 or newer) | `CircuitCanvas-…-macOS-AppleSilicon.zip` | Unzip it and drag **CircuitCanvas** into Applications. Because the app is not notarized by Apple, macOS says it cannot verify the developer: open **System Settings → Privacy & Security** and click **Open Anyway**. |
| Windows 10 or 11 (64-bit) | `CircuitCanvas-…-Windows-x64.zip` | Unzip the whole folder, then run **CircuitCanvas.exe** inside it. If SmartScreen appears, click **More info → Run anyway**. |
| Intel Mac, Linux, or anything else | `circuitcanvas-…-py3-none-any.whl` | Install it with Python 3.12 or newer (`python -m pip install <file>`), then run `circuitcanvas`. You can also [run from source](#run-from-source). |

## Solve a homework problem

1. Type the circuit in the box above the canvas and press Enter. `+` is series, `||` is parallel, brackets group: `9 V: 100 + (220 || 330 || (100 + 47)) + 68`.
2. Read the numbered steps and the table of answers. Click a step to outline its parts on the circuit.
3. **Save PDF…** keeps the circuit, the answers and the steps on paper; **Copy** gives them as text.
4. **Find value…** works backwards: "change R2 so that the current of R1 is 20 mA" gives R2 = 500 Ω, and the nearest resistor you can buy.

Typed parts can be `4.7k`, `10uF`, `22mH`, `lamp 12`, `battery 6V` (`-6V` to oppose the main one), `switch open`, `switch opens 50ms`, `ammeter` and `voltmeter`, with a name if you like (`R1 = 100`). The box also shows any series-parallel circuit you draw as text, and **Tools → Tidy Layout** redraws it neatly.

## Your first circuit in one minute

1. **Click Resistor** on the left. It drops into the battery loop and the circuit is solved: the resistor shows its voltage (blue) and current (orange), and arrows show the current flowing. Keep clicking to add more: each part gets its own clear stretch of wire, and the loop grows when it fills up.
2. **Click Capacitor.** Now it is an RC circuit, and the graph shows the capacitor charging, and **Steps** gives its time constant and formula.
3. **Double-click the resistor** and type `10k`. The capacitor charges more slowly, and the time span grows automatically so you still see the whole curve.
4. Press **Play** at the top to watch it happen, or drag the time slider next to it. Open the **Kirchhoff's laws** tab to see the laws with the solved numbers filled in.

Stuck? **Help → Quick Start Guide** (F1) explains the rest, and **Examples** has ten ready-made circuits. Saved circuits (`.circuitcanvas` files) open with a double-click on macOS.

## Why this project exists

CircuitCanvas connects three subjects that are often taught separately:

- circuit theory and Kirchhoff's laws;
- differential equations and numerical integration; and
- interactive software engineering.

The application does not call an external circuit simulator. Its Python solver assembles a Modified Nodal Analysis system for the circuit and integrates the resulting linear descriptor equation over time.

## Highlights

- **Worked solutions**: series and parallel reduction, dead ends, batteries in series, the node-voltage method for bridges and several sources, time constants and formulas for one capacitor or inductor (or several in series or parallel), damping and peak for a series RLC. Every solution is checked against the matrix solver before it is shown; if the two disagree, no steps are shown
- **Circuits as text**, both ways: type one to draw it, or draw one and copy its text
- **Find a value** for a wanted current, voltage, power or time constant, including when two values work or none does
- Solutions as PDF or text
- A Windows 95 look shared with [Integral Calculator](https://github.com/lpts1011/Integral-Calculator)
- A ready-made battery loop that becomes a valid circuit as soon as a component replaces part of its wire
- One-click series insertion that finds free wire (and widens the loop when it is full), drop-on-wire insertion, and automatically wired, neatly stacked parallel copies
- Deleting a series component closes the wire behind it; deleting a parallel branch removes its leads
- Explicit terminal wiring with junctions and non-connecting wire crossings
- Clean horizontal, vertical, or 45° wire routing—never arbitrary-angle segments
- Movable components, 90° rotation, route-constrained junctions, and editable wire bends
- Repeated addition of any practical number of parts: resistors, lamps that glow with their power, capacitors, inductors, extra batteries, switches, and ideal ammeters and voltmeters
- Meters that behave like the ideal ones in a textbook, with plain-language messages when one is connected the wrong way (an ammeter across a battery or across a part, a voltmeter in series)
- Extra batteries that add to the main one, or work against it after **Reverse + and −**; every battery reads positive current and power while it gives energy
- **Switches that flip part-way through** (`12 V: switch opens 50ms + 1k + (10uF || 4.7k)`): charge a capacitor, then watch it discharge, with the working for each part
- Switches that open and close with a double-click; an open switch shows zero current and the whole voltage across its gap
- A + and − by every part and an arrow on one lead, so the sign of each reading is never a guess
- Engineering-style value entry (`4.7k`, `10u`, `4k7`, `2.2 MΩ`) and logarithmic sliders
- An automatic time span of about five time constants, so slow and fast circuits both show their charge or decay; a circuit that rings for a long time gets a shorter span that keeps its oscillation visible (or type your own span)
- Live voltage and current labels next to every component
- Animated blue arrows whose direction and speed follow solved wire current
- Complete KCL, independent KVL-loop, and element-law equations
- Ordinary numeric equations or the differential MNA/DAE system at any time sample
- Residual indicators that show whether each displayed Kirchhoff equation balances
- RC, RL, and RLC transient simulation after every edit
- Independent voltage and current axes with a shared time cursor
- Data table for time, voltage, current, power, and stored energy
- Circuit totals for source current, source power, and reactive energy
- Versioned JSON save/load plus CSV and PNG export, with an unsaved-changes prompt, recent files, and an autosave that offers unsaved work back after a crash
- Undo/redo (a whole slider drag or voltage edit is one step) and revision-safe background calculation
- Specific diagnostics for open, floating, singular, and non-finite circuits
- Built-in examples, a quick start guide, a shortcut reference, and tooltips on every control and canvas item
- Analytical tests against closed-form RC and RL solutions

## Build a circuit: the full guide

1. The canvas opens with a battery, a complete construction loop, and a "Start here" card. The wire-only loop is intentionally marked as a short circuit until you insert a component.
2. Click a part (**Resistor**, **Lamp**, **Capacitor**, **Inductor**, **Battery**, **Switch**, **Ammeter** or **Voltmeter**) to insert it **in series** on a clear stretch of wire (the loop widens by itself when there is no room left), or drag it onto the exact wire you want. The palette stays visible while you edit.
3. Double-click a component (or select it) to edit it in the **Details** panel on the right, which also shows its voltage, current, power, and stored energy at the chosen moment. Type values such as `4.7k`, `10u`, `4k7`, or `2.2 MΩ`, or drag the logarithmic slider. Double-click the battery to change its voltage. With nothing selected, the panel shows the whole circuit.
4. Choose **Parallel copy** (or right-click → **Add parallel copy**) to create a fully wired parallel branch beside the selected component, or drop a component on empty canvas and connect it manually.
5. Drag from a terminal dot towards another dot or a wire: the wire follows the pointer with clean right-angle bends and snaps on when it gets close, and the target turns green. Ending on a wire creates a real electrical junction; a visual crossing without a junction dot remains disconnected. Releasing in empty space adds nothing, and Esc cancels.
6. A wire with a loose end shows an orange dot: drag it onto a dot or a wire to finish the wire. Shift-drag a junction dot to start a new wire from it. Every segment snaps to horizontal, vertical, or 45°, while junctions and bend handles remain on their wire paths when dragged.
7. **Rotate** (or `R`) turns the selected component. **Delete**/**Backspace** removes whatever is selected: components, wires, junction dots, or bend handles. Deleting a component in series closes the wire behind it, so the circuit stays complete.
8. Scroll (or two-finger swipe) to pan the canvas. Zoom with ⌘/Ctrl + scroll, a trackpad pinch, ⌘/Ctrl `+`/`−`, or the buttons in the canvas corner; the fit button (⌘/Ctrl `0`) shows the whole circuit again. Right-click anything for a menu of what you can do with it.
9. **Time span** is automatic by default: about five of the circuit's slowest time constants, so an RC with τ = 10 s is simulated for 50 s. Type a value such as `200 ms` to set it yourself.
10. Open **Kirchhoff's laws** and switch between **With numbers** and **Matrix form**. Selecting a law outlines its circuit elements without changing the selection.
11. Press **Play** or drag the time slider at the top (or the dashed line on a graph) to see the circuit at any moment. The graphs show the selected component, or the battery when nothing is selected; **Table** lists every sample. Circuits that do not change with time open on **Steps** instead.
12. Use **File → Export Data (CSV)** or **Export Picture (PNG)** to keep the result. With nothing selected, the CSV holds every component in one table.

Ten ready-to-run circuits ship inside the package in [`src/circuitcanvas/examples/`](src/circuitcanvas/examples), including [`parallel-series-17v.json`](src/circuitcanvas/examples/parallel-series-17v.json), where a 200 Ω resistor is parallel with a 100 Ω + 100 Ω series branch.

## Mathematical model

The solver forms the Modified Nodal Analysis equation

\[
Gx(t)+C\dot{x}(t)=b(t),
\]

where the state contains non-ground node voltages and auxiliary currents for the batteries, inductors, ammeters and closed switches. The battery is a step input at \(t=0\), capacitor voltage begins at zero, and inductor current begins at zero. When a switch flips, both carry on from where they are and the rest of the circuit is solved afresh.

The default integrator is the implicit trapezoidal rule:

\[
\left(G+\frac{2C}{\Delta t}\right)x_{k+1}
=\left(\frac{2C}{\Delta t}-G\right)x_k+b_{k+1}+b_k.
\]

Backward Euler is also supported. Matrix factorizations are reused across fixed steps. See [the mathematical notes](docs/mathematics.md) for component stamps, sign conventions, and verification equations.

## Architecture

```text
PySide6 interaction
       ↓ atomic command
Circuit graph + revision
       ↓ immutable snapshot
Validation → MNA assembly → transient integration
       ↓ revision check
Canvas labels + plots + table + exports
```

The domain and solver packages have no Qt dependencies, which keeps the numerical core easy to test and reusable. The `study` package (worked steps, typed circuits, finding values) builds on them and is Qt-free too. Physical connectivity comes only from terminal-to-terminal wires and explicit junctions—not screen proximity. Background results carry the circuit revision that produced them, so a slow older simulation cannot overwrite a newer edit. See [the architecture notes](docs/architecture.md) for module boundaries and data flow.

## For developers

### Run from source

CircuitCanvas requires Python 3.12 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
circuitcanvas
```

On Windows, activate the environment with `.venv\Scripts\activate` before running the remaining commands. A circuit file can be passed on the command line: `circuitcanvas my-circuit.circuitcanvas`.

### Verify the project

```bash
ruff format --check .
ruff check .
mypy src
QT_QPA_PLATFORM=offscreen python -m pytest -q
python -m build
```

The suite covers free graph edits, schema migration, worked solutions on random circuits, typed circuits, MNA stamps, analytical transients, KCL/KVL residuals, ideal-wire flow reconstruction, GUI interaction, animation, stale background results, exports, and example circuits.

### Build the apps

```bash
pyinstaller --noconfirm circuitcanvas.spec
```

On macOS this creates `dist/CircuitCanvas.app`; on Windows, `dist/CircuitCanvas/CircuitCanvas.exe`. The icon files in [`assets/icon/`](assets/icon) are generated by `scripts/make_icon.py`, the README screenshot by `scripts/capture_screenshot.py`, and the bundled examples by `scripts/make_examples.py`.

### Publish a release

1. Set the new version in [`src/circuitcanvas/__init__.py`](src/circuitcanvas/__init__.py) (the only place it is defined) and describe the changes under a matching heading in [`CHANGELOG.md`](CHANGELOG.md).
2. Push a tag with that version:

   ```bash
   git tag v0.6.0
   git push origin v0.6.0
   ```

3. The [Release workflow](.github/workflows/release.yml) runs the checks, builds the macOS and Windows apps (and checks that each one starts and solves circuits correctly, with and without its Rust library), builds the Python wheel, and, if all of that succeeds, publishes a GitHub Release with notes taken from the changelog. Check the changelog before you push the tag, because nobody reviews the release first.

Running the workflow by hand from the Actions tab builds the apps as downloadable artifacts without creating a release.

## Current scope

CircuitCanvas models ideal DC batteries (switched on together at \(t = 0\)) and arbitrary ideal-wire networks of linear resistors, lamps, capacitors and inductors, with ideal ammeters, voltmeters and switches. Batteries have no internal resistance, a lamp's resistance does not change as it heats, and a switch flips at most once during a run. It intentionally does not claim support for diodes, transistors, dependent sources, wire resistance, or frequency-domain analysis.

Current inside a zero-resistance wire loop is not physically unique. CircuitCanvas therefore displays the deterministic minimum-norm wire-flow solution that satisfies every terminal injection and KCL constraint; component currents and all electrical results still come directly from MNA.

The next mathematically coherent extension is a sinusoidal source with impedance, phasors, resonance sweeps, and Bode plots.

## License

Released under the [MIT License](LICENSE).

### Optional Rust transient solver

From a source checkout with the Python environment activated and Rust installed
(`rustc` on PATH, no Cargo dependencies), run:

```sh
python scripts/build_native.py
python -m pytest tests/solver
python scripts/benchmark_transient.py
```

Restart the app after building. Python assembles the equations and SciPy factors
the matrix once. Rust performs the repeated triangular solves, time integration
and residual checks. Ideal loops requiring a minimum-norm solution retain SciPy.
Set `CIRCUITCANVAS_PYTHON_ONLY=1` before launch to disable Rust. Without the
local library, including in the pure Python wheel, the SciPy path is automatic.
Desktop release builds compile and bundle the library.

### Simulation performance and accuracy

Fixed steps remain the default. A resistive circuit with a constant source needs
one solve after switch-on. For dynamic circuits the Rust kernel compresses the
history, residual and triangular matrices when there are at least 16 unknowns,
64 samples and at most 50% non-zero LU entries. At 256 unknowns the transient solver switches to sparse assembly and SuperLU
unless an ideal loop requires the dense minimum-norm path. Automatic span
estimation still uses a dense eigenvalue calculation for dynamic circuits. An eight-entry cache reuses identical
coefficient matrices of up to 256 unknowns across voltage edits.

Choose **Tools → Adaptive time steps** to compare one step with two half steps
and refine the grid where the response changes rapidly. The setting is saved
in the circuit. This optional mode uses a variable sample count and may
take longer than the fixed-step Rust path. The local error estimate uses a
relative scale of 1e-5 and an absolute floor of 1e-10. It does not bound the
total error. CSV, table, equations and playback use the accepted sample times.
Large uniform plots use peak downsampling for display only.

Adaptive grid selection uses Rust for nonsingular systems with up to 64 unknowns
and SciPy otherwise. The instantaneous solver evaluates the resulting grid. Timed switches and ideal wire loops retain the fixed grid and SciPy solver. New edits cancel superseded simulations at checkpoints.
Dynamic circuits generate worked solutions when opening Steps, copying or
exporting. Use **View → OpenGL waveform rendering** to opt into a hardware
viewport on supported desktops. Software rendering remains the default.
