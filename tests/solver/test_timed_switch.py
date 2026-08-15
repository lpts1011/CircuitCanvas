"""A switch that flips part-way through: what is stored carries on, everything is exact."""

from dataclasses import replace

import numpy as np
import pytest

from circuitcanvas.domain.circuit import Circuit, CircuitSnapshot, SimulationSettings
from circuitcanvas.domain.components import (
    Battery,
    Capacitor,
    Inductor,
    Resistor,
    Switch,
    Voltmeter,
)
from circuitcanvas.solver.equations import build_equation_report
from circuitcanvas.solver.steady import steady_state
from circuitcanvas.solver.transient import simulate
from circuitcanvas.solver.validation import validate
from circuitcanvas.solver.wire_flow import reconstruct_wire_flows


def _circuit(*parts, volts: float = 12.0, **settings) -> CircuitSnapshot:
    circuit = Circuit.new(volts)
    for part in parts:
        circuit.add_component(part)
    circuit.open_edge = None
    circuit.settings = SimulationSettings(**(settings or {"auto_duration": True}))
    return circuit.snapshot()


def _discharge(**settings) -> CircuitSnapshot:
    """Charges through 1 kΩ until S1 opens at 50 ms, then discharges through 4.7 kΩ."""
    return _circuit(
        Switch("S1", "n_pos", "x", True, flips_at=0.05),
        Resistor("R1", "x", "y", 1000.0),
        Capacitor("C1", "y", "n_neg", 1e-5),
        Resistor("R2", "y", "n_neg", 4700.0),
        **settings,
    )


@pytest.mark.parametrize("method", ["trapezoidal", "backward-euler"])
def test_a_capacitor_charges_then_discharges(method: str) -> None:
    result = simulate(_discharge(duration=0.3, samples=1000, method=method))
    time, voltage = result.time, result.branches["C1"].voltage
    before = time <= 0.05
    goal, charging = 12.0 * 4.7 / 5.7, 1e-5 * 4.7e6 / 5.7e3
    at_flip = goal * (1.0 - np.exp(-0.05 / charging))
    expected = np.where(
        before,
        goal * (1.0 - np.exp(-time / charging)),
        at_flip * np.exp(-(time - 0.05) / 0.047),
    )

    tolerance = 1e-4 if method == "trapezoidal" else 7e-2
    np.testing.assert_allclose(voltage, expected, atol=tolerance)
    # Discharging, the capacitor drives R2 by itself and the battery gives nothing.
    np.testing.assert_allclose(
        result.branches["C1"].current[~before], -result.branches["R2"].current[~before], atol=1e-12
    )
    np.testing.assert_allclose(result.source_current[~before], 0.0, atol=1e-15)
    assert result.flips == (0.05,)
    assert result.metrics["max_residual"] < 1e-9


def test_the_automatic_span_shows_both_halves() -> None:
    result = simulate(_discharge(auto_duration=True))

    assert result.time[-1] >= 0.05 + 5 * 0.047


def test_a_flip_on_a_sample_shows_the_moment_before_it() -> None:
    result = simulate(_discharge(duration=0.1, samples=101))

    assert result.time[50] == pytest.approx(0.05)
    assert result.branches["S1"].current[50] > 0.0
    assert result.branches["S1"].current[51] == 0.0


@pytest.mark.parametrize("flip", [0.0500001, 0.05 - 1e-12, 0.0509999, 1e-6])
def test_the_flip_may_fall_anywhere_between_samples(flip: float) -> None:
    snapshot = _discharge(duration=0.1, samples=101)
    parts = tuple(
        replace(part, flips_at=flip) if isinstance(part, Switch) else part
        for part in snapshot.components
    )
    result = simulate(replace(snapshot, components=parts))

    after = result.time > flip * 1.001 + 1e-9
    discharge = result.branches["C1"].voltage[after]
    ratio = discharge[1:] / discharge[:-1]
    np.testing.assert_allclose(ratio, np.exp(-0.001 / 0.047), rtol=1e-5)


def test_a_capacitor_cut_off_on_both_sides_still_discharges() -> None:
    # Two switches leave C1 and R2 joined to nothing: a circuit of their own.
    snapshot = _circuit(
        Switch("S1", "n_pos", "x", True, flips_at=0.05),
        Resistor("R1", "x", "y", 100.0),
        Capacitor("C1", "y", "z", 1e-5),
        Resistor("R2", "y", "z", 4700.0),
        Switch("S2", "z", "n_neg", True, flips_at=0.05),
        duration=0.3,
        samples=1000,
    )
    result = simulate(snapshot)

    after = result.time > 0.05
    start = 12.0 * 4700.0 / 4800.0
    np.testing.assert_allclose(
        result.branches["C1"].voltage[after],
        start * np.exp(-(result.time[after] - 0.05) / 0.047),
        atol=2e-4,
    )
    assert steady_state(
        replace(
            snapshot,
            components=tuple(
                replace(p, closed=False, flips_at=None) if isinstance(p, Switch) else p
                for p in snapshot.components
            ),
        ),
        stored={"C1": start},
    ).parts["C1"].voltage == pytest.approx(0.0, abs=1e-9)


def test_an_isolated_capacitor_keeps_its_charge_and_a_voltmeter_reads_it() -> None:
    snapshot = _circuit(
        Switch("S1", "n_pos", "x", True, flips_at=0.2),
        Resistor("R1", "x", "y", 1000.0),
        Capacitor("C1", "y", "z", 1e-5),
        Switch("S2", "z", "n_neg", True, flips_at=0.2),
        Voltmeter("VM1", "y", "z"),
        duration=1.0,
        samples=1000,
    )
    result = simulate(snapshot)

    after = result.time > 0.2
    np.testing.assert_allclose(result.branches["C1"].voltage[after], 12.0, atol=1e-6)
    np.testing.assert_allclose(result.branches["VM1"].voltage[after], 12.0, atol=1e-6)
    np.testing.assert_allclose(result.branches["C1"].current[after], 0.0, atol=1e-12)


def test_an_inductor_current_carries_on_through_its_resistor() -> None:
    snapshot = _circuit(
        Switch("S1", "n_pos", "x", True, flips_at=0.1),
        Inductor("L1", "x", "y", 0.1),
        Resistor("R1", "y", "n_neg", 10.0),
        Resistor("R2", "x", "n_neg", 30.0),
        duration=0.12,
        samples=1000,
    )
    result = simulate(snapshot)

    after = result.time > 0.1
    before_flip = 1.2 * (1.0 - np.exp(-10.0))
    np.testing.assert_allclose(
        result.branches["L1"].current[after],
        before_flip * np.exp(-(result.time[after] - 0.1) * 40.0 / 0.1),
        atol=1e-4,
    )
    # It pushes its current backwards through R2, raising a voltage above the battery's.
    assert result.branches["R2"].voltage[after][0] < -30.0


def test_switches_at_different_times_and_a_switch_that_closes() -> None:
    snapshot = _circuit(
        Switch("S1", "n_pos", "x", False, flips_at=0.01),
        Resistor("R1", "x", "y", 1000.0),
        Capacitor("C1", "y", "n_neg", 1e-5),
        Switch("S2", "y", "w", False, flips_at=0.09),
        Resistor("R2", "w", "n_neg", 1000.0),
    )
    result = simulate(snapshot)
    time, voltage = result.time, result.branches["C1"].voltage

    assert result.flips == (0.01, 0.09)
    np.testing.assert_allclose(voltage[time <= 0.01], 0.0, atol=1e-12)
    top = 12.0 * (1.0 - np.exp(-(0.09 - 0.01) / 0.01))
    late = time > 0.09
    expected = 6.0 + (top - 6.0) * np.exp(-(time[late] - 0.09) / 0.005)
    np.testing.assert_allclose(voltage[late], expected, atol=2e-3)
    assert voltage[-1] == pytest.approx(6.0, abs=0.06)


def test_a_resistive_circuit_steps_from_one_state_to_the_other() -> None:
    result = simulate(
        _circuit(
            Resistor("R1", "n_pos", "x", 100.0),
            Resistor("R2", "x", "n_neg", 100.0),
            Switch("S1", "x", "n_neg", False, flips_at=2.0),
        )
    )

    current = -result.source_current
    assert result.time[-1] >= 3.0
    np.testing.assert_allclose(current[(result.time > 0) & (result.time <= 2.0)], 0.06)
    np.testing.assert_allclose(current[result.time > 2.0], 0.12)


def test_kirchhoffs_laws_follow_the_switch() -> None:
    snapshot = _discharge(duration=0.3, samples=1000)
    result = simulate(snapshot)

    for index in (100, 166, 167, 168, 500, 999):
        report = build_equation_report(snapshot, result, index)
        worst = max(abs(line.residual) for line in (*report.kcl, *report.kvl, *report.laws))
        assert worst < 1e-9
        law = next(line for line in report.laws if line.id == "LAW-S1")
        assert law.symbolic == ("V_S1 = 0" if result.time[index] <= 0.05 else "I_S1 = 0")
        assert (
            max(reconstruct_wire_flows(snapshot, result, index).net_residuals.values(), default=0)
            < 1e-9
        )


def test_a_flip_that_makes_a_short_circuit_is_named() -> None:
    snapshot = _circuit(
        Resistor("R1", "n_pos", "n_neg", 100.0),
        Switch("S1", "n_pos", "n_neg", False, flips_at=0.05),
    )

    (problem,) = validate(snapshot)

    assert problem.code == "source-loop"
    assert problem.after == "S1 closes at 50 ms"


def test_a_battery_cut_off_by_a_flip_is_reported() -> None:
    snapshot = _circuit(
        Switch("S1", "n_pos", "x", True, flips_at=0.05),
        Battery("B1", "x", "y", 5.0),
        Resistor("R1", "y", "z", 100.0),
        Switch("S2", "z", "n_neg", True, flips_at=0.05),
    )

    assert validate(snapshot)[0].after == "S1 opens and S2 opens at 50 ms"


def test_capacitors_in_series_have_a_final_state() -> None:
    final = steady_state(
        _circuit(
            Resistor("R1", "n_pos", "x", 1000.0),
            Capacitor("C1", "x", "y", 1e-5),
            Capacitor("C2", "y", "n_neg", 2e-5),
        )
    )

    assert final.parts["C1"].voltage == pytest.approx(8.0)
    assert final.parts["C2"].voltage == pytest.approx(4.0)


def test_a_battery_across_an_inductor_has_no_final_state() -> None:
    assert steady_state(_circuit(Inductor("L1", "n_pos", "n_neg", 0.1))) is None
