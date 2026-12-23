"""Combine resistors in series and parallel, and remember how, so it can be undone."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field


@dataclass(slots=True, eq=False)
class Branch:
    """A resistor, a combination of resistors, or a battery between two nodes."""

    name: str
    a: str
    b: str
    resistance: float = 0.0
    #: A battery's voltage, a being its + end; None for a resistance.
    emf: float | None = None
    how: str = "part"  # "part", "series" or "parallel"
    #: What was combined, each with +1 when it points the same way as this branch.
    children: list[tuple[Branch, int]] = field(default_factory=list)

    def parts(self) -> tuple[str, ...]:
        if self.how == "part":
            return (self.name,)
        return tuple(name for child, _ in self.children for name in child.parts())


@dataclass(slots=True)
class Reduction:
    branches: list[Branch]
    #: Every combination made, in order.
    made: list[Branch] = field(default_factory=list)
    #: Branches no current can pass through, in the order they were dropped.
    dead: list[Branch] = field(default_factory=list)


def touching(branches: list[Branch]) -> dict[str, list[Branch]]:
    at: dict[str, list[Branch]] = defaultdict(list)
    for branch in branches:
        at[branch.a].append(branch)
        at[branch.b].append(branch)
    return at


def _drop_dead_ends(state: Reduction, ports: tuple[str, ...]) -> bool:
    """Remove branches with an end that leads nowhere: no current can return.

    A port is not such an end: current enters and leaves the circuit there.
    """
    dropped = False
    while True:
        at = touching(state.branches)
        loose = {node for node, joined in at.items() if len(joined) == 1} - set(ports)
        dead = [
            branch
            for branch in state.branches
            if branch.a == branch.b or branch.a in loose or branch.b in loose
        ]
        if not dead:
            return dropped
        state.dead += dead
        state.branches = [branch for branch in state.branches if branch not in dead]
        dropped = True


def _combine_parallel(state: Reduction) -> bool:
    groups: dict[frozenset[str], list[Branch]] = defaultdict(list)
    for branch in state.branches:
        if branch.emf is None:
            groups[frozenset((branch.a, branch.b))].append(branch)
    for group in groups.values():
        if len(group) < 2:
            continue
        first = group[0]
        combined = Branch(
            "",
            first.a,
            first.b,
            1.0 / sum(1.0 / branch.resistance for branch in group),
            how="parallel",
            children=[(branch, 1 if branch.a == first.a else -1) for branch in group],
        )
        _replace(state, group, combined)
        return True
    return False


def _combine_series(state: Reduction, ports: tuple[str, ...]) -> bool:
    at = touching(state.branches)

    def passes(node: str) -> bool:
        """Whether a node only joins two resistances end to end."""
        return (
            node not in ports
            and len(at[node]) == 2
            and at[node][0] is not at[node][1]
            and all(branch.emf is None for branch in at[node])
        )

    for start in state.branches:
        if start.emf is not None or not (passes(start.a) or passes(start.b)):
            continue
        # Walk back to one end of the chain, then forward collecting it.
        branch, tail = start, start.a
        seen = {id(start)}
        while passes(tail):
            other = next(item for item in at[tail] if item is not branch)
            if id(other) in seen:
                break
            seen.add(id(other))
            branch, tail = other, other.b if other.a == tail else other.a
        chain = [(branch, 1 if branch.a == tail else -1)]
        head = branch.b if branch.a == tail else branch.a
        used = {id(branch)}
        while passes(head):
            other = next(item for item in at[head] if item is not branch)
            if id(other) in used:
                break
            used.add(id(other))
            chain.append((other, 1 if other.a == head else -1))
            branch, head = other, other.b if other.a == head else other.a
        if len(chain) < 2:
            continue
        combined = Branch(
            "",
            tail,
            head,
            sum(item.resistance for item, _ in chain),
            how="series",
            children=chain,
        )
        _replace(state, [item for item, _ in chain], combined)
        return True
    return False


def _replace(state: Reduction, old: list[Branch], new: Branch) -> None:
    position = min(state.branches.index(branch) for branch in old)
    state.branches = [branch for branch in state.branches if branch not in old]
    state.branches.insert(position, new)
    # Three resistors in parallel are one step, not two: take a combination of the
    # same sort apart again instead of nesting it.
    flat: list[tuple[Branch, int]] = []
    for child, sign in new.children:
        if child.how != new.how:
            flat.append((child, sign))
            continue
        state.made.remove(child)
        inside = [(item, sign * way) for item, way in child.children]
        flat += inside if sign == 1 or new.how == "parallel" else inside[::-1]
    new.children = flat
    state.made.append(new)


def reduce_branches(branches: list[Branch], ports: tuple[str, ...] = ()) -> Reduction:
    """Combine until nothing more can be. ``ports`` are nodes that must survive."""
    state = Reduction(list(branches))
    while True:
        if _drop_dead_ends(state, ports):
            continue
        if _combine_parallel(state) or _combine_series(state, ports):
            continue
        for index, branch in enumerate(state.made):
            branch.name = f"R_{chr(ord('a') + index % 26)}{index // 26 or ''}"
        return state
