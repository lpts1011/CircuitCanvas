"""Cooperative cancellation scoped to the worker running a simulation."""

from contextvars import ContextVar
from threading import Event

current: ContextVar[Event | None] = ContextVar("simulation_cancel", default=None)


class Cancelled(RuntimeError):
    pass


def check() -> None:
    event = current.get()
    if event is not None and event.is_set():
        raise Cancelled
