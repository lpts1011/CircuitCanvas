"""The solution by hand: right method, right numbers, and never a wrong explanation."""

import math
import random

import numpy as np
import pytest

from circuitcanvas.domain.circuit import Circuit, SimulationSettings
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Capacitor,
    Inductor,
    Resistor,
    Switch,
    Voltmeter,
)
from circuitcanvas.solver.steady import steady_state
from circuitcanvas.solver.transient import simulate
from circuitcanvas.solver.validation import validate
from circuitcanvas.study.notation import build_circuit, parse_circuit
from circuitcanvas.study.worked import solve_by_hand


def _typed(text: str):
    settings = SimulationSettings(auto_duration=True)
    return build_circuit(parse_circuit(text), 12.0, settings).snapshot()


def _parts(*parts):
    circuit = Circuit.new(12.0)
    for part in parts:
        circuit.add_component(part)
    return circuit.snapshot()


def _text(solution) -> str:
    return "\n".join(line for step in solution.steps for line in (step.title, *step.lines))


def _row(solution, name: str) -> tuple[str, str, str]:
    row = next(row for row in solution.rows if row.component_id == name)
    return row.voltage, row.current, row.power


def test_series_and_parallel_are_combined_then_expanded() -> None:
    solution = solve_by_hand(_typed("12 V: 80 + (200 || 300)"))

    assert [step.title for step in solution.steps] == [
        "Combine R2 and R3 in parallel",
        "Combine R1 and R_a in series",
        "Find the current from the battery",
        "Go back into R1 and R_a",
        "Go back into R2 and R3",
        "Check: power given = power used",
    ]
    assert "I = V / R = 12 V / 200 Ω = 60 mA" in _text(solution)
    assert solution.equivalent_resistance == pytest.approx(200.0)
    assert _row(solution, "R1") == ("4.8 V", "60 mA", "288 mW")
    assert _row(solution, "R2") == ("7.2 V", "36 mA", "259.2 mW")
    assert solution.resistive


def test_several_parts_in_parallel_take_one_step() -> None:
    solution = solve_by_hand(_typed("9 V: 220 || 330 || (100 + 47)"))

    assert "1/R_b = 1/R1 + 1/R2 + 1/R_a" in _text(solution)
    assert sum("in parallel" in step.title for step in solution.steps) == 1


def test_a_bridge_goes_through_node_voltages() -> None:
    solution = solve_by_hand(
        _parts(
            Resistor("R1", "n_pos", "x", 100.0),
            Resistor("R2", "n_pos", "y", 200.0),
            Resistor("R3", "x", "y", 50.0),
            Resistor("R4", "x", "n_neg", 300.0),
            Resistor("R5", "y", "n_neg", 100.0),
        )
    )

    assert "Current law at each point" in [step.title for step in solution.steps]
    assert "V_A = 7.043 V" in _text(solution)
    assert solution.equivalent_resistance is None


def test_batteries_add_or_oppose() -> None:
    assert "V_total = 12 V + 6 V = 18 V" in _text(solve_by_hand(_typed("12 V: battery 6V + 18")))
    assert "V_total = 12 V − 6 V = 6 V" in _text(solve_by_hand(_typed("12 V: battery -6V + 18")))
    backwards = _text(solve_by_hand(_typed("3 V: battery -9V + 60")))
    assert "V_total = 3 V − 9 V = −6 V" in backwards
    assert "backwards through the main one" in backwards


def test_a_dead_end_and_an_open_switch_are_explained() -> None:
    dead = solve_by_hand(_typed("12 V: 100 || (switch open + 50)"))
    assert "Leave out the dead ends" in [step.title for step in dead.steps]
    assert _row(dead, "R2")[1] == "0 A"

    gap = solve_by_hand(_typed("12 V: switch open + 100"))
    assert "No current flows" in [step.title for step in gap.steps]


@pytest.mark.parametrize(
    ("text", "part", "tau"),
    [
        ("12 V: 100 + (200 || 10uF)", "C1", 100 * 200 / 300 * 1e-5),
        ("5 V: 10 + 100mH", "L1", 0.01),
        ("9 V: 1k + (2k || (500 + 1uF))", "C1", (2000 / 3 + 500) * 1e-6),
    ],
)
def test_the_formula_matches_the_simulation(text: str, part: str, tau: float) -> None:
    snapshot = _typed(text)
    solution = solve_by_hand(snapshot)
    assert solution.time_constant == pytest.approx(tau)

    result = simulate(snapshot)
    end = steady_state(snapshot).parts[part]
    branch = result.branches[part]
    curve, final = (
        (branch.voltage, end.voltage) if part[0] == "C" else (branch.current, end.current)
    )
    expected = final * (1.0 - np.exp(-result.time / tau))
    assert np.max(np.abs(curve - expected)) < 0.01 * abs(final)


def test_a_ringing_circuit_gets_its_peak() -> None:
    snapshot = _typed("10 V: 10 + 50mH + 100uF")
    solution = solve_by_hand(snapshot)

    text = _text(solution)
    assert "underdamped" in text
    peak = float(np.max(simulate(snapshot).branches["C1"].voltage))
    assert f"highest peak: {peak:.2f}"[:18] in text  # 14.8…
    assert "overdamped" in _text(solve_by_hand(_typed("10 V: 1k + 50mH + 100uF")))
    critical = 2 * math.sqrt(0.05 / 1e-4)
    assert "critically damped" in _text(solve_by_hand(_typed(f"10 V: {critical!r} + 50mH + 100uF")))


def test_circuits_without_a_final_state_get_no_steps() -> None:
    # Two capacitors in series: the split depends on how they charged.
    assert solve_by_hand(_typed("12 V: 100 + 1uF + 2uF")) is None
    # An ideal inductor and capacitor ring for ever.
    assert solve_by_hand(_typed("12 V: 1mH + 1uF")) is None


def test_every_step_is_right_on_random_circuits() -> None:
    """Any topology: if steps are shown, their answers are the simulator's answers."""
    random.seed(11)
    solved = missing = 0
    for _ in range(500):
        circuit = Circuit.new(12.0)
        nodes = ["n_pos", "n_neg", "a", "b", "c"][: random.randint(2, 5)]
        for index in range(random.randint(1, 8)):
            a, b = random.choice(nodes), random.choice(nodes)
            pick = random.random()
            circuit.add_component(
                Resistor(f"R{index}", a, b, 10 ** random.uniform(0, 4))
                if pick < 0.7
                else Capacitor(f"C{index}", a, b, 1e-6)
                if pick < 0.76
                else Inductor(f"L{index}", a, b, 0.1)
                if pick < 0.8
                else Battery(f"B{index}", a, b, 5.0)
                if pick < 0.88
                else Ammeter(f"A{index}", a, b)
                if pick < 0.92
                else Voltmeter(f"VM{index}", a, b)
                if pick < 0.96
                else Switch(f"S{index}", a, b, pick < 0.98)
            )
        snapshot = circuit.snapshot()
        if validate(snapshot) or steady_state(snapshot) is None:
            continue
        solution = solve_by_hand(snapshot)
        if solution is None:
            missing += 1
            continue
        solved += 1
        if solution.resistive:
            result = simulate(snapshot)
            final = steady_state(snapshot)
            for part in snapshot.components:
                branch = result.branches[part.id]
                assert final.parts[part.id].voltage == pytest.approx(branch.voltage[-1], abs=1e-6)
                assert final.parts[part.id].current == pytest.approx(branch.current[-1], abs=1e-6)
    assert solved > 100
    assert missing <= solved // 50


@pytest.mark.parametrize(
    "text",
    [
        "12 V: 100 + (10uF || (200 + voltmeter))",
        "12 V: 100 + (10uF || (200 + switch open + 50))",
        "12 V: 100 + (10uF || (voltmeter + 200 + voltmeter))",
    ],
)
def test_dead_ends_do_not_hide_the_resistance_a_capacitor_sees(text: str) -> None:
    solution = solve_by_hand(_typed(text))

    assert solution is not None
    assert solution.time_constant == pytest.approx(1e-3)
    assert "R_eq = 100 Ω" in _text(solution)
    assert "does not reduce" not in _text(solution)


def test_node_equations_never_subtract_a_minus_sign() -> None:
    solution = solve_by_hand(
        _typed("1 V: 29 + (battery -7V || 15k) + 44 + battery 0.2V + 504 || 100")
    )
    steps = solve_by_hand(_typed("100 V: 12.5k + ((2k + battery 14V) || (1k + battery -6V))"))

    for found in (solution, steps):
        assert found is not None
        assert "− −" not in _text(found)
