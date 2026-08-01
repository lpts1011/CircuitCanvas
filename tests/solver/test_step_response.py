"""The simulated curves against exact answers, at the samples a reader can look up."""

import numpy as np
import pytest

from circuitcanvas.domain.circuit import CircuitSnapshot, SimulationSettings
from circuitcanvas.solver.equations import build_equation_report
from circuitcanvas.solver.mna import assemble
from circuitcanvas.solver.steady import steady_state
from circuitcanvas.solver.transient import simulate
from circuitcanvas.solver.wire_flow import reconstruct_wire_flows
from circuitcanvas.study.notation import build_circuit, parse_circuit


def _snapshot(text: str, *, method: str = "trapezoidal") -> CircuitSnapshot:
    settings = SimulationSettings(auto_duration=True, method=method)
    return build_circuit(parse_circuit(text), 12.0, settings).snapshot()


@pytest.mark.parametrize(
    ("text", "amps"),
    [
        ("12 V: 100 || 10uF", 0.12),
        ("12 V: 10uF", 0.0),
        ("12 V: 100 || (10uF + ammeter)", 0.12),
        ("12 V: 100 || (10uF + 22uF)", 0.12),
    ],
)
def test_a_capacitor_across_the_battery_leaves_a_steady_current(text: str, amps: float) -> None:
    result = simulate(_snapshot(text))

    # It charges at once; the battery's current must not swing to and fro afterwards.
    np.testing.assert_allclose(-result.source_current[1:], amps, atol=1e-6)
    assert result.metrics["peak_current_a"] == pytest.approx(amps, abs=1e-6)


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_parts_in_series_show_the_same_current_at_every_moment(method: str) -> None:
    result = simulate(_snapshot("12 V: 100 + 47uF + 22mH + ammeter", method=method))

    expected = result.branches["A1"].current
    for name in ("R1", "C1", "L1"):
        np.testing.assert_allclose(result.branches[name].current, expected, atol=1e-9)


def test_rc_readings_match_the_formula_to_the_digits_shown() -> None:
    result = simulate(_snapshot("12 V: 100 + 47uF"))
    decay = np.exp(-result.time[1:] / 4.7e-3)

    np.testing.assert_allclose(result.branches["C1"].voltage[1:], 12 * (1 - decay), atol=1e-4)
    np.testing.assert_allclose(result.branches["C1"].current[1:], 0.12 * decay, atol=1e-6)


def test_a_mode_much_faster_than_the_samples_does_not_ring() -> None:
    # 100 pF settles in a nanosecond, 1000 μF in ten seconds.
    result = simulate(_snapshot("12 V: 10 + (100pF || (10k + 1000uF))"))

    current = -result.source_current[1:]
    assert np.all(np.diff(current) < 0.0)
    assert current[0] == pytest.approx(12 / 10_010, rel=1e-2)


def test_side_by_side_ammeters_keep_small_currents_balanced() -> None:
    # A stiff circuit whose equations leave the ammeters' shares open.
    snapshot = _snapshot(
        "1 V: 43.1k + 12.5k + 0.556H + ((1.71nF + 6.76) || 5.16k || ammeter || ammeter)"
    )
    result = simulate(snapshot)

    for index in (1, 2, 500, 999):
        report = build_equation_report(snapshot, result, index)
        assert max(abs(line.residual) for line in (*report.kcl, *report.kvl)) < 1e-12
        assert max(reconstruct_wire_flows(snapshot, result, index).net_residuals.values()) < 1e-12
    np.testing.assert_allclose(result.branches["A1"].current, result.branches["A2"].current)


def test_a_lossless_loop_keeps_its_swing() -> None:
    result = simulate(_snapshot("10 V: 10mH + 100uF"))

    voltage = result.branches["C1"].voltage
    assert np.max(voltage[-300:]) == pytest.approx(20.0, rel=1e-3)
    assert np.min(voltage[-300:]) == pytest.approx(0.0, abs=2e-2)


def test_final_values_exist_beside_a_much_faster_mode() -> None:
    final = steady_state(_snapshot("12 V: 10 + (100pF || (10k + 1000uF))"))

    assert final is not None
    assert final.parts["C2"].voltage == pytest.approx(12.0)


def test_an_open_circuit_with_a_series_rlc_stays_dead() -> None:
    # Rounding once made these values look like a mode of 10¹¹ rad/s. The span shrank to
    # 2 ns and the solution grew without limit.
    snapshot = _snapshot("12 V: (771nF || 238k) + 0.433H + 1.24uF + 4.8k + voltmeter")
    assert assemble(snapshot).modes == 2

    result = simulate(snapshot)

    assert result.time[-1] > 0.1
    assert result.branches["VM1"].voltage[-1] == pytest.approx(12.0)
    for name in ("R1", "R2", "C1", "C2", "L1"):
        np.testing.assert_allclose(result.branches[name].voltage, 0.0, atol=1e-9)
        np.testing.assert_allclose(result.branches[name].current, 0.0, atol=1e-12)


@pytest.mark.parametrize(
    ("text", "modes"),
    [
        ("12 V: 100 + ammeter", 0),
        ("12 V: 100 + 10uF", 1),
        ("12 V: 100 || 10uF", 0),  # The battery fixes its voltage.
        ("12 V: 100 + 10mH + 22mH", 1),  # One current through both.
        ("12 V: 100 + (10uF || 22uF)", 1),  # One voltage across both.
        ("12 V: 100 + 10uF + 22uF", 2),
        ("12 V: 100 + 10mH + 10uF", 2),
        ("12 V: 100 + 10mH + voltmeter", 0),
    ],
)
def test_counts_the_modes_a_circuit_can_have(text: str, modes: int) -> None:
    assert assemble(_snapshot(text)).modes == modes
