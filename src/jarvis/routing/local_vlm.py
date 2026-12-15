from __future__ import annotations

import logging
from typing import Any

from jarvis.core.types import ContextPacket, RouteDecision

log = logging.getLogger(__name__)


class LocalVlmRouter:
    """Local-first lane. Stub by default; Ollama hook when provider=ollama."""

    name = "local"

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.provider = str(self.cfg.get("provider", "stub")).lower()
        self.model = str(self.cfg.get("vlm_model", "qwen3-vl:4b"))

    def route(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        if self.provider == "ollama":
            return self._route_ollama(packet, workflow_id)
        summary = (
            f"[stub local VLM] would analyze {packet.image_path} "
            f"with model={self.model} for workflow={workflow_id}"
        )
        log.info(summary)
        return RouteDecision(
            lane="local",
            workflow_id=workflow_id,
            reason="local stub handled classify/route",
            confidence=0.8,
            summary=summary,
        )

    def _route_ollama(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        # Real Ollama call is optional; keep import soft so smoke never needs GPU.
        host = self.cfg.get("ollama_host", "http://127.0.0.1:11434")
        summary = (
            f"[ollama] POST {host}/api/generate model={self.model} "
            f"image={packet.image_path} workflow={workflow_id} — not invoked in stub scaffold"
        )
        log.info(summary)
        return RouteDecision(
            lane="local",
            workflow_id=workflow_id,
            reason="ollama provider selected (scaffold logs intent only)",
            confidence=0.7,
            summary=summary,
        )
