"""Lamps, extra batteries, meters and switches in the solver."""

import pytest

from circuitcanvas.domain.circuit import Circuit
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Lamp,
    Resistor,
    Switch,
    Voltmeter,
)
from circuitcanvas.solver.equations import build_equation_report
from circuitcanvas.solver.transient import simulate
from circuitcanvas.solver.validation import blocking_parts, bypassing_ammeters, validate
from circuitcanvas.solver.wire_flow import reconstruct_wire_flows


def _circuit(*components) -> Circuit:
    circuit = Circuit.new(12.0)
    for component in components:
        circuit.add_component(component)
    return circuit


def _final(result, component_id: str) -> tuple[float, ...]:
    branch = result.branches[component_id]
    return float(branch.voltage[-1]), float(branch.current[-1])


def _final_power(result, component_id: str) -> tuple[float, float, float]:
    branch = result.branches[component_id]
    return float(branch.voltage[-1]), float(branch.current[-1]), float(branch.power[-1])


def test_a_lamp_behaves_as_its_resistance() -> None:
    result = simulate(_circuit(Lamp("LP1", "n_pos", "n_neg", 12.0)).snapshot())

    assert _final(result, "LP1") == pytest.approx((12.0, 1.0))


def test_an_ammeter_in_series_reads_the_loop_current_and_drops_no_voltage() -> None:
    circuit = _circuit(
        Ammeter("A1", "n_pos", "n1"),
        Resistor("R1", "n1", "n_neg", 100.0),
    )

    voltage, current = _final(simulate(circuit.snapshot()), "A1")

    assert voltage == pytest.approx(0.0, abs=1e-12)
    assert current == pytest.approx(0.12)


def test_a_voltmeter_across_a_resistor_reads_its_voltage_and_takes_no_current() -> None:
    circuit = _circuit(
        Resistor("R1", "n_pos", "n1", 100.0),
        Resistor("R2", "n1", "n_neg", 300.0),
        Voltmeter("VM1", "n1", "n_neg"),
    )

    result = simulate(circuit.snapshot())

    assert _final(result, "VM1") == pytest.approx((9.0, 0.0))
    assert _final(result, "R1")[1] == pytest.approx(0.03)


def test_two_batteries_in_series_add_up() -> None:
    circuit = _circuit(
        Battery("B1", "n1", "n_pos", 6.0),  # + end towards the resistor.
        Resistor("R1", "n1", "n_neg", 18.0),
    )

    result = simulate(circuit.snapshot())

    assert _final(result, "R1") == pytest.approx((18.0, 1.0))
    assert _final(result, "B1")[0] == pytest.approx(6.0)


def test_an_open_switch_stops_the_current_but_still_solves() -> None:
    circuit = _circuit(
        Switch("S1", "n_pos", "n1", closed=False),
        Lamp("LP1", "n1", "n_neg", 12.0),
        Voltmeter("VM1", "n_pos", "n1"),
    )
    snapshot = circuit.snapshot()

    assert validate(snapshot) == ()
    assert blocking_parts(snapshot) == ("S1", "VM1")
    result = simulate(snapshot)

    assert _final(result, "LP1") == pytest.approx((0.0, 0.0), abs=1e-12)
    # The whole battery voltage appears across the gap.
    assert _final(result, "VM1")[0] == pytest.approx(12.0)


def test_a_closed_switch_is_a_wire() -> None:
    circuit = _circuit(
        Switch("S1", "n_pos", "n1", closed=True),
        Lamp("LP1", "n1", "n_neg", 12.0),
    )

    result = simulate(circuit.snapshot())

    assert _final(result, "LP1") == pytest.approx((12.0, 1.0))
    assert _final(result, "S1") == pytest.approx((0.0, 1.0), abs=1e-12)


def test_a_voltmeter_in_series_lets_no_current_through() -> None:
    circuit = _circuit(
        Voltmeter("VM1", "n_pos", "n1"),
        Resistor("R1", "n1", "n_neg", 100.0),
    )
    snapshot = circuit.snapshot()

    assert blocking_parts(snapshot) == ("VM1",)
    result = simulate(snapshot)
    assert _final(result, "VM1")[0] == pytest.approx(12.0)
    assert _final(result, "R1")[1] == pytest.approx(0.0, abs=1e-12)


def test_an_ammeter_straight_across_the_battery_is_a_short_circuit() -> None:
    circuit = _circuit(
        Ammeter("A1", "n_pos", "n_neg"),
        Resistor("R1", "n_pos", "n_neg", 100.0),
    )

    diagnostics = validate(circuit.snapshot())

    assert diagnostics[0].code == "source-loop"
    assert set(diagnostics[0].component_ids) == {"V1", "A1"}


def test_two_batteries_side_by_side_are_reported_not_solved() -> None:
    circuit = _circuit(
        Battery("B1", "n_pos", "n_neg", 9.0),
        Resistor("R1", "n_pos", "n_neg", 100.0),
    )

    assert validate(circuit.snapshot())[0].code == "source-loop"


def test_kirchhoff_laws_cover_every_new_part() -> None:
    circuit = _circuit(
        Battery("B1", "n1", "n_pos", 6.0),
        Ammeter("A1", "n1", "n2"),
        Lamp("LP1", "n2", "n_neg", 18.0),
        Voltmeter("VM1", "n2", "n_neg"),
    )
    snapshot = circuit.snapshot()
    result = simulate(snapshot)

    report = build_equation_report(snapshot, result, len(result.time) - 1)

    laws = {line.component_ids[0]: line for line in report.laws}
    assert laws["B1"].symbolic == "V_B1 = E_B1"
    assert laws["A1"].symbolic == "V_A1 = 0"
    assert laws["VM1"].symbolic == "I_VM1 = 0"
    assert all(abs(line.residual) < 1e-9 for line in report.laws)
    assert all(abs(line.residual) < 1e-9 for line in report.kcl)
    assert all(abs(line.residual) < 1e-9 for line in report.kvl)
    # The voltmeter takes no current, so no current law mentions it.
    assert not any("VM1" in line.component_ids for line in report.kcl)


# ----- Fixes from the second review ---------------------------------------------------


def test_an_ammeter_across_a_resistor_is_named_as_shorting_it() -> None:
    circuit = _circuit(
        Resistor("R1", "n_pos", "n1", 100.0),
        Resistor("R2", "n1", "n_neg", 100.0),
        Ammeter("A1", "n1", "n_neg"),
    )
    snapshot = circuit.snapshot()

    assert bypassing_ammeters(snapshot) == (("A1",), ("R2",))
    result = simulate(snapshot)
    assert _final(result, "R2") == pytest.approx((0.0, 0.0), abs=1e-12)
    assert _final(result, "A1")[1] == pytest.approx(0.12)


def test_an_ammeter_in_series_with_a_parallel_branch_is_not_flagged() -> None:
    circuit = _circuit(
        Resistor("R1", "n_pos", "n_neg", 100.0),
        Ammeter("A1", "n_pos", "n2"),
        Resistor("R2", "n2", "n_neg", 100.0),
    )

    assert bypassing_ammeters(circuit.snapshot()) == ((), ())


def test_a_voltmeter_with_one_end_touching_nothing_reads_zero_not_the_battery() -> None:
    circuit = _circuit(
        Resistor("R1", "n_pos", "n_neg", 100.0),
        Voltmeter("VM1", "n_pos", "n2"),
    )

    assert _final(simulate(circuit.snapshot()), "VM1") == pytest.approx((0.0, 0.0))


def test_two_voltmeters_in_series_share_the_battery_voltage() -> None:
    circuit = _circuit(
        Resistor("R1", "n_pos", "n_neg", 100.0),
        Voltmeter("VM1", "n_pos", "n2"),
        Voltmeter("VM2", "n2", "n_neg"),
    )
    result = simulate(circuit.snapshot())

    assert _final(result, "VM1")[0] == pytest.approx(6.0)
    assert _final(result, "VM2")[0] == pytest.approx(6.0)


def test_a_branch_behind_an_open_switch_with_a_voltmeter_solves_as_dead() -> None:
    circuit = _circuit(
        Lamp("LP1", "n_pos", "n_neg", 12.0),
        Switch("S1", "n_pos", "n2", closed=False),
        Resistor("R2", "n2", "n3", 100.0),
        Voltmeter("VM1", "n3", "n_neg"),
    )
    snapshot = circuit.snapshot()

    assert validate(snapshot) == ()
    result = simulate(snapshot)
    assert _final(result, "LP1") == pytest.approx((12.0, 1.0))
    assert _final(result, "R2") == pytest.approx((0.0, 0.0), abs=1e-12)
    assert _final(result, "VM1")[0] == pytest.approx(0.0, abs=1e-12)
    assert _final(result, "S1")[0] == pytest.approx(12.0)
    report = build_equation_report(snapshot, result, len(result.time) - 1)
    assert all(abs(line.residual) < 1e-9 for line in report.kcl + report.kvl + report.laws)


def test_a_battery_cut_off_from_the_main_one_is_still_reported() -> None:
    circuit = _circuit(
        Lamp("LP1", "n_pos", "n_neg", 12.0),
        Switch("S1", "n_pos", "n2", closed=False),
        Battery("B1", "n2", "n3", 6.0),
        Resistor("R2", "n3", "n2", 10.0),
    )

    assert validate(circuit.snapshot())[0].code == "floating-subcircuit"


def test_two_closed_switches_side_by_side_share_the_current() -> None:
    circuit = _circuit(
        Switch("S1", "n_pos", "n1"),
        Switch("S2", "n_pos", "n1"),
        Lamp("LP1", "n1", "n_neg", 12.0),
    )
    snapshot = circuit.snapshot()

    assert validate(snapshot) == ()
    result = simulate(snapshot)
    assert _final(result, "LP1") == pytest.approx((12.0, 1.0))
    assert _final(result, "S1")[1] == pytest.approx(0.5)
    assert _final(result, "S2")[1] == pytest.approx(0.5)
    report = build_equation_report(snapshot, result, len(result.time) - 1)
    assert all(abs(line.residual) < 1e-9 for line in report.kcl + report.kvl + report.laws)


def test_a_closed_switch_across_the_battery_is_still_a_short() -> None:
    circuit = _circuit(
        Switch("S1", "n_pos", "n_neg"),
        Switch("S2", "n_pos", "n_neg"),
        Lamp("LP1", "n_pos", "n_neg", 12.0),
    )

    assert validate(circuit.snapshot())[0].code == "source-loop"


def test_an_extra_battery_reads_like_the_main_one() -> None:
    circuit = _circuit(
        Battery("B1", "n1", "n_pos", 6.0),
        Resistor("R1", "n1", "n_neg", 18.0),
    )
    snapshot = circuit.snapshot()
    result = simulate(snapshot)

    # Both give energy: positive current out of the + end, positive power.
    assert _final_power(result, "B1") == pytest.approx((6.0, 1.0, 6.0))
    assert -float(result.source_current[-1]) == pytest.approx(1.0)
    report = build_equation_report(snapshot, result, len(result.time) - 1)
    assert all(abs(line.residual) < 1e-9 for line in report.kcl)
    flows = reconstruct_wire_flows(snapshot, result, len(result.time) - 1)
    assert all(residual < 1e-9 for residual in flows.net_residuals.values())
