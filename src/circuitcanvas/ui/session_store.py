"""Recent files and the autosave copy that rescues unsaved work (no Qt dependency).

Everything lives in one folder: ``state.json`` (the recent files and what the
autosave belongs to) and ``autosave.circuitcanvas`` (the unsaved circuit). A
store made without a folder keeps its list in memory and never writes, which is
what tests and throwaway windows use. A second copy of the app running at the
same time gets a store without autosave, so the two never overwrite one copy.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from circuitcanvas.domain.circuit import Circuit
from circuitcanvas.domain.serialization import save_circuit

MAX_RECENT = 8
AUTOSAVE_NAME = "autosave.circuitcanvas"
STATE_NAME = "state.json"


@dataclass(frozen=True, slots=True)
class Recovery:
    """Unsaved work left behind when the app last stopped without closing normally."""

    autosave: Path
    #: The file it was edited from, or None for an untitled circuit.
    source: Path | None
    name: str


class SessionStore:
    def __init__(self, directory: Path | None = None, *, autosave: bool = True) -> None:
        self.directory = directory
        self.autosave_enabled = autosave
        self._recent: list[Path] = []
        self._autosave_source: Path | None = None
        self._autosave_name = "Untitled"
        self._load()

    # ----- State file ---------------------------------------------------------------

    def _load(self) -> None:
        if self.directory is None:
            return
        try:
            data: Any = json.loads((self.directory / STATE_NAME).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        recent = data.get("recent", [])
        if isinstance(recent, list):
            self._recent = [Path(item) for item in recent if isinstance(item, str)][:MAX_RECENT]
        source = data.get("autosave_source")
        self._autosave_source = Path(source) if isinstance(source, str) else None
        name = data.get("autosave_name")
        self._autosave_name = name if isinstance(name, str) else "Untitled"

    def _save(self) -> None:
        if self.directory is None:
            return
        data = {
            "recent": [str(path) for path in self._recent],
            "autosave_source": None
            if self._autosave_source is None
            else str(self._autosave_source),
            "autosave_name": self._autosave_name,
        }
        target = self.directory / STATE_NAME
        temporary = target.with_suffix(".json.tmp")
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
            # Swap in whole, so a crash mid-write leaves the old list, not half a file.
            os.replace(temporary, target)
        except OSError:
            pass  # Remembering recent files is a convenience; never fail an edit over it.

    # ----- Recent files -------------------------------------------------------------

    def recent_files(self) -> list[Path]:
        """Recently opened or saved files that still exist, newest first."""
        return [path for path in self._recent if path.exists()]

    def add_recent(self, path: Path) -> None:
        path = path.resolve()
        self._recent = [path, *(item for item in self._recent if item != path)][:MAX_RECENT]
        self._save()

    def clear_recent(self) -> None:
        self._recent = []
        self._save()

    # ----- Autosave -----------------------------------------------------------------

    @property
    def autosave_path(self) -> Path | None:
        if self.directory is None or not self.autosave_enabled:
            return None
        return self.directory / AUTOSAVE_NAME

    def write_autosave(self, circuit: Circuit, source: Path | None, name: str) -> bool:
        """Keep a copy of unsaved work. Returns whether it was written."""
        path = self.autosave_path
        if path is None:
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            save_circuit(path, circuit)
        except OSError:
            return False
        self._autosave_source = source
        self._autosave_name = name
        self._save()
        return True

    def clear_autosave(self) -> None:
        """Forget the copy: the work was saved, or deliberately thrown away."""
        path = self.autosave_path
        if path is not None:
            path.unlink(missing_ok=True)
        if self._autosave_source is not None or self._autosave_name != "Untitled":
            self._autosave_source = None
            self._autosave_name = "Untitled"
            self._save()

    def pending_recovery(self) -> Recovery | None:
        path = self.autosave_path
        if path is None or not path.exists():
            return None
        return Recovery(path, self._autosave_source, self._autosave_name)
