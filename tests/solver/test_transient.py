from dataclasses import replace

import numpy as np
import pytest

from circuitcanvas.commands.circuit_commands import insert_series
from circuitcanvas.domain.circuit import Circuit, SimulationSettings
from circuitcanvas.domain.components import ComponentKind
from circuitcanvas.solver.transient import simulate


def _series_circuit(
    parts: list[tuple[ComponentKind, float]],
    *,
    voltage: float = 5.0,
    duration: float = 0.05,
    samples: int = 2001,
) -> Circuit:
    circuit = Circuit.new(voltage)
    target = circuit.open_edge
    for kind, value in parts:
        target = insert_series(circuit, target, kind, value)
    circuit.settings = SimulationSettings(duration=duration, samples=samples)
    return circuit


def test_resistor_result_obeys_ohms_law_after_step() -> None:
    circuit = _series_circuit([(ComponentKind.RESISTOR, 100.0)], voltage=12.0)

    result = simulate(circuit.snapshot())

    assert result.branches["R1"].current[-1] == pytest.approx(0.12)
    assert result.branches["R1"].voltage[-1] == pytest.approx(12.0)
    assert result.source_power[-1] == pytest.approx(-1.44)


def test_rc_step_matches_analytic_curve() -> None:
    circuit = _series_circuit([(ComponentKind.RESISTOR, 1_000.0), (ComponentKind.CAPACITOR, 10e-6)])

    result = simulate(circuit.snapshot())
    expected = 5.0 * (1.0 - np.exp(-result.time / 0.01))

    np.testing.assert_allclose(result.branches["C1"].voltage[1:], expected[1:], atol=8e-3)
    assert result.branches["C1"].energy[-1] == pytest.approx(
        0.5 * 10e-6 * result.branches["C1"].voltage[-1] ** 2
    )


def test_rl_step_matches_analytic_curve() -> None:
    circuit = _series_circuit(
        [(ComponentKind.RESISTOR, 10.0), (ComponentKind.INDUCTOR, 0.1)],
        duration=0.05,
    )

    result = simulate(circuit.snapshot())
    expected = 0.5 * (1.0 - np.exp(-result.time / 0.01))

    np.testing.assert_allclose(result.branches["L1"].current[1:], expected[1:], atol=8e-4)


def test_backward_euler_is_available_and_finite() -> None:
    circuit = _series_circuit(
        [
            (ComponentKind.RESISTOR, 20.0),
            (ComponentKind.INDUCTOR, 0.02),
            (ComponentKind.CAPACITOR, 10e-6),
        ],
        duration=0.01,
    )
    circuit.settings = replace(circuit.settings, method="backward-euler")

    result = simulate(circuit.snapshot())

    assert np.isfinite(result.source_current).all()
    assert result.metrics["peak_current_a"] > 0


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_native_matches_scipy(method: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from circuitcanvas.solver import native

    if native._kernel is None:
        pytest.skip("Rust solver not built or disabled")
    circuit = _series_circuit(
        [
            (ComponentKind.RESISTOR, 20),
            (ComponentKind.INDUCTOR, 0.01),
            (ComponentKind.CAPACITOR, 1e-5),
        ]
    )
    circuit.settings = replace(circuit.settings, method=method)
    snapshot = circuit.snapshot()
    actual = simulate(snapshot)
    monkeypatch.setattr(native, "_kernel", None)
    reference = simulate(snapshot)
    np.testing.assert_allclose(actual.source_current, reference.source_current, atol=1e-10)
    np.testing.assert_allclose(actual.kcl_residual, reference.kcl_residual, atol=1e-10)
    for key, branch in reference.branches.items():
        np.testing.assert_allclose(actual.branches[key].voltage, branch.voltage, atol=1e-10)
        np.testing.assert_allclose(actual.branches[key].current, branch.current, atol=1e-10)


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_sparse_ladder_matches_scipy(method, monkeypatch):
    from circuitcanvas.solver import native

    if native._kernel is None:
        pytest.skip("Rust disabled")
    parts = [(ComponentKind.RESISTOR, 10 + i) for i in range(30)]
    circuit = _series_circuit([*parts, (ComponentKind.CAPACITOR, 1e-5)], samples=513)
    circuit.settings = replace(circuit.settings, method=method)
    snapshot = circuit.snapshot()
    actual = simulate(snapshot)
    monkeypatch.setattr(native, "_kernel", None)
    reference = simulate(snapshot)
    np.testing.assert_allclose(actual.source_current, reference.source_current, atol=1e-10)
    assert actual.metrics["max_residual"] < 1e-10


def test_cached_factor_changes_with_matrix_but_not_drive():
    from circuitcanvas.solver import native

    native._cached_lu.cache_clear()
    circuit = _series_circuit([(ComponentKind.RESISTOR, 100)])
    a = simulate(circuit.snapshot())
    circuit.source = replace(circuit.source, voltage=10.0)
    b = simulate(circuit.snapshot())
    assert native._cached_lu.cache_info().hits == 1
    np.testing.assert_allclose(b.source_current, 2 * a.source_current)
    assert np.all(b.source_current[0] == 0)
    assert np.all(b.source_current[1:] == b.source_current[1])
    simulate(_series_circuit([(ComponentKind.RESISTOR, 200)]).snapshot())
    assert native._cached_lu.cache_info().misses == 2


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
@pytest.mark.parametrize("kind", [ComponentKind.CAPACITOR, ComponentKind.INDUCTOR])
def test_adaptive_grid_matches_analytic_step(method, kind):
    from circuitcanvas.domain.serialization import circuit_from_dict, circuit_to_dict

    rc = kind == ComponentKind.CAPACITOR
    circuit = _series_circuit([(ComponentKind.RESISTOR, 100), (kind, 1e-5 if rc else 0.1)])
    circuit.settings = replace(circuit.settings, method=method, adaptive=True)
    restored = circuit_from_dict(circuit_to_dict(circuit))
    assert restored.settings.adaptive
    a = simulate(restored.snapshot())
    assert a.time[0] == 0 and a.time[-1] == circuit.settings.duration
    steps = np.diff(a.time)
    assert 0 < min(steps) < max(steps) / 2
    observed = a.branches["C1"].voltage / 5 if rc else a.branches["L1"].current / 0.05
    np.testing.assert_allclose(observed, 1 - np.exp(-a.time / 0.001), atol=5e-4)
    assert a.metrics["max_residual"] < 1e-8
    if rc:
        np.testing.assert_allclose(
            a.branches["C1"].current[1:], 1e-5 * a.branches["C1"].rate[1:], atol=1e-10
        )


@pytest.mark.parametrize("adaptive", [False, True])
@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_sparse_assembly_and_permutations(method, adaptive, monkeypatch):
    from scipy.sparse import issparse

    from circuitcanvas.solver import mna

    parts = [(ComponentKind.RESISTOR, 5 + i) for i in range(12)]
    parts.extend([(ComponentKind.INDUCTOR, 0.01), (ComponentKind.CAPACITOR, 1e-5)])
    circuit = _series_circuit(parts, samples=500, duration=0.002)
    circuit.settings = replace(
        circuit.settings, method=method, adaptive=adaptive, auto_duration=True
    )
    snap = circuit.snapshot()
    reference = simulate(snap)
    monkeypatch.setattr(mna, "SPARSE_THRESHOLD", 1)
    assert issparse(mna.assemble(snap, allow_sparse=True).g)
    actual = simulate(snap)
    np.testing.assert_allclose(actual.time, reference.time, atol=1e-12)
    np.testing.assert_allclose(actual.source_current, reference.source_current, atol=1e-9)
    assert actual.metrics["max_residual"] < 1e-8


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_native_adaptive_matches_reference(method, monkeypatch):
    from circuitcanvas.solver import native

    if native._kernel is None:
        pytest.skip("Rust disabled")
    circuit = _series_circuit(
        [
            (ComponentKind.RESISTOR, 20),
            (ComponentKind.INDUCTOR, 0.01),
            (ComponentKind.CAPACITOR, 1e-5),
        ]
    )
    circuit.settings = replace(circuit.settings, method=method, adaptive=True)
    snap = circuit.snapshot()
    actual = simulate(snap)
    monkeypatch.setattr(native, "_kernel", None)
    ref = simulate(snap)
    np.testing.assert_allclose(actual.time, ref.time)
    np.testing.assert_allclose(actual.source_current, ref.source_current, atol=1e-9)


def test_zero_energy_and_topology_reused_across_value_edits():
    from circuitcanvas.solver import validation

    validation._forest.cache_clear()
    a = simulate(_series_circuit([(ComponentKind.RESISTOR, 100)] * 2).snapshot())
    b = simulate(_series_circuit([(ComponentKind.RESISTOR, 200)] * 2).snapshot())
    assert validation._forest.cache_info().hits >= 1
    assert a.branches["R1"].energy is a.branches["R2"].energy
    assert not a.branches["R1"].energy.flags.writeable
    np.testing.assert_allclose(a.source_current, b.source_current * 2)


def test_cancel_during_native_run():
    from threading import Event

    from circuitcanvas.solver import cancellation, native

    if native._kernel is None:
        pytest.skip("Rust disabled")

    class StopAfterLaunch(Event):
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 3

    event = StopAfterLaunch()
    token = cancellation.current.set(event)
    try:
        with pytest.raises(cancellation.Cancelled):
            simulate(
                _series_circuit(
                    [(ComponentKind.RESISTOR, 20), (ComponentKind.CAPACITOR, 1e-5)]
                ).snapshot()
            )
        assert event.calls >= 4
    finally:
        cancellation.current.reset(token)
