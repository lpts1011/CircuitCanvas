"""One shared timer for transient playback and current-arrow animation."""

from __future__ import annotations

from time import monotonic

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal


class PlaybackController(QObject):
    """Plays the simulated time span like a video.

    The whole span takes ``PLAY_SECONDS`` at 1× speed whether it lasts 25 ms or 50 s,
    so every circuit is watchable. Playback stops at the end; playing again restarts.
    """

    PLAY_SECONDS = 6.0

    time_index_changed = Signal(int)
    animation_tick = Signal(float)
    playing_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self._times: np.ndarray | None = None
        self.samples = 0
        self.duration = 0.0
        self.speed = 1.0
        self.index = 0
        self._elapsed = 0.0
        self._last_tick = 0.0

    def set_timeline(
        self, *, samples: int, duration: float, times: np.ndarray | None = None
    ) -> None:
        self._times = times
        self.samples = samples
        self.duration = duration
        self.index = max(0, samples - 1)
        self._elapsed = 0.0

    def set_speed(self, speed: float) -> None:
        self.speed = max(0.1, min(float(speed), 10.0))

    def seek(self, index: int) -> None:
        """Continue playback from a sample the user picked."""
        self.index = max(0, min(index, self.samples - 1))
        self._last_tick = monotonic()
        self._elapsed = 0.0

    def set_playing(self, playing: bool) -> None:
        if playing and self.samples > 1:
            if self.index >= self.samples - 1:
                self.index = 0
                self._elapsed = 0.0
                self.time_index_changed.emit(self.index)
            self._last_tick = monotonic()
            self.timer.start()
        else:
            self.timer.stop()
        self.playing_changed.emit(self.timer.isActive())

    def _tick(self) -> None:
        # Qt can coalesce timeouts while rendering a busy circuit. Advance by
        # real time so a delayed repaint does not slow the rest of playback.
        now = monotonic()
        frame_seconds = now - self._last_tick
        self._last_tick = now
        self.animation_tick.emit(frame_seconds)
        if self.samples < 2:
            return
        self._elapsed += frame_seconds * self.speed
        if self._times is not None:
            scale = self.duration / self.PLAY_SECONDS
            start = float(self._times[self.index])
            target = start + self._elapsed * scale
            index = min(self.samples - 1, int(self._times.searchsorted(target, side="right")) - 1)
            if index > self.index:
                self._elapsed = max(0.0, (target - self._times[index]) / scale)
                self.index = index
                self.time_index_changed.emit(index)
                if index == self.samples - 1:
                    self.set_playing(False)
            return
        seconds_per_sample = self.PLAY_SECONDS / (self.samples - 1)
        steps = int(self._elapsed / seconds_per_sample)
        if steps <= 0:
            return
        self._elapsed -= steps * seconds_per_sample
        self.index = min(self.index + steps, self.samples - 1)
        self.time_index_changed.emit(self.index)
        if self.index >= self.samples - 1:
            self.set_playing(False)
