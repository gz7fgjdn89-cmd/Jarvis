from __future__ import annotations

from typing import Protocol

from jarvis.core.types import ContextPacket


class CaptureProvider(Protocol):
    """OS-abstracted screen/camera capture."""

    name: str

    def capture(self) -> ContextPacket:
        """Grab one frame/context packet (on-demand / hotkey-friendly)."""
        ...
