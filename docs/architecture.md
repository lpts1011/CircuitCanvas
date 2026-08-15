# CircuitCanvas Architecture

## Boundary map

CircuitCanvas separates the electrical model, solver, and user interface so each layer can be understood and tested independently.

| Package | Responsibility | Depends on Qt |
|---|---|---|
| `domain` | Components, terminal/junction wiring, settings, snapshots, JSON persistence | No |
| `commands` | Atomic topology/layout/value edits and complete undo state | No |
| `solver` | Validation, netlist derivation, MNA, equations, wire flow, integration | No |
| `formatting` | Reading and writing values with units (`4.7k`, `37.89 mA`) | No |
| `study` | Worked solutions, circuits as text and their layout, finding a value | No |
| `ui` | Free canvas, equation browser, animation, plots, export, background work | Yes |

The solver accepts `CircuitSnapshot`, an immutable representation of source, nodes, components, settings, and revision. It never reads coordinates from the graphics scene. `domain.phases` splits a run at the moments its switches flip; validation, integration, equations and worked steps all treat each phase as a circuit of its own. The scene refers to components through stable IDs and never treats nearby pixels as electrical connectivity.

`study` turns the same snapshot into what a student needs. `reduction` combines a graph of branches in series and parallel and remembers how; `worked` turns that into explained steps, or uses node voltages where it stops; before anything is shown, its currents must match `solver.steady`, the independent matrix solution of the final state. `notation` reads and writes `12 V: 100 + (200 || 300)` and lays typed circuits out as a tidy loop. `storage` finds capacitors or inductors that act as one. `goal` searches a part's whole range of values for every one that meets a target.

## Edit-to-result sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as PySide6 UI
    participant Graph as Circuit graph
    participant Controller as SimulationController
    participant Solver as MNA solver

    User->>UI: Place, wire, move, rotate, or edit
    UI->>Graph: Execute atomic command
    Graph-->>UI: New revision and snapshot
    UI->>UI: Same electrics (only moved or rotated)? Keep the result
    UI->>Controller: Request(revision, snapshot)
    Controller->>Controller: New generation; debounce for 150 ms
    Controller->>Solver: Simulate immutable snapshot
    Solver-->>Controller: Result tagged with its generation
    Controller->>Controller: Compare with the newest generation
    Controller-->>UI: Apply only the newest request's result
    UI-->>User: Update labels, plots, table, totals
```

## Physical wiring and electrical connectivity

Every component and the battery expose two stable terminal references. A wire joins two terminal or junction references and may carry any number of visual route points. The UI normalizes those routes so each displayed segment is horizontal, vertical, or exactly 45°. A union-find pass collapses each connected ideal-wire set into one solver node when an immutable snapshot is created.

This separation makes the rules unambiguous:

- moving a component or a bend changes only layout;
- crossing wire paths do not connect;
- dropping on a wire splits it with an explicit junction;
- dropping a component on a wire atomically replaces that span with a series element;
- parallel duplication atomically adds the component and both branch wires;
- dragged junctions and route handles are projected onto their existing wire path;
- multiple branches may share either terminal, so arbitrary series/parallel combinations are natural; and
- solver connectivity never depends on pixel distance.

All topology, layout, battery-voltage, and simulation-setting edits are stored by `CircuitCommandStack`, so undo/redo restores components, rotations, junctions, routes, the source, settings, and counters together. Consecutive edits that share a merge key, such as every tick of one slider drag, collapse into a single history entry.

## Kirchhoff presentation layer

After MNA solves the immutable graph, the equation builder enumerates every non-ground KCL equation, a multigraph fundamental-cycle basis for independent KVL equations, and each part's own law (Ohm's law for resistors and lamps, the capacitor and inductor laws, \(V = E\) for batteries, \(V = 0\) for ammeters and closed switches, \(I = 0\) for voltmeters and open switches). Each row carries symbolic text, substituted values, a residual, and the involved IDs so the equation panel can highlight the canvas.

The differential view exposes the same circuit as `C x_dot(t) + G x(t) = b(t)` together with the exact unknown vector and matrices used by the numerical solver.

The wire-flow layer solves the ideal-conductor incidence system `Bf = -q` with a deterministic minimum-norm solution. This supplies KCL-consistent animation arrows without pretending that current distribution around a zero-resistance wire-only loop is uniquely measurable.

## Background simulation

`SimulationController` owns a single-shot debounce timer and a `QThreadPool`. Every request replaces the pending snapshot and gets a new, ever-increasing generation number. A worker emits either a `SimulationResult` or a diagnostic, tagged with its generation. The controller forwards a result only if it belongs to the newest generation; generations, unlike revisions, never repeat when another document is opened.

Moving, rotating or rerouting changes only the layout. The window compares the edited snapshot's electrical content (battery, parts, nodes, settings) with the solved one, and when they match it keeps the result instead of requesting a solve. Any other edit retires the old readings, equations and time slider at once ("Recalculating…") until the new result arrives.

This prevents two common GUI errors:

1. slider movement starting hundreds of overlapping solves; and
2. a slower old solve overwriting values from a newer topology.

## Result model

`SimulationResult` owns aligned NumPy arrays for time, state, node voltage, source current/power, residual, and per-component branch data. `BranchResult` contains voltage, current, instantaneous power, and stored energy.

Arrays become read-only when the result is created. Presentation widgets therefore cannot accidentally mutate the numerical output shared by the canvas, plot, table, and exporter.

## Persistence

Schema version 2 stores source, components, positions, rotations, terminal/junction endpoints, wire routes, and simulation settings, including `auto_duration`; files written before that field existed load with it off, so their saved span is kept. Schema-1 series/parallel files are migrated by synthesizing explicit junction wiring. Computed arrays are not saved because they can be reproduced from the authoritative circuit.

Unsupported schema versions and malformed files raise `CircuitFileError` with an actionable message. Stable component IDs and layout coordinates survive a round trip.
