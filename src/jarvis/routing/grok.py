from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from jarvis.core.types import ContextPacket, RouteDecision
from jarvis.routing.describe import DESCRIBE_MAX_TOKENS, DESCRIBE_PROMPT
from jarvis.routing.vision_http import http_json, image_data_url

log = logging.getLogger(__name__)


class GrokRouter:
    """Specialist/Grok outsource lane.

    Honest about premium vs API:
    - Grok web / X premium chat is **not** callable from this repo.
    - Real outsource needs ``XAI_API_KEY`` and ``grok.provider: xai``.
    """

    name = "grok"

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.provider = str(self.cfg.get("provider", "stub")).lower()
        self.model = str(self.cfg.get("model", "grok-2-vision-1212"))
        self.api_base = str(
            self.cfg.get("api_base", "https://api.x.ai/v1")
        ).rstrip("/")
        self.timeout = float(self.cfg.get("timeout_sec", 120))

    def route(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        has_key = bool(os.environ.get("XAI_API_KEY"))
        if self.provider == "xai" and has_key:
            return self._route_xai(packet, workflow_id)
        if self.provider == "xai" and not has_key:
            summary = (
                "Grok provider is xai but XAI_API_KEY is not set. "
                "Grok/X premium chat subscription is separate — it is not an API key. "
                "Add XAI_API_KEY in the environment, or run a local Vulkan VLM "
                "(ollama / llama.cpp) on the RX 5700."
            )
        else:
            summary = (
                f"[stub Grok] would outsource {packet.image_path} "
                f"model={self.model} workflow={workflow_id} "
                f"(provider={self.provider}, key_present={has_key}). "
                "Premium Grok chat ≠ API; set provider=xai + XAI_API_KEY for real calls."
            )
        log.info(summary)
        return RouteDecision(
            lane="grok",
            workflow_id=workflow_id,
            reason="escalated to Grok outsource lane",
            confidence=0.9,
            summary=summary,
        )

    def _route_xai(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        key = os.environ.get("XAI_API_KEY") or ""
        try:
            if packet.image_path is None:
                raise RuntimeError("capture has no image_path")
            path = Path(packet.image_path)
            if not path.is_file():
                raise RuntimeError(f"capture image missing: {path}")
            data_url = image_data_url(path)
            prompt = (
                DESCRIBE_PROMPT
                if workflow_id == "describe"
                else f"Workflow={workflow_id}. {DESCRIBE_PROMPT}"
            )
            payload = {
                "model": self.model,
                "max_tokens": int(self.cfg.get("max_tokens", DESCRIBE_MAX_TOKENS)),
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": prompt,
                            },
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            }
            data = http_json(
                f"{self.api_base}/chat/completions",
                payload,
                headers={"Authorization": f"Bearer {key}"},
                timeout=self.timeout,
            )
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("xAI returned no choices")
            message = choices[0].get("message") or {}
            text = str(message.get("content") or "").strip()
            if not text:
                raise RuntimeError("xAI returned empty content")
            return RouteDecision(
                lane="grok",
                workflow_id=workflow_id,
                reason=f"xAI {self.model}",
                confidence=0.9,
                summary=text,
            )
        except Exception as exc:
            log.warning("xAI vision failed: %s", exc)
            return RouteDecision(
                lane="grok",
                workflow_id=workflow_id,
                reason="xAI vision failed",
                confidence=0.4,
                summary=(
                    f"xAI vision call failed ({exc}). "
                    "Check XAI_API_KEY and model id, or fall back to local Vulkan VLM."
                ),
            )
