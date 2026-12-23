"""Circuits as text: reading, drawing them tidily, and writing them back."""

from itertools import combinations

import pytest

from circuitcanvas.domain.circuit import SimulationSettings
from circuitcanvas.domain.components import ComponentKind
from circuitcanvas.solver.transient import simulate
from circuitcanvas.solver.validation import validate
from circuitcanvas.study.notation import (
    Group,
    NotationError,
    build_circuit,
    parse_circuit,
    write_circuit,
)

SETTINGS = SimulationSettings(auto_duration=True)
CIRCUITS = [
    "12 V: 100",
    "12 V: 100 + (200 || 300)",
    "9V: R1=4k7 + C1=10uF",
    "10 + 20 + 30 + 40 + 50 + 60",
    "5V: lamp 12 || (switch open + 1e3) || 22mH",
    "battery -6V + 100 + battery 1.5V",
    "ammeter + 10 + (20 || 30 || (40 + 50 || 60) || voltmeter) + 5 + 6",
    "(1 + (2 || (3 + (4 || 5)))) || 6",
]


def _build(text: str):
    return build_circuit(parse_circuit(text), 12.0, SETTINGS)


def test_parallel_binds_tighter_than_series() -> None:
    tree = parse_circuit("100 + 200 || 300").tree

    assert isinstance(tree, Group)
    assert tree.how == "series"
    assert tree.items[1].how == "parallel"
    assert parse_circuit("100").voltage is None
    assert parse_circuit("4.5V: 100").voltage == 4.5


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("4k7", ComponentKind.RESISTOR, 4700.0),
        ("1e+3", ComponentKind.RESISTOR, 1000.0),
        ("10 uF", ComponentKind.CAPACITOR, 1e-5),
        ("22mH", ComponentKind.INDUCTOR, 0.022),
        ("Lamp 6", ComponentKind.LAMP, 6.0),
        ("battery 1.5 V", ComponentKind.BATTERY, 1.5),
        ("switch", ComponentKind.SWITCH, 1.0),
        ("S2 = open", ComponentKind.SWITCH, 0.0),
        ("VM", ComponentKind.VOLTMETER, 0.0),
    ],
)
def test_ways_to_write_a_part(text: str, kind: ComponentKind, value: float) -> None:
    part = parse_circuit(text).tree

    assert part.kind is kind
    assert part.value == pytest.approx(value)


@pytest.mark.parametrize(
    ("text", "hint"),
    [
        ("", "Type a circuit"),
        ("100 +", "missing at the end"),
        ("(100", "never closed"),
        ("100)", "no “(”"),
        ("|| 5", "missing before"),
        ("100 | 200", "Use ||"),
        ("X1 = 5", "not a part name"),
        ("R1", "needs a value"),
        ("banana", "not a value"),
        ("0", "out of range"),
        ("R1=1 + R1=2", "used twice"),
        (" + ".join(["1"] * 61), "the most is 60"),
        ("(" * 30 + "1" + ")" * 30, "too many brackets"),
    ],
)
def test_mistakes_are_explained(text: str, hint: str) -> None:
    with pytest.raises(NotationError, match=hint.replace("|", r"\|").replace("(", r"\(")):
        parse_circuit(text)


@pytest.mark.parametrize("text", CIRCUITS)
def test_built_circuits_solve_and_write_back_the_same(text: str) -> None:
    circuit = _build(text)
    snapshot = circuit.snapshot()

    assert validate(snapshot) == ()
    written = write_circuit(snapshot)
    again = _build(written)
    assert write_circuit(again.snapshot()) == written
    before, after = simulate(snapshot), simulate(again.snapshot())
    assert set(circuit.components) == set(again.components)
    for name in circuit.components:
        assert after.branches[name].current[-1] == pytest.approx(
            before.branches[name].current[-1], abs=1e-9
        )


@pytest.mark.parametrize("text", CIRCUITS)
def test_no_two_cards_overlap(text: str) -> None:
    for (ax, ay), (bx, by) in combinations(_build(text).positions.values(), 2):
        assert abs(ax - bx) >= 168 or abs(ay - by) >= 98


def test_new_parts_after_building_get_fresh_names() -> None:
    circuit = _build("R1=10 + R7=20")

    assert circuit.next_id("R") == "R8"


def test_a_bridge_cannot_be_written() -> None:
    from circuitcanvas.domain.circuit import Circuit
    from circuitcanvas.domain.components import Resistor

    circuit = Circuit.new()
    for name, a, b in (
        ("R1", "n_pos", "x"),
        ("R2", "n_pos", "y"),
        ("R3", "x", "y"),
        ("R4", "x", "n_neg"),
        ("R5", "y", "n_neg"),
    ):
        circuit.add_component(Resistor(name, a, b, 100.0))
    assert write_circuit(circuit.snapshot()) is None


@pytest.mark.parametrize("text", [" V1 = 9 V: 100", "v1=9V: 100", "V1 9 V : 100"])
def test_the_battery_may_be_named(text: str) -> None:
    assert parse_circuit(text).voltage == 9.0


@pytest.mark.parametrize(
    "text",
    [
        "12V 100 + 200",
        "12 V, 100 + 200",
        "12 volts: 100R + 200 ohms",
        "12V(100 + 200)",
        "V1 = 12V 100 + 200",
    ],
)
def test_common_ways_to_write_the_same_circuit(text: str) -> None:
    typed = parse_circuit(text)

    assert typed.voltage == 12.0
    assert [part.value for part in typed.tree.items] == [100.0, 200.0]


def test_a_battery_in_the_loop_is_not_taken_for_the_main_one() -> None:
    typed = parse_circuit("6V + 100")

    assert typed.voltage is None
    assert typed.tree.items[0].kind is ComponentKind.BATTERY


def test_a_prefix_without_a_unit_asks_for_one() -> None:
    with pytest.raises(NotationError, match="0.1uF for a capacitor"):
        parse_circuit("12 V: 1k + 0.1u")


@pytest.mark.parametrize(
    ("text", "closed", "moment"),
    [
        ("switch opens 50ms", True, 0.05),
        ("switch closes at 2 s", False, 2.0),
        ("S1 = opens after 10us", True, 1e-5),
        ("Switch Opens 1 second", True, 1.0),
    ],
)
def test_a_switch_may_flip_at_a_time(text: str, closed: bool, moment: float) -> None:
    circuit = build_circuit(parse_circuit(f"12 V: {text} + 100"), 12.0, SETTINGS)
    switch = circuit.components["S1"]

    assert (switch.closed, switch.flips_at) == (closed, pytest.approx(moment))
    written = write_circuit(circuit.snapshot())
    again = build_circuit(parse_circuit(written), 12.0, SETTINGS)
    assert again.components["S1"] == switch


@pytest.mark.parametrize("text", ["switch opens", "switch opens soon", "switch opens 0s"])
def test_a_flip_needs_a_real_time(text: str) -> None:
    with pytest.raises(NotationError):
        parse_circuit(f"12 V: {text} + 100")
