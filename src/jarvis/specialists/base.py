from __future__ import annotations

from typing import Protocol

from jarvis.core.types import ContextPacket


class Specialist(Protocol):
    name: str

    def run(self, packet: ContextPacket) -> str:
        ...
