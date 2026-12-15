from __future__ import annotations

import logging
import os
from typing import Any

from jarvis.core.types import ContextPacket, RouteDecision

log = logging.getLogger(__name__)


class GrokRouter:
    """Specialist/Grok outsource lane — stub unless provider=xai and key present."""

    name = "grok"

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.provider = str(self.cfg.get("provider", "stub")).lower()
        self.model = str(self.cfg.get("model", "grok-4.7"))

    def route(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        has_key = bool(os.environ.get("XAI_API_KEY"))
        if self.provider == "xai" and has_key:
            summary = (
                f"[xai] would call Responses API model={self.model} "
                f"with input_image={packet.image_path} workflow={workflow_id}"
            )
        else:
            summary = (
                f"[stub Grok] would outsource {packet.image_path} "
                f"model={self.model} workflow={workflow_id} "
                f"(provider={self.provider}, key_present={has_key})"
            )
        log.info(summary)
        return RouteDecision(
            lane="grok",
            workflow_id=workflow_id,
            reason="escalated to Grok outsource lane",
            confidence=0.9,
            summary=summary,
        )
