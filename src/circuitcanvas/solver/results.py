"""Immutable arrays returned by a transient simulation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]


@dataclass(frozen=True, slots=True)
class BranchResult:
    voltage: FloatArray
    current: FloatArray
    power: FloatArray
    energy: FloatArray
    #: dv/dt of a capacitor or di/dt of an inductor; None for every other part.
    rate: FloatArray | None = None


@dataclass(frozen=True, slots=True)
class SimulationResult:
    time: FloatArray
    node_voltages: Mapping[str, FloatArray]
    branches: Mapping[str, BranchResult]
    source_current: FloatArray
    source_power: FloatArray
    kcl_residual: FloatArray
    metrics: Mapping[str, float]
    #: The moments within the run at which a switch flips.
    flips: tuple[float, ...] = ()

    @classmethod
    def create(
        cls,
        *,
        time: FloatArray,
        node_voltages: dict[str, FloatArray],
        branches: dict[str, BranchResult],
        source_current: FloatArray,
        source_power: FloatArray,
        kcl_residual: FloatArray,
        metrics: dict[str, float],
        flips: tuple[float, ...] = (),
    ) -> SimulationResult:
        for array in [time, source_current, source_power, kcl_residual]:
            array.setflags(write=False)
        return cls(
            time,
            MappingProxyType(node_voltages),
            MappingProxyType(branches),
            source_current,
            source_power,
            kcl_residual,
            MappingProxyType(metrics),
            flips,
        )
