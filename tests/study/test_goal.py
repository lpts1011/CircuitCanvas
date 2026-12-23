"""Finding the value that gives a wanted current, voltage, power or time constant."""

import pytest

from circuitcanvas.domain.circuit import SimulationSettings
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
