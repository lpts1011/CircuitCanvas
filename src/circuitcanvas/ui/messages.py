"""Plain-language explanations of why a circuit cannot be solved (no Qt dependency)."""

from __future__ import annotations

from dataclasses import dataclass, replace

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.domain.components import Switch
from circuitcanvas.domain.phases import flip_times, phases
from circuitcanvas.solver.validation import Diagnostic, blocking_parts, bypassing_ammeters


@dataclass(frozen=True, slots=True)
class Problem:
    #: "info" for the normal empty starting state, "problem" for something to fix.
    kind: str
    text: str
    #: Components to outline on the canvas.
    component_ids: tuple[str, ...] = ()
    #: False when the canvas already explains it (the "Start here" card).
    show_on_canvas: bool = True


def _names(ids: tuple[str, ...]) -> str:
    if len(ids) <= 1:
        return "".join(ids)
    return ", ".join(ids[:-1]) + " and " + ids[-1]


def describe(diagnostic: Diagnostic, *, has_components: bool) -> Problem:
    """Turn a solver diagnostic into a sentence that says what to do next."""
    problem = _describe(diagnostic, has_components=has_components)
    if not diagnostic.after:
        return problem
    return replace(problem, text=f"Once {diagnostic.after}: {problem.text}")


def _describe(diagnostic: Diagnostic, *, has_components: bool) -> Problem:
    ids = tuple(item for item in diagnostic.component_ids if item != "V1")
    code = diagnostic.code
    if code == "source-short" and not has_components:
        return Problem(
            "info",
            "Add a component to the loop to complete the circuit: "
            "click Resistor on the left to start.",
            show_on_canvas=False,
        )
    if code == "source-short":
        return Problem(
            "problem",
            "A bare wire joins the battery's + and − ends, which is a short circuit. "
            "Delete that wire, or drop a component onto it.",
        )
    if code == "dangling-terminal":
        verb = "has an end that isn't" if len(ids) == 1 else "have ends that aren't"
        pronoun = "it" if len(ids) == 1 else "them"
        return Problem(
            "problem",
            f"{_names(ids)} {verb} connected. Drag {pronoun} onto a wire to "
            f"put {pronoun} in the circuit, or drag from an orange dot to another dot.",
            ids,
        )
    if code == "dangling-wire":
        return Problem(
            "problem",
            "A wire ends in empty space. Drag its orange end onto a dot or a wire to "
            "connect it, or select the wire and press Delete.",
        )
    if code == "open-circuit":
        return Problem(
            "problem",
            "The circuit isn't closed: no path through the components leads from the "
            "battery's + end back to its − end.",
            ids,
        )
    if code == "battery-short":
        return Problem(
            "problem",
            f"A wire joins both ends of {_names(ids)}, which is a short circuit. Delete that wire.",
            ids,
        )
    if code == "source-loop":
        return Problem(
            "problem", _describe_source_loop(diagnostic.component_ids, bool(diagnostic.after)), ids
        )
    if code == "floating-subcircuit":
        verb = "isn't" if len(ids) == 1 else "aren't"
        return Problem(
            "problem",
            f"{_names(ids)} {verb} connected to the battery, so nothing flows through "
            f"{'it' if len(ids) == 1 else 'them'}.",
            ids,
        )
    return Problem("problem", diagnostic.message, ids)


def describe_bypassed(component_ids: tuple[str, ...]) -> str:
    """Explain why a solved circuit shows zero for components shorted out by a wire."""
    if len(component_ids) == 1:
        name = component_ids[0]
        return (
            f"{name} is bypassed: a wire joins both of its ends, so no current flows "
            f"through it. Delete that wire to put {name} back in the circuit."
        )
    return (
        f"{_names(component_ids)} are bypassed: a wire joins both ends of each, so no "
        "current flows through them. Delete those wires to put them back in the circuit."
    )


def _describe_source_loop(component_ids: tuple[str, ...], timed: bool) -> str:
    """Explain a loop of batteries, ammeters and closed switches with nothing else in it."""
    ammeters = tuple(item for item in component_ids if item.startswith("A"))
    switches = tuple(item for item in component_ids if item.startswith("S"))
    batteries = tuple(item for item in component_ids if item == "V1" or item.startswith("B"))
    if batteries and ammeters:
        return (
            f"{_names(ammeters)} {'is' if len(ammeters) == 1 else 'are'} connected straight "
            "across a battery. An ammeter has no resistance, so this is a short circuit. "
            "Move it into the path of the current, in series with a part."
        )
    if batteries and switches:
        return (
            f"Closing {_names(switches)} joins a battery's ends with nothing in between: "
            "a short circuit. "
            + ("Put" if timed else "Open the switch, or put")
            + " a part in series with it."
        )
    if len(batteries) > 1:
        return (
            f"{_names(batteries)} are connected side by side with nothing between them, "
            "so the ideal batteries fight each other. Put a resistor or lamp between them."
        )
    return (
        f"{_names(component_ids)} form a loop with no resistance in it around a battery: "
        "a short circuit. Remove one of them, or add a part to the loop."
    )


def describe_blocked(component_ids: tuple[str, ...], open_switches: tuple[str, ...]) -> str:
    """Explain why no current flows: a voltmeter in series, or an open switch."""
    voltmeters = tuple(item for item in component_ids if item.startswith("VM"))
    if voltmeters and not any(item in open_switches for item in component_ids):
        return (
            f"No current flows: {_names(voltmeters)} {'is' if len(voltmeters) == 1 else 'are'} "
            "in series. A voltmeter lets no current through, so connect it across a part "
            "(in parallel) instead."
        )
    shown = tuple(item for item in component_ids if item in open_switches) or open_switches
    return (
        f"{_names(shown)} {'is' if len(shown) == 1 else 'are'} open, so no current flows "
        "around the loop. Double-click a switch to close it."
    )


def describe_open_switches(open_switches: tuple[str, ...]) -> str:
    """Name open switches that only cut off a branch, not the whole loop."""
    one = len(open_switches) == 1
    verb, pronoun = ("is", "it") if one else ("are", "them")
    return f"{_names(open_switches)} {verb} open: no current flows through {pronoun}."


def describe_bypassing_ammeters(ammeters: tuple[str, ...], shorted: tuple[str, ...]) -> str:
    """Explain an ammeter connected across a part, the way a voltmeter would go."""
    one = len(ammeters) == 1
    return (
        f"{_names(ammeters)} {'is' if one else 'are'} connected across {_names(shorted)}. "
        f"An ammeter has no resistance, so the current goes through {'it' if one else 'them'} "
        f"instead and {_names(shorted)} {'gets' if len(shorted) == 1 else 'get'} none. "
        "Connect an ammeter in series, in the path of the current."
    )


def describe_zero_readings(snapshot: CircuitSnapshot) -> str:
    """Why parts of a solved circuit read zero, or "" when nothing needs explaining."""
    notes = []
    timed = bool(flip_times(snapshot))
    snapshot = phases(snapshot)[0].snapshot
    ammeters, shorted = bypassing_ammeters(snapshot)
    if ammeters:
        notes.append(describe_bypassing_ammeters(ammeters, shorted))
    bypassed = tuple(part.id for part in snapshot.components if part.node_a == part.node_b)
    if bypassed:
        notes.append(describe_bypassed(bypassed))
    if timed:
        return " ".join(notes)  # What its switches do changes during the run.
    open_switches = tuple(
        part.id for part in snapshot.components if isinstance(part, Switch) and not part.closed
    )
    blockers = blocking_parts(snapshot)
    if blockers:
        notes.append(describe_blocked(blockers, open_switches))
    elif open_switches:
        notes.append(describe_open_switches(open_switches))
    return " ".join(notes)
