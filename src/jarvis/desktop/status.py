from __future__ import annotations

from dataclasses import dataclass, field
from threading import Lock
from typing import Callable


@dataclass
class StatusBus:
    """Shared status line for full chat window + collapsed chip."""

    _text: str = "Idle"
    _listeners: list[Callable[[str], None]] = field(default_factory=list)
    _lock: Lock = field(default_factory=Lock)

    @property
    def text(self) -> str:
        with self._lock:
            return self._text

    def set(self, text: str) -> None:
        with self._lock:
            self._text = text
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(text)
            except Exception:
                pass

    def on_change(self, fn: Callable[[str], None]) -> None:
        with self._lock:
            self._listeners.append(fn)
