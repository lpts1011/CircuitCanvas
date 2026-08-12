"""Finding the value that gives a wanted current, voltage, power or time constant."""

import pytest

from circuitcanvas.domain.circuit import Circuit, SimulationSettings
from circuitcanvas.domain.components import Resistor
from circuitcanvas.study.goal import Goal, find_value, measure, standard_value, with_value
from circuitcanvas.study.notation import build_circuit, parse_circuit


def _snapshot(text: str):
    return build_circuit(parse_circuit(text), 12.0, SimulationSettings()).snapshot()


@pytest.mark.parametrize(
    ("goal", "values"),
    [
        (Goal("R2", "current", "R1", 0.02), [500.0]),
        (Goal("V1", "voltage", "R2", 9.0), [18.0]),
        # Two resistors take the same power, either side of the maximum.
        (Goal("R2", "power", "R2", 0.32), [50.0, 200.0]),
        # Exactly the maximum, where the two meet.
        (Goal("R2", "power", "R2", 0.36), [100.0]),
    ],
)
def test_finds_every_value(goal: Goal, values: list[float]) -> None:
    snapshot = _snapshot("12 V: R1=100 + R2=100")

    found = find_value(snapshot, goal)

    assert list(found.values) == pytest.approx(values, rel=1e-6)
    for value in found.values:
        got = measure(with_value(snapshot, goal.change, value), goal.quantity, goal.of)
        assert got == pytest.approx(goal.target)


def test_says_what_is_possible_when_the_target_is_not() -> None:
    found = find_value(_snapshot("12 V: R1=100 + R2=100"), Goal("R2", "power", "R2", 1.0))

    assert found.values == ()
    assert found.reachable[1] == pytest.approx(0.36)
    assert found.best == pytest.approx(100.0)


def test_time_constant_and_parts_that_make_no_difference() -> None:
    snapshot = _snapshot("12 V: R1=100 + C1=10uF")

    assert find_value(snapshot, Goal("C1", "time constant", "", 0.01)).values == pytest.approx(
        (1e-4,)
    )
    # A capacitor ends at the battery voltage whatever the resistor.
    assert find_value(snapshot, Goal("R1", "voltage", "C1", 3.0)) is None


def test_standard_values() -> None:
    assert [standard_value(value) for value in (437, 9.6, 1000, 0.23)] == [430, 10, 1000, 0.24]


def test_finds_both_values_close_to_a_balance_point() -> None:
    # B1 works against the 12 V battery: 0.1 V either side of it gives 0.1 mA.
    found = find_value(_snapshot("12 V: battery -6V + 1k"), Goal("B1", "current", "R1", 1e-4))

    assert found is not None
    assert found.values == pytest.approx((11.9, 12.1))
    assert found.reachable[0] == pytest.approx(0.0, abs=1e-8)


def test_balances_a_bridge() -> None:
    circuit = Circuit.new(10.0)
    for name, ends, ohms in (
        ("R1", ("n_pos", "left"), 100.0),
        ("R2", ("left", "n_neg"), 200.0),
        ("R3", ("n_pos", "right"), 300.0),
        ("R4", ("right", "n_neg"), 100.0),
        ("R5", ("left", "right"), 50.0),
    ):
        circuit.add_component(Resistor(name, *ends, ohms))
    circuit.open_edge = None

    found = find_value(circuit.snapshot(), Goal("R4", "current", "R5", 1e-5))

    # Balanced at R4 = 600 Ω; a tiny current flows either side of that.
    assert found is not None
    assert len(found.values) == 2
    assert found.values[0] < 600.0 < found.values[1]
