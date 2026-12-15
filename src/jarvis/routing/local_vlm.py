from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from jarvis.core.types import ContextPacket, RouteDecision
from jarvis.routing.describe import DESCRIBE_MAX_TOKENS, DESCRIBE_PROMPT
from jarvis.routing.ollama_lifecycle import (
    DEFAULT_FALLBACKS,
    OllamaReady,
    ensure_ollama_ready,
)
from jarvis.routing.vision_http import (
    http_json,
    image_data_url,
    image_to_base64,
    probe_url,
)

log = logging.getLogger(__name__)

StatusFn = Callable[[str], None]

# Re-export for tests / callers that import from this module.
__all__ = ["LocalVlmRouter", "DESCRIBE_PROMPT"]


class LocalVlmRouter:
    """Local-first lane. Vulkan/AMD host — no CUDA assumed.

    Providers:
      stub      — CI-safe placeholder
      ollama    — Ollama /api/chat with images (Vulkan-capable install)
      llama_cpp — llama.cpp OpenAI-compatible /v1/chat/completions
      auto      — try ollama (auto-start/pull), then llama_cpp, else honest unavailable
    """

    name = "local"

    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        *,
        on_status: StatusFn | None = None,
    ) -> None:
        self.cfg = cfg or {}
        self.on_status = on_status
        self.provider = str(self.cfg.get("provider", "stub")).lower()
        self.model = str(self.cfg.get("vlm_model", "qwen3-vl:4b"))
        raw_fb = self.cfg.get("vlm_model_fallbacks")
        if isinstance(raw_fb, list) and raw_fb:
            self.model_fallbacks = [str(x) for x in raw_fb]
        else:
            self.model_fallbacks = list(DEFAULT_FALLBACKS)
        self.ollama_host = str(self.cfg.get("ollama_host", "http://127.0.0.1:11434")).rstrip(
            "/"
        )
        self.llama_cpp_host = str(
            self.cfg.get("llama_cpp_host", "http://127.0.0.1:8080")
        ).rstrip("/")
        self.timeout = float(self.cfg.get("timeout_sec", 120))
        self.ollama_autostart = bool(self.cfg.get("ollama_autostart", True))
        self.ollama_auto_pull = bool(self.cfg.get("ollama_auto_pull", True))
        self.ollama_start_timeout = float(self.cfg.get("ollama_start_timeout_sec", 60))
        self.ollama_pull_timeout = float(self.cfg.get("ollama_pull_timeout_sec", 600))

    def _set_status(self, text: str) -> None:
        if self.on_status is not None:
            try:
                self.on_status(text)
            except Exception as exc:
                log.debug("on_status failed: %s", exc)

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

    def _ensure_ollama(self) -> OllamaReady:
        return ensure_ollama_ready(
            self.ollama_host,
            model=self.model,
            fallbacks=self.model_fallbacks,
            autostart=self.ollama_autostart,
            auto_pull=self.ollama_auto_pull,
            start_timeout_sec=self.ollama_start_timeout,
            pull_timeout_sec=self.ollama_pull_timeout,
            on_status=self._set_status,
        )

    def _route_auto(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        ensured = self._ensure_ollama()
        if ensured.ok and ensured.model:
            return self._ollama_chat(packet, workflow_id, model=ensured.model)

        if probe_url(f"{self.llama_cpp_host}/v1/models") or probe_url(
            f"{self.llama_cpp_host}/health"
        ):
            return self._route_llama_cpp(packet, workflow_id)

        # Confidence above typical escalate threshold: this is an honest local
        # answer (offline guidance), not a failed classify that needs Grok stub.
        ollama_note = ensured.message or "Ollama unavailable"
        return RouteDecision(
            lane="local",
            workflow_id=workflow_id,
            reason="no local VLM endpoint reachable",
            confidence=0.6,
            summary=(
                f"{ollama_note}\n"
                "No local VLM is ready. On this AMD RX 5700 host, install Ollama once "
                f"(docs/ollama.md) — Jarvis will auto-start it at {self.ollama_host} "
                f"with model {self.model} — or run llama.cpp (Vulkan) at "
                f"{self.llama_cpp_host}. "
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
        ensured = self._ensure_ollama()
        if not ensured.ok or not ensured.model:
            msg = ensured.message or "Ollama not ready"
            log.warning("ollama ensure failed: %s", msg)
            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason="ollama not ready",
                confidence=0.25,
                summary=(
                    f"Local Ollama not ready ({msg}). "
                    f"Install once from docs/ollama.md, then retry describe. "
                    f"Expected host {self.ollama_host}, model {self.model}."
                ),
            )
        return self._ollama_chat(packet, workflow_id, model=ensured.model)

    def _ollama_chat(
        self, packet: ContextPacket, workflow_id: str, *, model: str
    ) -> RouteDecision:
        try:
            path = self._require_image(packet)
            self._set_status("Analyzing…")
            b64 = image_to_base64(path)
            prompt = (
                DESCRIBE_PROMPT
                if workflow_id == "describe"
                else f"Workflow={workflow_id}. {DESCRIBE_PROMPT}"
            )
            payload = {
                "model": model,
                "stream": False,
                "options": {
                    "num_predict": int(self.cfg.get("max_tokens", DESCRIBE_MAX_TOKENS)),
                },
                "messages": [
                    {
                        "role": "user",
                        "content": prompt,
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
                reason=f"ollama {model}",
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
                    f"Confirm Ollama Vulkan is up at {self.ollama_host} with {model}. "
                    "No CUDA required on RX 5700."
                ),
            )

    def _route_llama_cpp(self, packet: ContextPacket, workflow_id: str) -> RouteDecision:
        try:
            path = self._require_image(packet)
            self._set_status("Analyzing…")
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
