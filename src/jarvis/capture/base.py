from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from jarvis.core.types import ContextPacket


@dataclass(frozen=True)
class CaptureTarget:
    """
    What to grab.

    Phase 1 needs:
      - full desktop
      - a specific window, including when it is in the background
        (user works elsewhere while JARVIS watches that window)
    """

    mode: str = "full"  # full | window | active_window | region
    title_contains: str | None = None
    hwnd: int | None = None
    allow_background: bool = True
    # region pixels when mode=region: left, top, width, height
    region: tuple[int, int, int, int] | None = None


class CaptureProvider(Protocol):
    """OS-abstracted screen/camera capture."""

    name: str

    def capture(self, target: CaptureTarget | None = None) -> ContextPacket:
        """Grab one frame/context packet (on-demand / hotkey-friendly).

        Implementations should honor CaptureTarget.window with allow_background
        on Windows (Graphics Capture / HWND), not only the focused monitor.
        """
        ...
