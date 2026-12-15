from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jarvis.core.types import ContextPacket, RouteDecision
from jarvis.routing.vision_http import (
    http_json,
    image_data_url,
    image_to_base64,
    probe_url,
)

log = logging.getLogger(__name__)

DESCRIBE_PROMPT = (
    "Describe what is visible on this screen capture in clear, concise English. "
    "Name the main windows, apps, and any prominent text or UI. "
    "Do not invent details you cannot see."
)


class LocalVlmRouter:
    """Local-first lane. Vulkan/AMD host — no CUDA assumed.

    Providers:
      stub      — CI-safe placeholder
      ollama    — Ollama /api/chat with images (Vulkan-capable install)
      llama_cpp — llama.cpp OpenAI-compatible /v1/chat/completions
      auto      — try ollama, then llama_cpp, else honest unavailable
    """

    name = "local"

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.provider = str(self.cfg.get("provider", "stub")).lower()
        self.model = str(self.cfg.get("vlm_model", "qwen3-vl:4b"))
        self.ollama_host = str(self.cfg.get("ollama_host", "http://127.0.0.1:11434")).rstrip(
            "/"
        )
        self.llama_cpp_host = str(
            self.cfg.get("llama_cpp_host", "http://127.0.0.1:8080")
        ).rstrip("/")
        self.timeout = float(self.cfg.get("timeout_sec", 120))

    def route(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        if self.provider == "stub":
            return self._stub(packet, workflow_id)
        if self.provider == "ollama":
            return self._route_ollama(packet, workflow_id)
        if self.provider in {"llama_cpp", "llamacpp", "llama.cpp"}:
            return self._route_llama_cpp(packet, workflow_id)
        if self.provider == "auto":
            return self._route_auto(packet, workflow_id)
        summary = f"[local VLM] unknown provider={self.provider!r}; treating as stub"
        log.warning(summary)
        return self._stub(packet, workflow_id, extra=summary)

    def _stub(
        self,
        packet: ContextPacket,
        workflow_id: str,
        *,
        extra: str = "",
        confidence: float = 0.8,
    ) -> RouteDecision:
        summary = (
            f"[stub local VLM] would analyze {packet.image_path} "
            f"with model={self.model} for workflow={workflow_id} "
            f"(AMD RX 5700: use ollama/llama_cpp Vulkan — not CUDA)"
        )
        if extra:
            summary = f"{extra}\n{summary}"
        log.info(summary)
        return RouteDecision(
            lane="local",
            workflow_id=workflow_id,
            reason="local stub handled classify/route",
            confidence=confidence,
            summary=summary,
        )

    def _route_auto(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        if probe_url(f"{self.ollama_host}/api/tags"):
            return self._route_ollama(packet, workflow_id)
        if probe_url(f"{self.llama_cpp_host}/v1/models") or probe_url(
            f"{self.llama_cpp_host}/health"
        ):
            return self._route_llama_cpp(packet, workflow_id)
        # Confidence above typical escalate threshold: this is an honest local
        # answer (offline guidance), not a failed classify that needs Grok stub.
        return RouteDecision(
            lane="local",
            workflow_id=workflow_id,
            reason="no local VLM endpoint reachable",
            confidence=0.6,
            summary=(
                "No local VLM is running. On this AMD RX 5700 host, start "
                f"llama.cpp (Vulkan) at {self.llama_cpp_host} or Ollama Vulkan "
                f"at {self.ollama_host} with model {self.model}. "
                "Grok web premium is not an API — set XAI_API_KEY + grok.provider=xai "
                "to outsource, or keep typing while local is offline."
            ),
        )

    def _require_image(self, packet: ContextPacket) -> Path:
        if packet.image_path is None:
            raise RuntimeError("capture has no image_path")
        path = Path(packet.image_path)
        if not path.is_file():
            raise RuntimeError(f"capture image missing: {path}")
        return path

    def _route_ollama(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        try:
            path = self._require_image(packet)
            b64 = image_to_base64(path)
            payload = {
                "model": self.model,
                "stream": False,
                "messages": [
                    {
                        "role": "user",
                        "content": DESCRIBE_PROMPT
                        if workflow_id == "describe"
                        else f"Workflow={workflow_id}. {DESCRIBE_PROMPT}",
                        "images": [b64],
                    }
                ],
            }
            data = http_json(
                f"{self.ollama_host}/api/chat",
                payload,
                timeout=self.timeout,
            )
            message = data.get("message") or {}
            text = str(message.get("content") or data.get("response") or "").strip()
            if not text:
                raise RuntimeError("ollama returned empty content")
            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason=f"ollama {self.model}",
                confidence=0.85,
                summary=text,
            )
        except Exception as exc:
            log.warning("ollama vision failed: %s", exc)
            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason="ollama vision failed",
                confidence=0.25,
                summary=(
                    f"Local Ollama vision failed ({exc}). "
                    f"Confirm Ollama Vulkan is up at {self.ollama_host} with {self.model}. "
                    "No CUDA required on RX 5700."
                ),
            )

    def _route_llama_cpp(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        try:
            path = self._require_image(packet)
            data_url = image_data_url(path)
            payload = {
                "model": self.model,
                "max_tokens": int(self.cfg.get("max_tokens", 512)),
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "text",
                                "text": DESCRIBE_PROMPT
                                if workflow_id == "describe"
                                else f"Workflow={workflow_id}. {DESCRIBE_PROMPT}",
                            },
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            }
            data = http_json(
                f"{self.llama_cpp_host}/v1/chat/completions",
                payload,
                timeout=self.timeout,
            )
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("llama.cpp returned no choices")
            message = choices[0].get("message") or {}
            text = str(message.get("content") or "").strip()
            if not text:
                raise RuntimeError("llama.cpp returned empty content")
            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason=f"llama.cpp {self.model}",
                confidence=0.85,
                summary=text,
            )
        except Exception as exc:
            log.warning("llama.cpp vision failed: %s", exc)
            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason="llama.cpp vision failed",
                confidence=0.25,
                summary=(
                    f"Local llama.cpp vision failed ({exc}). "
                    f"Serve a Vulkan build at {self.llama_cpp_host} "
                    f"(OpenAI-compatible) with vision model {self.model}. "
                    "Do not expect CUDA on RX 5700."
                ),
            )
