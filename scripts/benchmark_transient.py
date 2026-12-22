"""Compare end-to-end RC simulation timings in an editable installation."""

from statistics import median
from timeit import repeat

from circuitcanvas.commands.circuit_commands import insert_series
from circuitcanvas.domain.circuit import Circuit, SimulationSettings
from circuitcanvas.domain.components import ComponentKind
from circuitcanvas.solver import native
from circuitcanvas.solver.transient import simulate

circuit = Circuit.new(5.0)
edge = insert_series(circuit, circuit.open_edge, ComponentKind.RESISTOR, 100.0)
insert_series(circuit, edge, ComponentKind.CAPACITOR, 1e-5)
circuit.settings = SimulationSettings(duration=0.05, samples=2001)
snapshot = circuit.snapshot()
kernel = native._kernel
for name, backend in [("SciPy", None), ("Rust", kernel)]:
    if name == "Rust" and backend is None:
        print("Rust unavailable")
        break
    native._kernel = backend
    simulate(snapshot)
    elapsed = median(repeat(lambda: simulate(snapshot), number=1, repeat=9))
    print(f"{name}: {elapsed * 1000:.3f} ms")

if kernel is not None:
    for count in (10, 30, 60, 120):
        circuit = Circuit.new(5.0)
        edge = circuit.open_edge
        for _ in range(count):
            edge = insert_series(circuit, edge, ComponentKind.RESISTOR, 100.0)
        insert_series(circuit, edge, ComponentKind.CAPACITOR, 1e-5)
        circuit.settings = SimulationSettings(duration=0.05, samples=2001)
        snapshot = circuit.snapshot()
        simulate(snapshot)
        elapsed = median(repeat(lambda s=snapshot: simulate(s), number=1, repeat=9))
        print(f"Rust: {count} series resistors and one capacitor: {elapsed * 1000:.3f} ms")
