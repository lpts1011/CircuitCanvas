"""Optional Rust integration with checked NumPy buffer shapes."""

import ctypes
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from scipy.linalg import lu_factor  # type: ignore[import-untyped]

from . import cancellation

_Poll = ctypes.CFUNCTYPE(ctypes.c_bool)


def _poll() -> Any:
    # Capture the worker event before releasing the GIL.
    event = cancellation.current.get()
    return _Poll(event.is_set if event is not None else lambda: False)


def _load() -> Any:
    suffix = {"darwin": ".dylib", "win32": ".dll"}.get(sys.platform, ".so")
    path = Path(__file__).with_name("_transient" + suffix)
    if os.getenv("CIRCUITCANVAS_PYTHON_ONLY") == "1" or not path.exists():
        return None
    library = ctypes.CDLL(str(path))
    if not hasattr(library, "integrate_v3"):
        return None
    func: Any = library.integrate_v3
    floats = np.ctypeslib.ndpointer(dtype=np.float64, flags=("C_CONTIGUOUS", "ALIGNED"))
    indices = np.ctypeslib.ndpointer(dtype=np.int32, flags=("C_CONTIGUOUS", "ALIGNED"))
    func.argtypes = [
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_bool,
        floats,
        floats,
        floats,
        floats,
        indices,
        floats,
        floats,
        floats,
        _Poll,
    ]
    func.restype = None
    adaptive = library.adaptive_v1
    adaptive.argtypes = [
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_double,
        ctypes.c_bool,
        floats,
        floats,
        floats,
        floats,
        floats,
        floats,
        _Poll,
    ]
    adaptive.restype = ctypes.c_size_t
    func.adaptive = adaptive
    sparse = library.sparse_v2
    sparse.argtypes = [
        ctypes.c_size_t,
        ctypes.c_size_t,
        ctypes.c_double,
        ctypes.c_bool,
        indices,
        indices,
        floats,
        indices,
        indices,
        floats,
        floats,
        floats,
        floats,
        _Poll,
    ]
    sparse.restype = None
    func.sparse = sparse
    return func


_kernel = _load()


@lru_cache(maxsize=8)
def _cached_lu(data: bytes, n: int) -> tuple[np.ndarray, np.ndarray]:
    # Exact matrix keys include topology, component values and integration step.
    lu, pivots = lu_factor(np.frombuffer(data, dtype=np.float64).reshape(n, n))
    return np.ascontiguousarray(lu), np.asarray(pivots, dtype=np.int32)


def factor(lhs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = len(lhs)
    if n <= 256 and lhs.dtype == np.float64:
        return _cached_lu(lhs.tobytes(), n)
    lu, pivots = lu_factor(lhs)
    return lu, pivots


def integrate(
    g: np.ndarray,
    c: np.ndarray,
    source: np.ndarray,
    lhs: np.ndarray,
    history: np.ndarray,
    dt: float,
    trapezoidal: bool,
    samples: int,
    initial: np.ndarray,
    rate: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    n = source.size
    if not n or source.shape != (n,) or any(a.shape != (n, n) for a in (g, c, lhs, history)):
        raise ValueError("Invalid transient system dimensions")
    lu, pivots = factor(lhs)
    if np.any(np.diag(lu) == 0):
        raise ValueError("Singular transient matrix")
    state = np.zeros((samples, n))
    rates = np.zeros_like(state)
    state[0] = initial
    rates[0] = rate
    matrices = [
        np.require(a, dtype=np.float64, requirements=["C", "A"]) for a in (g, c, history, lu)
    ]
    _kernel(
        n,
        samples,
        dt,
        trapezoidal,
        *matrices,
        np.asarray(pivots, dtype=np.int32),
        np.require(source, dtype=np.float64, requirements=["C", "A"]),
        state,
        rates,
        _poll(),
    )
    cancellation.check()
    if not np.isfinite(rates).all():
        raise ValueError("Non-finite rates")
    return state, rates


def adaptive(
    g: np.ndarray, c: np.ndarray, b: np.ndarray, end: float, samples: int, trap: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    n = b.size
    if not n or g.shape != (n, n) or c.shape != (n, n) or b.shape != (n,):
        raise ValueError("Invalid adaptive system dimensions")
    capacity = 4097
    while capacity <= 100001:
        time = np.empty(capacity)
        state = np.empty((capacity, n))
        residual = np.empty(capacity)
        count = _kernel.adaptive(
            n,
            capacity,
            end,
            end / min(samples - 1, 64),
            trap,
            g,
            c,
            b,
            time,
            state,
            residual,
            _poll(),
        )
        cancellation.check()
        if count:
            return time[:count].copy(), state[:count].copy(), residual[:count].copy()
        if capacity == 100001:
            break
        capacity = min(capacity * 4, 100001)
    return None


def sparse_factor(lhs: Any) -> Any:
    from scipy.sparse.linalg import splu  # type: ignore[import-untyped]

    try:
        return splu(lhs.tocsc())
    except RuntimeError as exc:
        raise ValueError("Singular sparse matrix") from exc


def integrate_sparse(
    g: Any,
    c: Any,
    source: np.ndarray,
    lhs: Any,
    history: Any,
    dt: float,
    trapezoidal: bool,
    samples: int,
    initial: np.ndarray,
    rate: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    from scipy.sparse import tril, triu, vstack  # type: ignore[import-untyped]

    n = source.size
    if not n or source.shape != (n,) or any(a.shape != (n, n) for a in (g, c, lhs, history)):
        raise ValueError("Invalid sparse system dimensions")
    lu = sparse_factor(lhs)
    upper = lu.U
    packed = vstack((history, g, c, tril(lu.L, -1), triu(upper, 1)), format="csr")
    packed.sort_indices()
    if packed.nnz > np.iinfo(np.int32).max:
        raise ValueError("Sparse system too large")
    state = np.zeros((samples, n))
    rates = np.zeros_like(state)
    state[0] = initial
    rates[0] = rate
    cancellation.check()
    _kernel.sparse(
        n,
        samples,
        dt,
        trapezoidal,
        np.ascontiguousarray(packed.indptr, dtype=np.int32),
        np.ascontiguousarray(packed.indices, dtype=np.int32),
        packed.data,
        np.ascontiguousarray(lu.perm_r, dtype=np.int32),
        np.ascontiguousarray(lu.perm_c, dtype=np.int32),
        upper.diagonal(),
        source,
        state,
        rates,
        _poll(),
    )
    cancellation.check()
    if not np.isfinite(rates).all():
        raise ValueError("Non-finite sparse rates")
    return state, rates
