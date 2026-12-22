"""Debounced, revision-safe background simulation."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event
from time import perf_counter

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot

from circuitcanvas.domain.circuit import CircuitSnapshot
from circuitcanvas.solver import cancellation
from circuitcanvas.solver.results import SimulationResult
from circuitcanvas.solver.transient import CircuitSimulationError, _simulate_validated, simulate
from circuitcanvas.solver.validation import Diagnostic, validate


class _WorkerSignals(QObject):
    succeeded = Signal(int, object)
    failed = Signal(int, str)


class _SimulationWorker(QRunnable):
    def __init__(
        self,
        generation: int,
        revision: int,
        snapshot: CircuitSnapshot,
        solver_fn: Callable[[CircuitSnapshot], SimulationResult],
    ) -> None:
        super().__init__()
        self.generation = generation
        self.revision = revision
        self.snapshot = snapshot
        self.solver_fn = solver_fn
        self.signals = _WorkerSignals()
        self.elapsed_ms = 0.0
        self.cancel = Event()

    @Slot()
    def run(self) -> None:
        token = cancellation.current.set(self.cancel)
        try:
            start = perf_counter()
            result = self.solver_fn(self.snapshot)
            self.elapsed_ms = (perf_counter() - start) * 1000
        except cancellation.Cancelled:
            self.signals.failed.emit(self.generation, "Superseded")
            return
        except (CircuitSimulationError, ValueError) as exc:
            self.signals.failed.emit(self.generation, str(exc))
            return
        finally:
            cancellation.current.reset(token)
        self.signals.succeeded.emit(self.generation, result)


class SimulationController(QObject):
    """Solve the latest requested snapshot in the background.

    Every request gets a new, ever-increasing generation number. Only the newest
    generation's outcome is reported, so a slow solve of an older edit, or of a
    previously open document whose revision numbers happen to match, can never
    overwrite the current result.
    """

    result_ready = Signal(int, object)
    diagnostics_ready = Signal(int, object)

    def __init__(
        self,
        *,
        solver_fn: Callable[[CircuitSnapshot], SimulationResult] = simulate,
        debounce_ms: int | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.solver_fn = _simulate_validated if solver_fn is simulate else solver_fn
        self.current_revision = -1
        self.last_solve_ms = 0.0
        self._generation = 0
        self._pending: tuple[int, int, CircuitSnapshot] | None = None
        self._workers: dict[int, _SimulationWorker] = {}
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self._override = debounce_ms
        self.timer.setInterval(debounce_ms or 0)
        self.timer.timeout.connect(self._launch)

    def request(self, revision: int, snapshot: CircuitSnapshot, *, delay: int = 0) -> None:
        self.current_revision = revision
        self._generation += 1
        for worker in self._workers.values():
            worker.cancel.set()
        self._pending = (self._generation, revision, snapshot)
        interval = self.timer.interval() if self._override is not None else delay
        # A live slider should display intermediate values even during a long drag.
        if delay != 16 or not self.timer.isActive() or self.timer.interval() != interval:
            self.timer.start(interval)

    def flush(self) -> None:
        if self._pending is not None and self._override is None:
            self.timer.start(0)

    def _launch(self) -> None:
        if self._pending is None:
            return
        # While both workers are busy, retain only the latest edit.
        if len(self._workers) >= self.pool.maxThreadCount():
            return
        generation, revision, snapshot = self._pending
        self._pending = None
        diagnostics = validate(snapshot)
        if diagnostics:
            self.diagnostics_ready.emit(revision, diagnostics)
            return
        worker = _SimulationWorker(generation, revision, snapshot, self.solver_fn)
        # Keep the worker (and the QObject carrying its signals) alive until it reports.
        self._workers[generation] = worker
        worker.signals.succeeded.connect(self._deliver_result)
        worker.signals.failed.connect(self._deliver_error)
        self.pool.start(worker)

    def _finished_worker(self, generation: int) -> _SimulationWorker | None:
        """Forget exactly this worker; return it only if it solved the newest request."""
        worker = self._workers.pop(generation, None)
        if self._pending is not None and not self.timer.isActive():
            self.timer.start(0)
        if worker is None or generation != self._generation or self._pending is not None:
            return None
        return worker

    @Slot(int, object)
    def _deliver_result(self, generation: int, result: SimulationResult) -> None:
        worker = self._finished_worker(generation)
        if worker is not None:
            self.last_solve_ms = worker.elapsed_ms
            self.result_ready.emit(worker.revision, result)

    @Slot(int, str)
    def _deliver_error(self, generation: int, message: str) -> None:
        worker = self._finished_worker(generation)
        if worker is not None:
            diagnostic = Diagnostic("simulation-error", message)
            self.diagnostics_ready.emit(worker.revision, (diagnostic,))
