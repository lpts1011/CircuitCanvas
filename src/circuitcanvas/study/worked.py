"""Solve a circuit the way it is done on paper, one explained step at a time.

Resistors are combined in series and parallel until one loop is left, then the
answer is carried back out to every part. A circuit that does not reduce (a bridge,
or batteries in different branches) goes through the node-voltage method. One
capacitor or inductor (or several that act as one) adds its time constant and
formula; a series RLC loop adds its damping. When a switch flips part-way through,
each part of the run is solved in turn, starting from what the last one left.

The matrix solver works out the same final values independently. If the two ever
disagree, no steps are shown at all: a wrong explanation is worse than none.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import (
    Ammeter,
    Battery,
    Capacitor,
    Component,
    Inductor,
    Lamp,
    Resistor,
    Switch,
    Voltmeter,
    flip_time,
)
from circuitcanvas.domain.phases import Phase, phases
from circuitcanvas.formatting import format_component_value, format_si
from circuitcanvas.solver.mna import assemble
from circuitcanvas.solver.steady import Reading, SteadyState, steady_state
from circuitcanvas.solver.timescale import natural_frequencies
from circuitcanvas.solver.validation import Networks, validate

from .reduction import Branch, reduce_branches, touching
from .storage import Combined, combine_storage

MAIN = "V1"


@dataclass(frozen=True, slots=True)
class Step:
    title: str
    lines: tuple[str, ...]
    #: Parts to outline on the canvas while this step is read.
    component_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PartRow:
    """One line of the table of answers. Empty strings where a quantity has no meaning."""

    component_id: str
    value: str
    voltage: str
    current: str
    power: str


@dataclass(frozen=True, slots=True)
class WorkedSolution:
    steps: tuple[Step, ...]
    rows: tuple[PartRow, ...]
    #: Resistance the battery sees, when the circuit reduces to one.
    equivalent_resistance: float | None
    #: Set for a circuit with one capacitor or inductor, or several that act as one.
    time_constant: float | None
    #: True when nothing in the circuit stores energy, so nothing changes with time.
    resistive: bool


def ohms(value: float) -> str:
    return format_si(value, "Ω")


def volts(value: float) -> str:
    return format_si(abs(value), "V", zero_below=1e-9)


def amps(value: float) -> str:
    return format_si(abs(value), "A")


def signed(value: float, unit: str) -> str:
    """Like ``volts`` and ``amps``, but with a true minus sign for the other direction."""
    text = format_si(abs(value), unit, zero_below=1e-9 if unit == "V" else 1e-12)
    return f"−{text}" if value < 0.0 and not text.startswith("0 ") else text


def names(ids: tuple[str, ...] | list[str]) -> str:
    if len(ids) <= 1:
        return "".join(ids)
    return ", ".join(ids[:-1]) + " and " + ids[-1]


def _combine_step(branch: Branch) -> Step:
    items = [child for child, _ in branch.children]
    listed = names([item.name for item in items])
    if branch.how == "series":
        lines = (
            f"{listed} are in series: the same current goes through each, so they add.",
            f"{branch.name} = " + " + ".join(item.name for item in items),
            f"{branch.name} = "
            + " + ".join(ohms(item.resistance) for item in items)
            + f" = {ohms(branch.resistance)}",
        )
        return Step(f"Combine {listed} in series", lines, branch.parts())
    if len(items) == 2:
        one, two = items
        rule = (
            f"{branch.name} = {one.name}·{two.name} / ({one.name} + {two.name})",
            f"{branch.name} = {ohms(one.resistance)} · {ohms(two.resistance)} / "
            f"{ohms(one.resistance + two.resistance)} = {ohms(branch.resistance)}",
        )
    else:
        rule = (
            f"1/{branch.name} = " + " + ".join(f"1/{item.name}" for item in items),
            f"1/{branch.name} = "
            + " + ".join(f"1/{ohms(item.resistance)}" for item in items)
            + f", so {branch.name} = {ohms(branch.resistance)}",
        )
    return Step(
        f"Combine {listed} in parallel",
        (f"{listed} join the same two points, so they are in parallel.", *rule),
        branch.parts(),
    )


def _expand_step(branch: Branch, current: float) -> tuple[Step, list[tuple[Branch, float]]]:
    """Share a combination's current or voltage among what it is made of."""
    voltage = current * branch.resistance
    if branch.how == "series":
        lines = [f"The same {amps(current)} goes through each part of {branch.name}: V = I · R."]
        inside = [(child, sign * current) for child, sign in branch.children]
        lines += [
            f"V_{_sub(child.name)} = {amps(current)} · {ohms(child.resistance)} = "
            f"{volts(current * child.resistance)}"
            for child, _ in inside
        ]
    else:
        lines = [
            f"Every branch of {branch.name} has the same voltage across it.",
            f"V = {amps(current)} · {ohms(branch.resistance)} = {volts(voltage)}",
        ]
        inside = [(child, sign * voltage / child.resistance) for child, sign in branch.children]
        lines += [
            f"I_{_sub(child.name)} = {volts(voltage)} / {ohms(child.resistance)} = {amps(share)}"
            for child, share in inside
        ]
    title = f"Go back into {names([child.name for child, _ in branch.children])}"
    return Step(title, tuple(lines), branch.parts()), inside


def _sub(name: str) -> str:
    """ "R_a" as a subscript: "a", so its voltage reads V_a rather than V_R_a."""
    return name.removeprefix("R_")


# ----- From the drawn circuit to branches -----------------------------------------------


def _final_branches(
    snapshot: CircuitSnapshot, *, gone: str = "", without_batteries: bool = False
) -> tuple[list[Branch], Networks]:
    """The circuit once settled: capacitors are gaps; inductors and 0 V parts are wires.

    ``gone`` leaves one part out, and ``without_batteries`` turns every battery into
    a wire: together they give what a capacitor or inductor sees looking back.
    """
    joined = Networks()
    if without_batteries:
        joined.union(snapshot.source.node_b, snapshot.source.node_a)
    for part in snapshot.components:
        if part.id != gone and (
            isinstance(part, Inductor | Ammeter)
            or (isinstance(part, Switch) and part.closed)
            or (without_batteries and isinstance(part, Battery))
        ):
            joined.union(part.node_a, part.node_b)
    branches = []
    if not without_batteries:
        source = snapshot.source
        branches.append(
            Branch(MAIN, joined.find(source.node_a), joined.find(source.node_b), emf=source.voltage)
        )
    for part in snapshot.components:
        if part.id == gone:
            continue
        ends = joined.find(part.node_a), joined.find(part.node_b)
        if isinstance(part, Resistor | Lamp):
            branches.append(Branch(part.id, *ends, part.resistance))
        elif isinstance(part, Battery) and not without_batteries:
            branches.append(Branch(part.id, *ends, emf=part.voltage))
    return branches, joined


def _idealised_step(snapshot: CircuitSnapshot) -> Step | None:
    """What each part that is not a resistor or battery becomes, and why."""
    lines = []
    ids: list[str] = []

    def add(kind: type | tuple[type, ...], text: str, only: bool | None = None) -> None:
        found = [
            part.id
            for part in snapshot.components
            if isinstance(part, kind)
            and (only is None or (isinstance(part, Switch) and part.closed is only))
        ]
        if found:
            ids.extend(found)
            lines.append(f"{names(found)}: {text}")

    add(Capacitor, "fully charged, so no more current flows. Treat as a gap.")
    add(Inductor, "the current is steady, so no voltage. Treat as a wire.")
    add(Ammeter, "no resistance. Treat as a wire.")
    add(Voltmeter, "lets no current through. Treat as a gap.")
    add(Switch, "closed. Treat as a wire.", True)
    add(Switch, "open. Treat as a gap.", False)
    if not lines:
        return None
    if any(isinstance(part, Capacitor | Inductor) for part in snapshot.components):
        return Step("Final values: long after the battery is connected", tuple(lines), tuple(ids))
    return Step("Simplify the meters and switches", tuple(lines), tuple(ids))


# ----- Final values ---------------------------------------------------------------------


@dataclass(slots=True)
class _Answers:
    #: Current through each part, from its a end to its b end.
    currents: dict[str, float] = field(default_factory=dict)
    equivalent: float | None = None


def _is_one_loop(branches: list[Branch]) -> bool:
    at = touching(branches)
    if not branches or any(len(joined) != 2 for joined in at.values()):
        return False
    reached = {branches[0].a}
    frontier = [branches[0].a]
    while frontier:
        for branch in at[frontier.pop()]:
            for node in (branch.a, branch.b):
                if node not in reached:
                    reached.add(node)
                    frontier.append(node)
    return len(reached) == len(at)


def _loop_step(branches: list[Branch]) -> tuple[Step, float, list[tuple[Branch, float]]]:
    """One loop left: total voltage over total resistance. Returns the battery's current."""
    main = next(branch for branch in branches if branch.name == MAIN)
    # Follow the current out of the main battery's + end and round to its − end.
    order: list[tuple[Branch, int]] = []
    node, last = main.a, main
    while node != main.b:
        branch = next(item for item in branches if item is not last and node in (item.a, item.b))
        sign = 1 if branch.a == node else -1
        order.append((branch, sign))
        node, last = (branch.b if sign == 1 else branch.a), branch
    batteries = [(branch, sign) for branch, sign in order if branch.emf is not None]
    resistors = [branch for branch, _ in order if branch.emf is None]
    assert main.emf is not None
    # Entering a battery at its − end (sign −1) adds its voltage.
    total = main.emf + sum(-sign * (branch.emf or 0.0) for branch, sign in batteries)
    resistance = sum(branch.resistance for branch in resistors)
    current = total / resistance
    lines = []
    if batteries:
        helping = [branch.name for branch, sign in batteries if sign == -1]
        against = [branch.name for branch, sign in batteries if sign == 1]
        if helping:
            verb = "pushes" if len(helping) == 1 else "push"
            lines.append(f"{names(helping)} {verb} the same way as the main battery: add.")
        if against:
            verb = "pushes" if len(against) == 1 else "push"
            lines.append(f"{names(against)} {verb} against the main battery: subtract.")
        sums = volts(main.emf) + "".join(
            (" + " if sign == -1 else " − ") + volts(branch.emf or 0.0)
            for branch, sign in batteries
        )
        negative = "−" if total < 0 else ""
        lines.append(f"V_total = {sums} = {negative}{volts(total)}")
    if len(resistors) > 1:
        lines.append(
            "R_total = "
            + " + ".join(ohms(branch.resistance) for branch in resistors)
            + f" = {ohms(resistance)}"
        )
    lines.append(f"I = V / R = {volts(total)} / {ohms(resistance)} = {amps(current)}")
    if total < 0:
        lines.append("The other battery wins, so current flows backwards through the main one.")
    through = [(branch, sign * current) for branch, sign in order]
    ids = tuple(name for branch in branches for name in branch.parts())
    return Step("Find the current from the battery", tuple(lines), ids), current, through


def _node_steps(branches: list[Branch], ground: str) -> tuple[list[Step], dict[str, float]] | None:
    """The node-voltage method, for a circuit that series and parallel cannot reduce."""
    # Batteries fix the difference between their ends, so nodes joined by batteries
    # share one unknown: V(node) = V(its reference) + offset.
    offset: dict[str, tuple[str, float]] = {}
    at = touching(branches)
    for start in [ground, *sorted(at)]:
        if start in offset:
            continue
        offset[start] = (start, 0.0)
        frontier = [start]
        while frontier:
            node = frontier.pop()
            for branch in at[node]:
                if branch.emf is None:
                    continue
                far = branch.b if branch.a == node else branch.a
                rise = -branch.emf if branch.a == node else branch.emf
                if far not in offset:
                    offset[far] = (start, offset[node][1] + rise)
                    frontier.append(far)
    unknowns = sorted(
        {reference for reference, _ in offset.values() if reference != ground},
        key=lambda node: min(
            index for index, branch in enumerate(branches) if node in (branch.a, branch.b)
        ),
    )
    if len(unknowns) > 6:
        return None
    letter = {node: chr(ord("A") + index) for index, node in enumerate(unknowns)}
    index = {node: row for row, node in enumerate(unknowns)}

    def written(node: str) -> str:
        reference, rise = offset[node]
        if reference == ground:
            return "0" if abs(rise) < 1e-12 else ("−" if rise < 0 else "") + volts(rise)
        name = f"V_{letter[reference]}"
        if abs(rise) < 1e-12:
            return name
        return f"{name} {'+' if rise > 0 else '−'} {volts(rise)}"

    size = len(unknowns)
    matrix, right = np.zeros((size, size)), np.zeros(size)
    terms: list[list[str]] = [[] for _ in unknowns]
    for branch in branches:
        if branch.emf is not None:
            continue
        for here, there in ((branch.a, branch.b), (branch.b, branch.a)):
            (own, own_rise), (other, other_rise) = offset[here], offset[there]
            if own in (ground, other):
                continue
            row, share = index[own], 1.0 / branch.resistance
            matrix[row, row] += share
            right[row] += share * (other_rise - own_rise)
            if other != ground:
                matrix[row, index[other]] -= share
            far = written(there)
            near = written(here)
            if far == "0":
                difference = near if " " not in near else f"({near})"
            elif far[0] == "−":
                difference = f"({near} + {far[1:]})"
            else:
                difference = f"({near} − {far if ' ' not in far or far[0] != 'V' else f'({far})'})"
            terms[row].append(f"{difference}/{ohms(branch.resistance)}")
    try:
        solved = np.linalg.solve(matrix, right)
    except np.linalg.LinAlgError:
        return None
    level = {
        node: rise + (0.0 if reference == ground else float(solved[index[reference]]))
        for node, (reference, rise) in offset.items()
    }

    where = []
    for node in unknowns:
        joined = [branch.name for branch in at[node]]
        where.append(f"V_{letter[node]}: the point where {names(joined)} meet")
    everything = tuple(name for branch in branches for name in branch.parts())
    if not unknowns:
        steps = [
            Step(
                "The batteries fix every voltage",
                (
                    "Follow the batteries from the main battery's − end (0 V): they alone set "
                    "the voltage of every point, so each resistor's voltage is known.",
                ),
                everything,
            )
        ]
        return [*steps, _ohm_step(branches, level, everything)], level
    steps = [
        Step(
            "Name the unknown voltages",
            (
                "No two resistors left are simply in series or parallel, so use the "
                "node-voltage method. Measure every voltage from the main battery's − end (0 V).",
                *where,
            ),
            everything,
        ),
        Step(
            "Current law at each point",
            (
                "The currents leaving a point add up to zero, and each is (voltage here − "
                "voltage there) / R.",
                *(f"{letter[node]}: {' + '.join(terms[index[node]])} = 0" for node in unknowns),
            ),
            everything,
        ),
        Step(
            "Solve the equations",
            tuple(
                f"V_{letter[node]} = {'−' if level[node] < -1e-9 else ''}{volts(level[node])}"
                for node in unknowns
            ),
        ),
    ]
    steps.append(_ohm_step(branches, level, everything))
    return steps, level


def _ohm_step(branches: list[Branch], level: dict[str, float], ids: tuple[str, ...]) -> Step:
    lines = []
    for branch in branches:
        if branch.emf is None:
            across = level[branch.a] - level[branch.b]
            lines.append(
                f"I_{_sub(branch.name)} = {volts(across)} / {ohms(branch.resistance)} = "
                f"{amps(across / branch.resistance)}"
            )
    return Step("Ohm's law for each resistor", tuple(lines), ids)


def _final_steps(snapshot: CircuitSnapshot) -> tuple[list[Step], _Answers] | None:
    branches, joined = _final_branches(snapshot)
    steps: list[Step] = []
    simplify = _idealised_step(snapshot)
    if simplify is not None:
        steps.append(simplify)
    answers = _Answers()
    state = reduce_branches(branches)
    dead = tuple(name for branch in state.dead for name in branch.parts() if name != MAIN)
    for name in dead:
        answers.currents[name] = 0.0

    if not state.branches:
        steps.append(
            Step(
                "No current flows",
                (
                    "There is a gap in every path from the battery's + end back to its − end, "
                    "so the current is 0 everywhere.",
                    "Each resistor then has V = 0 · R = 0, and the whole battery voltage "
                    "appears across the gap.",
                ),
                dead,
            )
        )
        return steps, answers

    needed = {id(branch) for branch in state.branches}
    for branch in reversed(state.made):
        if id(branch) in needed:
            needed.update(id(child) for child, _ in branch.children)
    shorted = tuple(
        name for branch in state.dead if branch.a == branch.b for name in branch.parts()
    )
    if shorted:
        one = len(shorted) == 1
        steps.append(
            Step(
                f"Leave out what is shorted: {names(shorted)}",
                (
                    f"A path without resistance joins {'its' if one else 'their'} two ends. All "
                    f"the current goes that way and none through {'it' if one else 'them'}.",
                ),
                shorted,
            )
        )
    stranded = tuple(name for name in dead if name not in shorted)
    if stranded:
        steps.append(
            Step(
                "Leave out the dead ends",
                (
                    f"{names(stranded)}: current can go in but not come out, so there is none, "
                    "and no voltage across " + ("it." if len(stranded) == 1 else "them."),
                ),
                stranded,
            )
        )
    steps += [_combine_step(branch) for branch in state.made if id(branch) in needed]

    through: list[tuple[Branch, float]]
    if _is_one_loop(state.branches) and any(branch.name == MAIN for branch in state.branches):
        step, current, through = _loop_step(state.branches)
        steps.append(step)
        if len(state.branches) == 2 and all(
            branch.name == MAIN or branch.emf is None for branch in state.branches
        ):
            answers.equivalent = abs(snapshot.source.voltage / current)
        loose = [branch for branch, _ in through if branch.emf is None]
        if len(loose) > 1:
            steps.append(
                Step(
                    "Voltage across each part of the loop",
                    tuple(
                        f"V_{_sub(branch.name)} = {amps(current)} · {ohms(branch.resistance)} = "
                        f"{volts(current * branch.resistance)}"
                        for branch in loose
                    ),
                    tuple(name for branch in loose for name in branch.parts()),
                )
            )
    else:
        node = _node_steps(state.branches, joined.find(snapshot.source.node_b))
        if node is None:
            return None
        more, level = node
        steps += more
        through = [
            (branch, (level[branch.a] - level[branch.b]) / branch.resistance)
            for branch in state.branches
            if branch.emf is None
        ]
    waiting = [item for item in through if item[0].emf is None]
    while waiting:
        branch, current = waiting.pop(0)
        if branch.how == "part":
            answers.currents[branch.name] = current
            continue
        step, inside = _expand_step(branch, current)
        steps.append(step)
        waiting = inside + waiting
    return steps, answers


def _agrees(snapshot: CircuitSnapshot, answers: _Answers, final: SteadyState) -> bool:
    scale = max(
        [abs(final.source.current), *(abs(reading.current) for reading in final.parts.values())]
    )
    for part in snapshot.components:
        if isinstance(part, Resistor | Lamp):
            found = answers.currents.get(part.id)
            if found is None:
                return False
            if abs(found - final.parts[part.id].current) > 1e-6 * scale + 1e-12:
                return False
    return True


# ----- Capacitors and inductors ---------------------------------------------------------


def _seen_by(snapshot: CircuitSnapshot, part: Component) -> tuple[Step, float] | None:
    """The resistance a capacitor or inductor sees with every battery replaced by a wire.

    None when it sees no resistance (a wire) or no way round at all (a gap).
    """
    branches, joined = _final_branches(snapshot, gone=part.id, without_batteries=True)
    a, b = joined.find(part.node_a), joined.find(part.node_b)
    if a == b:
        return None
    linked = Networks()
    for branch in branches:
        linked.union(branch.a, branch.b)
    if linked.find(a) != linked.find(b):
        return None
    state = reduce_branches([branch for branch in branches if branch.a != branch.b], (a, b))
    across = [branch for branch in state.branches if {branch.a, branch.b} == {a, b}]
    intro = f"Look at the circuit from {part.id}'s two ends, with each battery replaced by a wire."
    if len(state.branches) == 1 and across:
        needed = {id(across[0])}
        for branch in reversed(state.made):
            if id(branch) in needed:
                needed.update(id(child) for child, _ in branch.children)
        lines = [intro]
        for branch in state.made:
            if id(branch) not in needed:
                continue
            sign = " + " if branch.how == "series" else " ∥ "
            lines.append(
                f"{branch.name} = {sign.join(child.name for child, _ in branch.children)}"
                f" = {ohms(branch.resistance)}"
            )
        lines.append(f"R_eq = {ohms(across[0].resistance)}")
        return Step(
            f"Resistance seen by {part.id}", tuple(lines), (part.id, *across[0].parts())
        ), across[0].resistance
    # Not reducible: drive 1 A through and read V.
    nodes = sorted({node for branch in state.branches for node in (branch.a, branch.b)} - {b})
    if a not in nodes:
        return None
    index = {node: row for row, node in enumerate(nodes)}
    matrix = np.zeros((len(nodes), len(nodes)))
    for branch in state.branches:
        for here, there in ((branch.a, branch.b), (branch.b, branch.a)):
            if here in index:
                matrix[index[here], index[here]] += 1.0 / branch.resistance
                if there in index:
                    matrix[index[here], index[there]] -= 1.0 / branch.resistance
    push = np.zeros(len(nodes))
    push[index[a]] = 1.0
    try:
        resistance = float(np.linalg.solve(matrix, push)[index[a]])
    except np.linalg.LinAlgError:
        return None
    lines = [
        intro,
        "It does not reduce by series and parallel. Pushing 1 A in at one end and out at the "
        f"other gives {volts(resistance)}, so R_eq = V / I = {ohms(resistance)}",
    ]
    ids = (part.id, *(name for branch in state.branches for name in branch.parts()))
    return Step(f"Resistance seen by {part.id}", tuple(lines), ids), resistance


def time_constant(snapshot: CircuitSnapshot) -> float | None:
    """τ of a circuit with one capacitor or inductor, or several that act as one."""
    snapshot, _ = combine_storage(snapshot)
    storage = [part for part in snapshot.components if isinstance(part, Capacitor | Inductor)]
    if len(storage) != 1:
        return None
    seen = _seen_by(snapshot, storage[0])
    if seen is None:
        return None
    part, resistance = storage[0], seen[1]
    if isinstance(part, Capacitor):
        return resistance * part.capacitance
    return part.inductance / resistance


def _seconds(value: float) -> str:
    return format_si(value, "s", zero_below=0.0)


def _plain(name: str) -> str:
    """A part's name inside a subscript, where "C_a" would show its underscore."""
    return name.replace("_", "")


def _matches_a_mode(snapshot: CircuitSnapshot, tau: float) -> bool:
    """Whether the matrix equations have this time constant too."""
    frequencies = natural_frequencies(assemble(snapshot, isolated=True))
    if frequencies.size == 0:
        return True  # Too fast beside everything else to be told apart from instant.
    return any(math.isclose(-value.real * tau, 1.0, rel_tol=1e-4) for value in frequencies)


def _combined_steps(made: tuple[Combined, ...]) -> list[Step]:
    """How several capacitors or inductors become one."""
    steps = []
    for item in made:
        capacitors = isinstance(item.whole, Capacitor)
        unit = "F" if capacitors else "H"
        ids = [part.id for part in item.parts]
        values = [format_si(part.value, unit) for part in item.parts]
        total = format_si(item.whole.value, unit)
        if (item.how == "parallel") == capacitors:
            rule = (
                f"{item.whole.id} = {' + '.join(ids)}",
                f"{item.whole.id} = {' + '.join(values)} = {total}",
            )
        else:
            rule = (
                f"1/{item.whole.id} = {' + '.join(f'1/{name}' for name in ids)}",
                f"1/{item.whole.id} = {' + '.join(f'1/{value}' for value in values)}"
                f", so {item.whole.id} = {total}",
            )
        why = {
            (True, "series"): "are in series: the same current charges each, so they hold the "
            "same charge and their voltages add.",
            (True, "parallel"): "join the same two points: they have the same voltage and their "
            "charges add.",
            (False, "series"): "are in series: the same current goes through each, so their "
            "voltages add.",
            (False, "parallel"): "join the same two points: they have the same voltage and "
            "their currents add.",
        }[capacitors, item.how]
        steps.append(
            Step(
                f"Combine {names(ids)} in {item.how}",
                (f"{names(ids)} {why}", *rule),
                tuple(ids),
            )
        )
    return steps


def _shared_steps(made: tuple[Combined, ...], final: SteadyState) -> list[Step]:
    """Back from the combined part to the voltage or current of each real one."""
    # The voltage across, and current through, every combination on the way.
    across = {name: abs(reading.voltage) for name, reading in final.parts.items()}
    through = {name: abs(reading.current) for name, reading in final.parts.items()}
    for item in made:
        volts_, amps_ = ([kept[part.id] for part in item.parts] for kept in (across, through))
        series = item.how == "series"
        across[item.whole.id] = sum(volts_) if series else volts_[0]
        through[item.whole.id] = amps_[0] if series else sum(amps_)
    steps = []
    for item in reversed(made):
        whole = item.whole
        ids = [part.id for part in item.parts]
        if isinstance(whole, Capacitor) and item.how == "series":
            charge = whole.capacitance * across[whole.id]
            lines = [
                "Each holds the same charge, so the smallest takes the largest voltage.",
                f"Q = {whole.id} · V = {format_si(whole.value, 'F')} · "
                f"{volts(across[whole.id])} = {format_si(charge, 'C')}",
                *(
                    f"V_{_plain(part.id)} = Q / {part.id} = {volts(charge / part.value)}"
                    for part in item.parts
                ),
            ]
        elif isinstance(whole, Inductor) and item.how == "parallel":
            total = through[whole.id]
            lines = [
                "Each has the same voltage, so the smallest takes the largest current.",
                *(
                    f"I_{_plain(part.id)} = {amps(total)} · {whole.id} / {part.id} = "
                    f"{amps(total * whole.value / part.value)}"
                    for part in item.parts
                ),
            ]
        else:
            continue  # The same voltage (or current) for each: nothing to share out.
        steps.append(Step(f"Go back into {names(ids)}", tuple(lines), tuple(ids)))
    return steps


def _real_parts(steps: list[Step], made: tuple[Combined, ...]) -> list[Step]:
    """Outline the parts on the canvas, not the combined ones that only exist on paper."""
    members = {item.whole.id: item.parts for item in made}

    def real(name: str) -> tuple[str, ...]:
        if name not in members:
            return (name,)
        return tuple(inner for part in members[name] for inner in real(part.id))

    return [
        replace(step, component_ids=tuple(x for name in step.component_ids for x in real(name)))
        for step in steps
    ]


def _one_storage(
    snapshot: CircuitSnapshot, part: Capacitor | Inductor, final: SteadyState
) -> tuple[list[Step], float] | None:
    seen = _seen_by(snapshot, part)
    tau = time_constant(snapshot)
    if seen is None or tau is None:
        return None
    step, resistance = seen
    end = final.parts[part.id]
    if isinstance(part, Capacitor):
        goal, start = volts(end.voltage), amps(end.voltage / resistance)
        constant = (
            f"τ = R_eq · C = {ohms(resistance)} · {format_si(part.capacitance, 'F')}"
            f" = {_seconds(tau)}"
        )
        rising, falling, unit = f"v_{_plain(part.id)}", f"i_{_plain(part.id)}", "V"
        beginning = f"{part.id} starts empty (0 V), like a wire, and ends at {goal}."
        level = abs(end.voltage)
    else:
        goal, start = amps(end.current), volts(end.current * resistance)
        constant = (
            f"τ = L / R_eq = {format_si(part.inductance, 'H')} / {ohms(resistance)}"
            f" = {_seconds(tau)}"
        )
        rising, falling, unit = f"i_{_plain(part.id)}", f"v_{_plain(part.id)}", "A"
        beginning = f"{part.id} starts with no current, like a gap, and ends at {goal}."
        level = abs(end.current)
    if level < 1e-12:
        return None
    points = "   ".join(
        f"{count}τ: {format_si(level * (1 - math.exp(-count)), unit)}" for count in (1, 2, 3, 5)
    )
    steps = [
        step,
        Step("Time constant", (constant,), (part.id,)),
        Step(
            "Formula for the change over time",
            (
                beginning,
                f"{rising}(t) = {goal} · (1 − e^(−t/{_seconds(tau)}))",
                f"{falling}(t) = {start} · e^(−t/{_seconds(tau)})",
                f"{rising} after {points}",
            ),
            (part.id,),
        ),
    ]
    return steps, tau


def _series_rlc(
    snapshot: CircuitSnapshot, capacitor: Capacitor, inductor: Inductor
) -> list[Step] | None:
    """One loop holding a battery, resistance, one inductor and one capacitor."""
    branches, joined = _final_branches(snapshot, gone=inductor.id)
    for part, name in ((capacitor, "C"), (inductor, "L")):
        branches.append(Branch(name, joined.find(part.node_a), joined.find(part.node_b), emf=0.0))
    state = reduce_branches(branches)
    if not _is_one_loop(state.branches) or {"C", "L", MAIN} - {
        branch.name for branch in state.branches
    }:
        return None
    resistance = sum(branch.resistance for branch in state.branches if branch.emf is None)
    if resistance <= 0.0:
        return None
    final = steady_state(snapshot)
    if final is None:
        return None
    total = abs(final.parts[capacitor.id].voltage)
    damping = resistance / (2.0 * inductor.inductance)
    natural = 1.0 / math.sqrt(inductor.inductance * capacitor.capacitance)
    ids = tuple(
        name for branch in state.branches for name in branch.parts() if name not in ("C", "L")
    )
    steps = [
        Step(
            "Damping and natural frequency",
            (
                f"{capacitor.id}, {inductor.id} and R = {ohms(resistance)} form one series loop.",
                f"α = R / 2L = {_rate(damping)}",
                f"ω₀ = 1 / √(L·C) = {_rate(natural)}",
            ),
            (capacitor.id, inductor.id, *ids),
        )
    ]
    voltage, name = volts(total), f"v_{_plain(capacitor.id)}"
    if math.isclose(damping, natural, rel_tol=1e-6):
        lines = [
            "α = ω₀: critically damped. It settles as fast as it can without overshooting.",
            f"{name}(t) = {voltage} · (1 − (1 + αt) · e^(−αt)),  α = {_rate(damping)}",
        ]
    elif damping > natural:
        root = math.sqrt(damping**2 - natural**2)
        slow, fast = natural**2 / (damping + root), damping + root
        lines = [
            "α > ω₀: overdamped. It creeps to its final value without ringing.",
            f"s₁ = α − √(α² − ω₀²) = {_rate(slow)},  s₂ = α + √(α² − ω₀²) = {_rate(fast)}",
            f"{name}(t) = {voltage} · (1 − (s₂·e^(−s₁t) − s₁·e^(−s₂t)) / (s₂ − s₁))",
        ]
    else:
        ringing = math.sqrt(natural**2 - damping**2)
        peak = total * (1.0 + math.exp(-damping * math.pi / ringing))
        lines = [
            "α < ω₀: underdamped, so it rings.",
            f"ω_d = √(ω₀² − α²) = {_rate(ringing)}, one swing takes "
            f"{_seconds(2 * math.pi / ringing)}",
            f"{name}(t) = {voltage} · (1 − e^(−αt)·(cos ω_d·t + (α/ω_d)·sin ω_d·t))",
            f"First and highest peak: {volts(peak)} at t = π/ω_d = {_seconds(math.pi / ringing)}",
        ]
    steps.append(Step("How it settles", tuple(lines), (capacitor.id, inductor.id)))
    return steps


def _rate(value: float) -> str:
    return f"{float(f'{value:.4g}'):,g} s⁻¹"


# ----- All together ---------------------------------------------------------------------


def _rows(snapshot: CircuitSnapshot, final: SteadyState) -> tuple[PartRow, ...]:
    def row(name: str, value: str, reading: Reading, part: Component | None) -> PartRow:
        return PartRow(
            name,
            value,
            "" if isinstance(part, Ammeter) else format_si(reading.voltage, "V", zero_below=1e-9),
            "" if isinstance(part, Voltmeter) else format_si(reading.current, "A"),
            "" if isinstance(part, Ammeter | Voltmeter | Switch) else format_si(reading.power, "W"),
        )

    return (
        row(MAIN, format_si(snapshot.source.voltage, "V"), final.source, None),
        *(
            row(
                part.id,
                format_component_value(part.kind.value, part.value, flip_time(part)),
                final.parts[part.id],
                part,
            )
            for part in snapshot.components
        ),
    )


def _power_check(snapshot: CircuitSnapshot, final: SteadyState) -> Step | None:
    given = final.source.power
    used = 0.0
    for part in snapshot.components:
        if isinstance(part, Battery):
            given += final.parts[part.id].power
        elif isinstance(part, Resistor | Lamp):
            used += final.parts[part.id].power
    if used < 1e-12:
        return None
    batteries = any(isinstance(part, Battery) for part in snapshot.components)
    return Step(
        "Check: power given = power used",
        (
            f"{'Batteries give' if batteries else 'Battery gives'}: P = V · I = "
            f"{format_si(given, 'W')}",
            f"Resistors and lamps use: P = V · I, added up = {format_si(used, 'W')} ✓",
        ),
    )


def solve_by_hand(snapshot: CircuitSnapshot) -> WorkedSolution | None:
    """The worked solution of a complete circuit, or None when there is no sound one."""
    if validate(snapshot):
        return None
    stages = phases(snapshot)
    if len(stages) > 1:
        return _solve_in_parts(snapshot, stages)
    final = steady_state(snapshot)
    if final is None:
        return None
    worked = _final_steps(snapshot)
    if worked is None:
        return None
    steps, answers = worked
    if not _agrees(snapshot, answers, final):
        return None
    check = _power_check(snapshot, final)
    if check is not None:
        steps.append(check)

    storage = [part for part in snapshot.components if isinstance(part, Capacitor | Inductor)]
    tau = None
    if storage:
        gap_or_wire = [
            f"{part.id} ends with "
            + (
                f"{volts(final.parts[part.id].voltage)} across it."
                if isinstance(part, Capacitor)
                else f"{amps(final.parts[part.id].current)} through it."
            )
            for part in storage
        ]
        steps.append(
            Step(
                "Where the energy-storing parts end up",
                tuple(gap_or_wire),
                tuple(part.id for part in storage),
            )
        )
    simpler, made = combine_storage(snapshot) if storage else (snapshot, ())
    left = [part for part in simpler.components if isinstance(part, Capacitor | Inductor)]
    settled = steady_state(simpler) if made else final
    more: list[Step] = []
    if len(left) == 1 and settled is not None:
        extra = _one_storage(simpler, left[0], settled)
        if extra is not None and _matches_a_mode(snapshot, extra[1]):
            more, tau = extra
    elif len(left) == 2:
        capacitors = [part for part in left if isinstance(part, Capacitor)]
        inductors = [part for part in left if isinstance(part, Inductor)]
        if capacitors and inductors:
            more = _series_rlc(simpler, capacitors[0], inductors[0]) or []
    if more:
        steps += _real_parts([*_combined_steps(made), *more, *_shared_steps(made, final)], made)
    return WorkedSolution(
        tuple(steps), _rows(snapshot, final), answers.equivalent, tau, not storage
    )


# ----- A switch that flips part-way through ---------------------------------------------


def _span_title(number: int, stages: tuple[Phase, ...]) -> str:
    stage = stages[number]
    if number == 0:
        when = f"until {_seconds(stages[1].start)}"
    elif number + 1 < len(stages):
        when = f"from {_seconds(stage.start)} to {_seconds(stages[number + 1].start)}"
    else:
        when = f"from {_seconds(stage.start)} on"
    timed = {name for later in stages for name in later.flipped}
    switches = ", ".join(
        f"{part.id} {'closed' if part.closed else 'open'}"
        for part in stage.snapshot.components
        if isinstance(part, Switch) and part.id in timed
    )
    return f"Part {number + 1}: {when}, {switches}"


@dataclass(frozen=True, slots=True)
class _Course:
    """How a stored voltage or current moves during one part of the run."""

    steps: list[Step]
    #: Its value a given time after that part began.
    after: Callable[[float], float]


def _course(
    circuit: CircuitSnapshot, part: Capacitor | Inductor, start: float, end: float, first: bool
) -> _Course | None:
    """From its value at the start of this part of the run towards its final value."""
    capacitor = isinstance(part, Capacitor)
    unit, other_unit = ("V", "A") if capacitor else ("A", "V")
    symbol, other = ("v", "i") if capacitor else ("i", "v")
    symbol, other = f"{symbol}_{part.id}", f"{other}_{part.id}"
    scale = max(abs(start), abs(end), 1e-12)
    if abs(start - end) <= 1e-6 * scale:
        lines: tuple[str, ...] = (
            f"It is already where it is heading, so {symbol} stays at {signed(end, unit)}.",
        )
        return _Course([Step(f"{part.id} does not change", lines, (part.id,))], lambda _t: end)
    seen = _seen_by(circuit, part)
    if seen is None:
        # No resistance in the way (or nothing to carry an inductor's current): at once.
        reason = (
            "Nothing but wires and batteries joins its ends, so it takes its final voltage at once."
            if capacitor
            else "Nothing is left to carry its current, so it stops at once. (With a real "
            "inductor the switch would spark.)"
        )
        lines = (reason, f"{symbol} = {signed(end, unit)}")
        return _Course([Step(f"{part.id} changes at once", lines, (part.id,))], lambda _t: end)
    step, resistance = seen
    if isinstance(part, Capacitor):
        tau = resistance * part.capacitance
        constant = f"τ = R_eq · C = {ohms(resistance)} · {format_si(part.capacitance, 'F')}"
        opposite = (end - start) / resistance
    else:
        tau = part.inductance / resistance
        constant = f"τ = L / R_eq = {format_si(part.inductance, 'H')} / {ohms(resistance)}"
        opposite = (end - start) * resistance
    if not _matches_a_mode(circuit, tau):
        return None
    clock = "t" if first else "t′"
    fading = f"e^(−{clock}/{_seconds(tau)})"
    if abs(start) <= 1e-9 * scale:
        curve = f"{signed(end, unit)} · (1 − {fading})"
    elif abs(end) <= 1e-9 * scale:
        curve = f"{signed(start, unit)} · {fading}"
    else:
        sign = "+" if start > end else "−"
        curve = f"{signed(end, unit)} {sign} {signed(abs(start - end), unit)} · {fading}"
    lines = (
        ("" if first else "A capacitor's voltage" if capacitor else "An inductor's current")
        + ("" if first else " cannot jump, so ")
        + f"{part.id} goes from {signed(start, unit)} towards {signed(end, unit)}.",
        *(() if first else ("t′ is the time since the switch flipped.",)),
        f"{symbol}({clock}) = {curve}",
        f"{other}({clock}) = {signed(opposite, other_unit)} · {fading}",
    )
    return _Course(
        [
            step,
            Step("Time constant", (f"{constant} = {_seconds(tau)}",), (part.id,)),
            Step("Formula for the change over time", lines, (part.id,)),
        ],
        lambda elapsed: end + (start - end) * math.exp(-elapsed / tau),
    )


def _solve_in_parts(snapshot: CircuitSnapshot, stages: tuple[Phase, ...]) -> WorkedSolution | None:
    """One solution after another, each starting from what the last one left stored."""
    storage = [part for part in snapshot.components if isinstance(part, Capacitor | Inductor)]
    if len(storage) > 1:
        return None
    part = storage[0] if storage else None
    held = 0.0
    steps: list[Step] = []
    final: SteadyState | None = None
    for number, stage in enumerate(stages):
        circuit = stage.snapshot
        stored = {part.id: held} if part is not None else {}
        final = steady_state(circuit, stored=stored if number else None)
        worked = _final_steps(circuit)
        if final is None or worked is None or not _agrees(circuit, worked[1], final):
            return None
        if part is None:
            opening = "Nothing here stores energy, so it all settles at once."
        elif isinstance(part, Capacitor):
            opening = (
                f"{part.id} has {signed(held, 'V')} across it."
                if number
                else f"{part.id} starts empty (0 V)."
            )
        else:
            opening = (
                f"{part.id} carries {signed(held, 'A')}."
                if number
                else f"{part.id} starts with no current."
            )
        heading = f"{stage.cause}. {opening}" if stage.flipped else opening
        steps.append(Step(_span_title(number, stages), (heading,), stage.flipped))
        for step in worked[0]:
            towards = step.title.startswith("Final values")
            steps.append(replace(step, title="Where it is heading") if towards else step)
        check = _power_check(circuit, final)
        if check is not None:
            steps.append(check)
        if part is None:
            continue
        reading = final.parts[part.id]
        end = reading.voltage if isinstance(part, Capacitor) else reading.current
        course = _course(circuit, part, held, end, first=number == 0)
        if course is None:
            return None
        steps += course.steps
        if number + 1 < len(stages):
            elapsed = stages[number + 1].start - stage.start
            held = course.after(elapsed)
            symbol, unit = ("v", "V") if isinstance(part, Capacitor) else ("i", "A")
            steps.append(
                Step(
                    f"What {part.id} has reached at {_seconds(stages[number + 1].start)}",
                    (
                        f"Put {_seconds(elapsed)} into the formula: "
                        f"{symbol}_{part.id} = {signed(held, unit)}",
                    ),
                    (part.id,),
                )
            )
    assert final is not None
    return WorkedSolution(tuple(steps), _rows(snapshot, final), None, None, False)
