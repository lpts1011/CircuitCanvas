# Timed switches, combined capacitors, and more ways to type a circuit

**Why.** A student can watch a capacitor charge but never discharge, because switches are set before the run. Discharge is a standard experiment and exam question. Two smaller gaps: no steps for capacitors in series, and common ways of writing a circuit are refused.

## Goals

- A switch may flip once, at a chosen time: `switch opens 50ms`, `switch closes 2 s`, or a field in the Details panel. Switches without a time behave as before.
- Capacitor voltages and inductor currents carry on across the flip. Graphs, readings, Kirchhoff's laws and wire arrows are right on both sides; the graphs mark the flip, and the switch on the canvas is drawn as it is at the moment shown.
- **Steps** solves each part of the run separately, with its own time constant and formula, for circuits with at most one capacitor or inductor.
- **Steps** combines capacitors (and inductors) in series and in parallel into one, then shares the answer out again.
- Accept `4R7`, `100R`, `1,000`, `12 volts: 100` and `12V 100 + 200`.

## Non-goals

Repeated switching, changeover switches, AC sources, diodes, and internal resistance of batteries (a series resistor does that).

## Approaches

1. **Solve each phase as its own fixed circuit and hand over the stored charge and flux (chosen).** The equations stay linear, every existing check applies to each phase, and isolated parts of the circuit get a reference point of their own.
2. Model a switch as a resistor that jumps from tiny to huge. One matrix size throughout, but it is ill-conditioned and an open switch would leak.
3. Animate "flip now" during playback. More fun, but not repeatable, cannot be typed, saved or solved by hand.

## Rules

- A sample exactly at the flip shows the circuit just before it, as t = 0 shows the moment before the battery is connected.
- Each phase must be a valid circuit. If one is not, the message says which flip causes it.
- The automatic span runs to the last flip plus the time the circuit then needs to settle.
- **Find a Value** works on the circuit as it starts, and says so.
- Files holding a timed switch are written as schema 4, so older versions ask for an update instead of ignoring the time. Other files do not change.
