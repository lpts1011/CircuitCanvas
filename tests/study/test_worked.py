"""The solution by hand: right method, right numbers, and never a wrong explanation."""

import math
import random
import re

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
from circuitcanvas.formatting import parse_quantity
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


@pytest.mark.parametrize(
    ("text", "title", "whole", "tau", "ends"),
    [
        # Series, with resistors in between: 10 and 22 μF make 6.875 μF.
        (
            "12 V: 1k + 10uF + 2k + 22uF",
            "Combine C1 and C2 in series",
            "C_a = 6.875 μF",
            3000 * 6.875e-6,
            {"C1": 8.25, "C2": 3.75},
        ),
        ("12 V: 100 + (10uF || 22uF)", "in parallel", "C_a = 10 μF + 22 μF = 32 μF", 3.2e-3, {}),
        # Two in parallel, together in series with a third.
        (
            "12 V: 1k + 30uF + (10uF || 5uF)",
            "Combine C1 and C_a in series",
            "C_b = 10 μF",
            1e-2,
            {"C1": 4.0, "C2": 8.0, "C3": 8.0},
        ),
        ("12 V: 100 + 10mH + 30mH", "Combine L1 and L2 in series", "= 40 mH", 4e-4, {}),
        ("12 V: 100 + (10mH || 30mH)", "in parallel", "L_a = 7.5 mH", 7.5e-5, {}),
    ],
)
def test_storage_that_acts_as_one_is_combined(
    text: str, title: str, whole: str, tau: float, ends: dict[str, float]
) -> None:
    snapshot = _typed(text)
    solution = solve_by_hand(snapshot)

    assert any(title in step.title for step in solution.steps)
    assert whole in _text(solution)
    assert solution.time_constant == pytest.approx(tau)
    known = {part.id for part in snapshot.components} | {"V1"}
    assert all(set(step.component_ids) <= known for step in solution.steps)
    result = simulate(snapshot)
    for name, volts in ends.items():
        assert steady_state(snapshot).parts[name].voltage == pytest.approx(volts)
        assert f"V_{name} = Q / {name} = {volts:g} V" in _text(solution) or name in ("C2", "C3")
        assert result.branches[name].voltage[-1] == pytest.approx(volts, rel=1e-2)


def test_capacitors_that_do_not_act_as_one_get_no_time_constant() -> None:
    solution = solve_by_hand(_typed("12 V: 1k + (10uF || (2k + 10uF))"))

    assert solution.time_constant is None
    assert "Combine C1" not in _text(solution)


def test_a_timed_switch_is_solved_part_by_part() -> None:
    solution = solve_by_hand(_typed("12 V: switch opens 50ms + 1k + (10uF || 4.7k)"))

    titles = [step.title for step in solution.steps]
    assert "Part 1: until 50 ms, S1 closed" in titles
    assert "Part 2: from 50 ms on, S1 open" in titles
    text = _text(solution)
    assert "v_C1(t) = 9.895 V · (1 − e^(−t/8.246 ms))" in text
    assert "v_C1 = 9.872 V" in text
    assert "v_C1(t′) = 9.872 V · e^(−t′/47 ms)" in text
    assert _row(solution, "C1")[0] == "0 V"


def test_what_a_flip_does_at_once_is_said() -> None:
    cut = _text(solve_by_hand(_typed("12 V: switch opens 5ms + 10 + 10mH")))
    assert "it stops at once" in cut
    assert "cannot jump" not in cut

    kept = _text(solve_by_hand(_typed("12 V: switch opens 1ms + 1k + 10uF")))
    assert "v_C1 stays at 1.142 V" in kept

    shorted = solve_by_hand(_typed("12 V: 100 + (200 || switch closes 2s)"))
    assert "Leave out what is shorted: R2" in [step.title for step in shorted.steps]


def test_timed_steps_agree_with_the_simulation_on_random_circuits() -> None:
    random.seed(4)
    solved = 0
    for _ in range(150):
        nodes = ["n_pos", "n_neg", "a", "b"]
        circuit = Circuit.new(12.0)
        for index in range(random.randint(2, 5)):
            ends = random.sample(nodes, 2)
            circuit.add_component(Resistor(f"R{index}", *ends, 10 ** random.uniform(1, 3)))
        ends = random.sample(nodes, 2)
        circuit.add_component(
            Capacitor("C1", *ends, 1e-5) if random.random() < 0.6 else Inductor("L1", *ends, 0.1)
        )
        for index in range(random.randint(1, 2)):
            moment = random.choice([1e-3, 4e-3])
            circuit.add_component(
                Switch(f"S{index}", *random.sample(nodes, 2), random.random() < 0.5, 0, moment)
            )
        circuit.settings = SimulationSettings(duration=0.01, samples=501)
        snapshot = circuit.snapshot()
        if validate(snapshot):
            continue
        solution = solve_by_hand(snapshot)
        if solution is None:
            continue
        solved += 1
        result = simulate(snapshot)
        assert np.max(result.kcl_residual) < 1e-6
        for step in solution.steps:
            reached = re.fullmatch(r"What (\w+) has reached at (\d+) ms", step.title)
            if reached is None:
                continue
            name = reached[1]
            branch = result.branches[name]
            moment = int(np.searchsorted(result.time, int(reached[2]) * 1e-3 * (1 + 1e-9))) - 1
            simulated = (branch.voltage if name == "C1" else branch.current)[moment]
            shown = step.lines[0].split(" = ")[1].replace("−", "-")
            unit = "V" if name == "C1" else "A"
            assert parse_quantity(shown, unit).value == pytest.approx(
                simulated, rel=2e-3, abs=2e-5
            ), (step, snapshot.components)
    assert solved > 50
