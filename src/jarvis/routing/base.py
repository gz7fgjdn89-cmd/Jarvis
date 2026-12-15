from __future__ import annotations

from typing import Protocol

from jarvis.core.types import ContextPacket, RouteDecision


class Router(Protocol):
    """Lane implementation: local VLM, Grok, or specialist front-door."""

    name: str

    def route(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        ...
