"""Choose a simulation time span that shows a circuit's whole transient response."""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
from scipy.linalg import LinAlgError, eigvals  # type: ignore[import-untyped]

from .mna import MNASystem

#: Multiples of the slowest time constant shown; e^-5 ≈ 0.7 % of the step remains.
SETTLING_TIME_CONSTANTS = 5.0
#: Periods shown for a lossless oscillation, which never settles.
UNDAMPED_PERIODS = 5.0
#: Fewest samples per period of the fastest oscillation, so ringing stays visible
#: instead of being undersampled into a flat line.
MIN_POINTS_PER_PERIOD = 25
#: Relative size below which a decay rate counts as numerical noise around zero.
#: Small enough that a slow mode beside a much faster one is still seen.
_NOISE = 1e-12
MIN_SPAN_S = 1e-9
MAX_SPAN_S = 1e5

_NICE_MANTISSAS = (1.0, 2.0, 2.5, 5.0, 10.0)


def natural_frequencies(system: MNASystem) -> np.ndarray:
    """Finite natural frequencies λ of ``C x' + G x = 0`` (modes ``x = v·e^{λt}``)."""
    if system.c.size == 0:
        return np.array([], dtype=complex)
    try:
        # Automatic span needs all modes, including the fastest and slowest.
        g = system.g if isinstance(system.g, np.ndarray) else system.g.toarray()
        c = system.c if isinstance(system.c, np.ndarray) else system.c.toarray()
        if not np.any(c):
            return np.array([], dtype=complex)
        alpha_beta = eigvals(g, -c, homogeneous_eigvals=True)
    except (LinAlgError, ValueError):
        return np.array([], dtype=complex)
    alpha, beta = alpha_beta
    scale = max(1.0, float(np.max(np.abs(alpha))))
    finite = np.abs(beta) > 1e-12 * scale
    frequencies = np.asarray(alpha[finite] / beta[finite], dtype=complex)
    # The infinite ones belong to equations without a time scale. Rounding can turn such
    # a one into a huge finite number, which would shrink the time span to nothing.
    order = np.argsort(np.abs(frequencies), kind="stable")
    return np.asarray(frequencies[order[: system.modes]], dtype=complex)


def _decay_rates(frequencies: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """How fast each mode dies away, and which ones stand still (neither die nor ring)."""
    noise = _NOISE * max(1.0, float(np.max(np.abs(frequencies))))
    return -frequencies.real, np.abs(frequencies) <= noise


def how_it_ends(system: MNASystem) -> Literal["settles", "holds", "rings"]:
    """Whether the circuit settles whatever it started from, holds on to some of that
    for good (capacitors in series, or cut off), or rings for ever (an ideal LC loop)."""
    frequencies = natural_frequencies(system)
    if frequencies.size == 0:
        return "settles"
    rates, still = _decay_rates(frequencies)
    noise = _NOISE * max(1.0, float(np.max(np.abs(frequencies))))
    if np.any((rates <= noise) & ~still):
        return "rings"
    return "holds" if np.any(still) else "settles"


def slowest_decay(system: MNASystem) -> float | None:
    """The longest time constant; 1 s when nothing decays, None when something rings."""
    if how_it_ends(system) == "rings":
        return None
    frequencies = natural_frequencies(system)
    if frequencies.size == 0:
        return 1.0
    rates, still = _decay_rates(frequencies)
    return 1.0 if np.all(still) else 1.0 / float(np.min(rates[~still]))


def nice_ceil(value: float) -> float:
    """Round up to 1, 2, 2.5 or 5 × 10^n so plot axes get tidy tick labels."""
    exponent = math.floor(math.log10(value))
    base = 10.0**exponent
    for mantissa in _NICE_MANTISSAS:
        candidate = mantissa * base
        if candidate >= value * (1 - 1e-9):
            return candidate
    return 10.0 * base


def time_span_estimate(system: MNASystem, samples: int = 1000) -> tuple[float, bool] | None:
    """The automatic span, and whether it was shortened to keep ringing visible.

    None for a circuit without any dynamics.

    A purely resistive circuit reaches its final state instantly, so it has no
    natural time scale and the caller keeps its configured span.

    A lightly damped circuit can ring for far longer than ``samples`` points can
    resolve. Then the span is shortened so each period of the fastest oscillation
    still gets about ``MIN_POINTS_PER_PERIOD`` samples: the ringing is shown, and
    the user can lengthen the span to watch the slow decay.
    """
    frequencies = natural_frequencies(system)
    if frequencies.size == 0:
        return None
    magnitudes = np.abs(frequencies)
    reference = max(1.0, float(np.max(magnitudes)))
    decay = -frequencies.real
    decaying = decay > _NOISE * reference
    oscillating = np.abs(frequencies.imag) > 1e-9 * reference

    span = 0.0
    if np.any(decaying):
        span = SETTLING_TIME_CONSTANTS / float(np.min(decay[decaying]))
    undamped = oscillating & ~decaying
    if np.any(undamped):
        period = 2.0 * math.pi / float(np.min(np.abs(frequencies.imag[undamped])))
        span = max(span, UNDAMPED_PERIODS * period)
    if span <= 0.0 or not math.isfinite(span):
        return None
    shortened = False
    if np.any(oscillating):
        fastest_period = 2.0 * math.pi / float(np.max(np.abs(frequencies.imag[oscillating])))
        resolvable = fastest_period * max(samples - 1, 1) / MIN_POINTS_PER_PERIOD
        cap = max(resolvable, UNDAMPED_PERIODS * fastest_period)
        shortened = cap < span
        span = min(span, cap)
    return nice_ceil(min(MAX_SPAN_S, max(MIN_SPAN_S, span))), shortened
