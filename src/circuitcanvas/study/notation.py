"""Type a circuit instead of drawing it: ``12 V: 100 + (200 || 300)``.

``+`` puts parts in series, ``||`` in parallel (and binds tighter, like × over +),
and brackets group. A part is a value with its unit (``4.7k``, ``10uF``, ``22mH``),
a word (``lamp 12``, ``battery 6V``, ``switch open``, ``switch opens 50ms``,
``ammeter``, ``voltmeter``) or
a name and value (``R1 = 100``). The circuit is laid out tidily by itself, and a
drawn circuit made of series and parallel parts can be written back as text.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, replace

from circuitcanvas.commands.circuit_commands import KIND_PREFIX
from circuitcanvas.domain.circuit import Circuit, CircuitSnapshot, SimulationSettings
from circuitcanvas.domain.components import Component, ComponentKind, Switch, make_component
from circuitcanvas.domain.layout import (
    BATTERY_HALF_LENGTH,
    BATTERY_POSITION,
    COMPONENT_HALF_LENGTH,
)
from circuitcanvas.domain.wiring import EndpointRef, Junction, JunctionRef, Point, TerminalRef, Wire
from circuitcanvas.formatting import format_si, parse_quantity

MAX_PARTS = 60


class NotationError(ValueError):
    """The text is not a circuit; the message says what to change."""


@dataclass(frozen=True, slots=True)
class Part:
    kind: ComponentKind
    value: float
    name: str | None = None
    #: A battery whose + end faces back towards the start, so it works against the main one.
    reversed: bool = False
    #: When a switch changes over, for one that does.
    flips_at: float | None = None


@dataclass(frozen=True, slots=True)
class Group:
    how: str  # "series" or "parallel"
    items: tuple[Tree, ...]


type Tree = Part | Group


@dataclass(frozen=True, slots=True)
class TypedCircuit:
    #: None when the text named no battery voltage.
    voltage: float | None
    tree: Tree


# ----- Reading --------------------------------------------------------------------------

#: Kind, unit and allowed values (the same limits as the value field in the window).
_UNITS = {
    ComponentKind.RESISTOR: ("Ω", 1e-3, 1e9),
    ComponentKind.LAMP: ("Ω", 1e-3, 1e6),
    ComponentKind.CAPACITOR: ("F", 1e-15, 10.0),
    ComponentKind.INDUCTOR: ("H", 1e-9, 1e3),
    ComponentKind.BATTERY: ("V", 1e-3, 1e3),
}
_WORDS = {
    "resistor": ComponentKind.RESISTOR,
    "lamp": ComponentKind.LAMP,
    "bulb": ComponentKind.LAMP,
    "capacitor": ComponentKind.CAPACITOR,
    "inductor": ComponentKind.INDUCTOR,
    "battery": ComponentKind.BATTERY,
    "ammeter": ComponentKind.AMMETER,
    "voltmeter": ComponentKind.VOLTMETER,
    "switch": ComponentKind.SWITCH,
}
#: The main battery's name, which may go before its voltage: ``V1 = 12 V: …``.
_MAIN_NAME = re.compile(r"\s*(?:V1\b\s*=?)?", re.IGNORECASE)
#: The battery's voltage without a colon after it: ``12V 100 + 200``, ``12 V, 100``.
#: "12V + 100" is not one: that battery is a part in the loop.
_BARE_HEAD = re.compile(
    r"\s*(?:V1\b\s*=?\s*)?([\d.,]+\s*[mkμuµ]?(?:volts?|V))(?:\s*[,;]\s*|\s+|(?=\())(?=[\w.(])(.*)",
    re.IGNORECASE | re.DOTALL,
)
#: What a value's unit says it is. Ω, or no unit at all, is a resistor.
_UNIT_WORDS = (
    (re.compile(r"(?:F|farads?)$", re.IGNORECASE), ComponentKind.CAPACITOR),
    (re.compile(r"(?:H|henr(?:y|ys|ies))$", re.IGNORECASE), ComponentKind.INDUCTOR),
    (re.compile(r"(?:V|volts?)$", re.IGNORECASE), ComponentKind.BATTERY),
)
_FLIP = re.compile(r"(open|close)s\s*(?:at\b|after\b)?\s*(.*)", re.IGNORECASE | re.DOTALL)
#: Longest and shortest time a switch may wait, the same as for the time span.
FLIP_LIMITS = (1e-9, 1e5)
_PREFIX_KINDS = {prefix.upper(): kind for kind, prefix in KIND_PREFIX.items()}
_TOKEN = re.compile(r"\s*(\|\||//|∥|[()+]|(?:[^()+|/∥]|(?<=[eE])\+)+)")
_NAMED = re.compile(r"([A-Za-z]+)(\d*)\s*(?:=\s*(.*))?", re.DOTALL)
_WORD = re.compile(r"([A-Za-z]+)\b\s*=?\s*(.*)", re.DOTALL)


def _value(text: str, kind: ComponentKind) -> float:
    unit, low, high = _UNITS[kind]
    try:
        value = parse_quantity(text, unit).value
    except ValueError:
        example = {"Ω": "4.7k", "F": "10uF", "H": "22mH", "V": "6V"}[unit]
        raise NotationError(
            f"“{text.strip() or '(nothing)'}” is not a value for a {kind.value}. "
            f"Write it like {example}."
        ) from None
    if not low <= value <= high:
        raise NotationError(
            f"{format_si(value, unit)} is out of range for a {kind.value}: use "
            f"{format_si(low, unit)} to {format_si(high, unit)}."
        )
    return value


def _flip_moment(text: str) -> float:
    low, high = FLIP_LIMITS
    try:
        moment = parse_quantity(text, "s").value
    except ValueError:
        raise NotationError(
            f"“{text.strip() or '(nothing)'}” is not a time. Write it like “switch opens 50ms”."
        ) from None
    if not low <= moment <= high:
        raise NotationError(
            f"A switch can wait between {format_si(low, 's')} and {format_si(high, 's')}."
        )
    return moment


def _part_of_kind(kind: ComponentKind, text: str, name: str | None) -> Part:
    text = text.strip()
    if kind in (ComponentKind.AMMETER, ComponentKind.VOLTMETER):
        if text:
            raise NotationError(f"Write just “{kind.value}”: it has no value of its own.")
        return Part(kind, 0.0, name)
    if kind is ComponentKind.SWITCH:
        flip = _FLIP.fullmatch(text)
        if flip is not None:
            closed = flip[1].lower() == "open"  # It has to be closed to open.
            return Part(kind, float(closed), name, flips_at=_flip_moment(flip[2]))
        state = text.lower()
        if state not in ("", "open", "closed"):
            raise NotationError(
                "Write a switch as “switch open” or “switch closed”, or with the time it "
                "changes, as “switch opens 50ms”."
            )
        return Part(kind, 0.0 if state == "open" else 1.0, name)
    if kind is ComponentKind.BATTERY and text[:1] in ("-", "−"):
        return Part(kind, _value(text[1:], kind), name, reversed=True)
    return Part(kind, _value(text, kind), name)


def _read_part(text: str) -> Part:
    text = text.strip()
    word = _WORD.fullmatch(text)
    if word is not None and word[1].lower() in _WORDS:
        return _part_of_kind(_WORDS[word[1].lower()], word[2], None)
    named = _NAMED.fullmatch(text)
    if named is not None:
        prefix, number, value = named[1].upper(), named[2], named[3]
        kind = _PREFIX_KINDS.get(prefix)
        meter = kind in (ComponentKind.AMMETER, ComponentKind.VOLTMETER, ComponentKind.SWITCH)
        if kind is not None and (value is not None or meter):
            name = f"{prefix}{int(number)}" if number else None
            return _part_of_kind(kind, value or "", name)
        if kind is not None:
            raise NotationError(f"“{text}” needs a value, such as {text} = 100.")
        if value is not None:
            raise NotationError(
                f"“{named[1]}{number}” is not a part name. Start it with R, C, L, LP (lamp), "
                "B (battery), A (ammeter), VM (voltmeter) or S (switch)."
            )
    # A bare value: its unit says what it is, and no unit means ohms.
    if re.fullmatch(r"[\d.,]+\s*[pnuμµ]", text):
        raise NotationError(
            f"“{text}” needs its unit: {text}F for a capacitor, {text}H for an inductor."
        )
    kind = next((kind for unit, kind in _UNIT_WORDS if unit.search(text)), ComponentKind.RESISTOR)
    return _part_of_kind(kind, text, None)


def parse_circuit(text: str) -> TypedCircuit:
    """Read a typed circuit. Raises NotationError with a message for the person typing."""
    voltage = None
    head, colon, rest = text.partition(":")
    if colon:
        voltage = _value(_MAIN_NAME.sub("", head, count=1), ComponentKind.BATTERY)
        text = rest
    elif (bare := _BARE_HEAD.fullmatch(text)) is not None:
        voltage, text = _value(bare[1], ComponentKind.BATTERY), bare[2]
    tokens = []
    position = 0
    while text[position:].strip():
        match = _TOKEN.match(text, position)
        if match is None:
            raise NotationError("Use || for parallel, + for series, and brackets to group.")
        if match[1].strip():
            tokens.append(match[1].strip())
        position = match.end()
    if not tokens:
        raise NotationError("Type a circuit, such as 12 V: 100 + (200 || 300).")
    reader = _Reader(tokens)
    tree = reader.series()
    if reader.here is not None:
        raise NotationError(
            "There is a “)” with no “(” before it."
            if reader.here == ")"
            else f"Put + or || before “{reader.here}”."
        )
    parts = list(leaves(tree))
    if len(parts) > MAX_PARTS:
        raise NotationError(f"That is {len(parts)} parts; the most is {MAX_PARTS}.")
    given = [part.name for part in parts if part.name]
    twice = sorted({name for name in given if given.count(name) > 1})
    if twice:
        raise NotationError(f"{twice[0]} is used twice. Give each part its own name.")
    return TypedCircuit(voltage, tree)


class _Reader:
    _PARALLEL = ("||", "//", "∥")

    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.position = 0
        self.depth = 0

    @property
    def here(self) -> str | None:
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def series(self) -> Tree:
        items = [self.parallel()]
        while self.here == "+":
            self.position += 1
            items.append(self.parallel())
        return _group("series", items)

    def parallel(self) -> Tree:
        items = [self.atom()]
        while self.here in self._PARALLEL:
            self.position += 1
            items.append(self.atom())
        return _group("parallel", items)

    def atom(self) -> Tree:
        token = self.here
        if token is None:
            raise NotationError("Something is missing at the end: a part goes after + or ||.")
        if token == "(":
            self.depth += 1
            if self.depth > 20:
                raise NotationError("That has too many brackets inside one another.")
            self.position += 1
            tree = self.series()
            if self.here != ")":
                raise NotationError("A “(” is never closed: add a “)”.")
            self.position += 1
            self.depth -= 1
            return tree
        if token in (")", "+", *self._PARALLEL):
            raise NotationError(f"A part is missing before “{token}”.")
        self.position += 1
        return _read_part(token)


def _group(how: str, items: list[Tree]) -> Tree:
    """Flatten (a + (b + c)) into one series of three, and likewise for parallel."""
    flat: list[Tree] = []
    for item in items:
        flat.extend(item.items if isinstance(item, Group) and item.how == how else (item,))
    return flat[0] if len(flat) == 1 else Group(how, tuple(flat))


def leaves(tree: Tree) -> list[Part]:
    if isinstance(tree, Part):
        return [tree]
    return [part for item in tree.items for part in leaves(item)]


# ----- Drawing --------------------------------------------------------------------------

_GAP = 60.0
_BUS = 36.0
_LEVEL = 140.0
_MARGIN = 100.0
_TOP = BATTERY_POSITION[1] - BATTERY_HALF_LENGTH
_BOTTOM = BATTERY_POSITION[1] + BATTERY_HALF_LENGTH
#: A row wider than this is split between the top and bottom of the loop.
_WIDE = 620.0


def _width(tree: Tree) -> float:
    if isinstance(tree, Part):
        return 2 * COMPONENT_HALF_LENGTH
    widths = [_width(item) for item in tree.items]
    if tree.how == "series":
        return sum(widths) + _GAP * (len(widths) - 1)
    return max(widths) + 2 * _BUS


def _levels(tree: Tree) -> int:
    if isinstance(tree, Part):
        return 1
    levels = [_levels(item) for item in tree.items]
    return max(levels) if tree.how == "series" else sum(levels)


class _Builder:
    def __init__(self, voltage: float, settings: SimulationSettings) -> None:
        self.circuit = Circuit.new(voltage)
        self.circuit.settings = settings
        self.circuit.open_edge = None

    def wire(self, start: EndpointRef, end: EndpointRef, route: tuple[Point, ...] = ()) -> None:
        wire_id = self.circuit.next_wire_id()
        self.circuit.wires[wire_id] = Wire(wire_id, start, end, route)

    def junction(self, position: Point) -> JunctionRef:
        junction_id = self.circuit.next_junction_id()
        self.circuit.junctions[junction_id] = Junction(junction_id, position)
        return JunctionRef(junction_id)

    def place(self, tree: Tree, x: float, y: float, way: int) -> tuple[EndpointRef, EndpointRef]:
        """Draw from ``x`` onwards; ``way`` is +1 along the top, −1 back along the bottom.

        Parallel branches stack away from the middle of the loop. Returns the two ends.
        """
        if isinstance(tree, Part):
            return self._place_part(tree, x, y, way)
        if tree.how == "series":
            first = last = None
            for item in tree.items:
                start, end = self.place(item, x, y, way)
                if last is not None:
                    self.wire(last, start)
                first, last = first or start, end
                x += way * (_width(item) + _GAP)
            assert first is not None and last is not None
            return first, last
        width = _width(tree)
        near = self.junction((x, y))
        far = self.junction((x + way * width, y))
        left, right = near, far
        level = 0
        for number, item in enumerate(tree.items):
            row = y - way * _LEVEL * level
            inset = (width - _width(item)) / 2.0
            start, end = self.place(item, x + way * inset, row, way)
            corner, opposite = (x, row), (x + way * width, row)
            if number == 0:
                self.wire(left, start)
                self.wire(end, right)
            elif number < len(tree.items) - 1:
                # A junction on each side at this height, for the branches beyond.
                here, there = self.junction(corner), self.junction(opposite)
                self.wire(left, here)
                self.wire(here, start)
                self.wire(end, there)
                self.wire(there, right)
                left, right = here, there
            else:
                self.wire(left, start, (corner,))
                self.wire(end, right, (opposite,))
            level += _levels(item)
        return near, far

    def _place_part(
        self, part: Part, x: float, y: float, way: int
    ) -> tuple[EndpointRef, EndpointRef]:
        circuit = self.circuit
        name = part.name
        assert name is not None
        component = make_component(
            part.kind, name, f"loose_{name}_a", f"loose_{name}_b", part.value
        )
        if isinstance(component, Switch):
            component = replace(component, flips_at=part.flips_at)
        circuit.add_component(component)
        circuit.positions[name] = (x + way * COMPONENT_HALF_LENGTH, y)
        # A battery goes in with its + end (a) facing onwards, so it helps the main one.
        backwards = part.kind is ComponentKind.BATTERY and not part.reversed
        circuit.rotations[name] = ((0 if way == 1 else 180) + (180 if backwards else 0)) % 360
        a, b = TerminalRef(name, "a"), TerminalRef(name, "b")
        return (b, a) if backwards else (a, b)


def _named(tree: Tree) -> Tree:
    """Give every unnamed part the next free name: R1, R2, C1, …"""
    taken = {part.name for part in leaves(tree) if part.name}
    counts: dict[str, int] = defaultdict(int)

    def name(item: Tree) -> Tree:
        if isinstance(item, Group):
            return Group(item.how, tuple(name(child) for child in item.items))
        if item.name:
            return item
        prefix = KIND_PREFIX[item.kind]
        while True:
            counts[prefix] += 1
            candidate = f"{prefix}{counts[prefix]}"
            if candidate not in taken:
                return replace(item, name=candidate)

    return name(tree)


def _split(tree: Tree) -> tuple[Tree, Tree | None]:
    """The parts along the top, and those that go back along the bottom."""
    if isinstance(tree, Part) or tree.how == "parallel" or _width(tree) <= _WIDE:
        return tree, None
    items = list(tree.items)

    def longest(cut: int) -> float:
        return max(_width(_group("series", items[:cut])), _width(_group("series", items[cut:])))

    best = min(range(1, len(items)), key=lambda cut: (longest(cut), -cut))
    return _group("series", items[:best]), _group("series", items[best:])


def build_circuit(typed: TypedCircuit, voltage: float, settings: SimulationSettings) -> Circuit:
    """Lay the typed circuit out as a tidy loop. ``voltage`` is used when none was typed."""
    builder = _Builder(typed.voltage if typed.voltage is not None else voltage, settings)
    circuit = builder.circuit
    top, bottom = _split(_named(typed.tree))
    room = max(_width(top), _width(bottom) if bottom is not None else 0.0)
    left = BATTERY_POSITION[0] + _MARGIN
    right = left + room + _MARGIN
    source = circuit.source.id
    corner, lower = builder.junction((right, _TOP)), builder.junction((right, _BOTTOM))
    start, end = builder.place(top, left + (room - _width(top)) / 2.0, _TOP, 1)
    builder.wire(TerminalRef(source, "a"), start)
    builder.wire(end, corner)
    builder.wire(corner, lower)
    if bottom is None:
        builder.wire(lower, TerminalRef(source, "b"))
    else:
        begin, finish = builder.place(
            bottom, right - _MARGIN - (room - _width(bottom)) / 2.0, _BOTTOM, -1
        )
        builder.wire(lower, begin)
        builder.wire(finish, TerminalRef(source, "b"))
    for name in circuit.components:
        found = re.fullmatch(r"([A-Za-z]+)(\d+)", name)
        if found is not None:
            counters = circuit._id_counters
            counters[found[1]] = max(counters.get(found[1], 0), int(found[2]))
    return circuit


# ----- Writing --------------------------------------------------------------------------


def _write_value(part: Component) -> str:
    kind = part.kind
    if isinstance(part, Switch):
        if part.flips_at is None:
            return "closed" if part.closed else "open"
        moment = format_si(part.flips_at, "s", digits=12, zero_below=0.0).replace(" ", "")
        return f"{'opens' if part.closed else 'closes'} {moment}"
    unit, _low, _high = _UNITS[kind]
    # Every digit, so that building the text again gives exactly this circuit.
    return format_si(part.value, unit, digits=12, zero_below=0.0).replace(" ", "")


def _write_part(part: Component, forwards: bool) -> str:
    if part.kind in (ComponentKind.AMMETER, ComponentKind.VOLTMETER):
        return part.id
    sign = "-" if part.kind is ComponentKind.BATTERY and forwards else ""
    return f"{part.id}={sign}{_write_value(part)}"


def write_circuit(snapshot: CircuitSnapshot) -> str | None:
    """The circuit as text, or None when it is not made of series and parallel parts."""
    #: Each edge: its text for a → b and for b → a, its ends, and how it was made.
    edges: list[tuple[str, str, str, str, str]] = []
    for part in snapshot.components:
        if part.node_a == part.node_b:
            return None
        edges.append(
            (part.node_a, part.node_b, _write_part(part, True), _write_part(part, False), "part")
        )
    ends = (snapshot.source.node_a, snapshot.source.node_b)
    if not edges or ends[0] == ends[1]:
        return None

    def inside(edge: tuple[str, str, str, str, str], start: str, how: str) -> str:
        text = edge[2] if edge[0] == start else edge[3]
        return f"({text})" if {how, edge[4]} == {"parallel", "series"} else text

    while len(edges) > 1:
        pairs: dict[frozenset[str], list[tuple[str, str, str, str, str]]] = defaultdict(list)
        at: dict[str, list[tuple[str, str, str, str, str]]] = defaultdict(list)
        for edge in edges:
            pairs[frozenset(edge[:2])].append(edge)
            at[edge[0]].append(edge)
            at[edge[1]].append(edge)
        beside = next((group for group in pairs.values() if len(group) > 1), None)
        if beside is not None:
            a, b = beside[0][:2]
            merged = (
                a,
                b,
                " || ".join(inside(edge, a, "parallel") for edge in beside),
                " || ".join(inside(edge, b, "parallel") for edge in beside),
                "parallel",
            )
            old = beside
        else:
            middle = next(
                (node for node, touching in at.items() if node not in ends and len(touching) == 2),
                None,
            )
            if middle is None:
                return None
            one, two = at[middle]
            a = one[1] if one[0] == middle else one[0]
            b = two[1] if two[0] == middle else two[0]
            if a == b:
                return None
            merged = (
                a,
                b,
                f"{inside(one, a, 'series')} + {inside(two, middle, 'series')}",
                f"{inside(two, b, 'series')} + {inside(one, middle, 'series')}",
                "series",
            )
            old = [one, two]
        position = min(edges.index(edge) for edge in old)
        edges = [edge for edge in edges if edge not in old]
        edges.insert(position, merged)
    only = edges[0]
    if set(only[:2]) != set(ends):
        return None
    volts = format_si(snapshot.source.voltage, "V", digits=12, zero_below=0.0)
    return f"{volts}: {inside(only, ends[0], 'whole')}"
