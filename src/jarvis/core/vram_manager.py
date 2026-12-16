"""VRAM relay stub — unload/load Ollama models for specialist jobs (Phase 4)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class VramActionResult:
    ok: bool
    message: str
    model: str | None = None


class VramManager:
    """Single-GPU relay for the RX 5700 (~8 GB). Phase 1 is a no-op stub."""

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self._loaded: str | None = None

    def unload(self, model: str | None = None) -> VramActionResult:
        target = model or self._loaded or "qwen2.5:7b"
        log.info("vram_manager stub: would unload %s", target)
        self._loaded = None
        return VramActionResult(
            ok=True,
            message=f"[stub] would unload {target} (ollama stop) to free VRAM",
            model=target,
        )

    def load(self, model: str) -> VramActionResult:
        log.info("vram_manager stub: would load %s", model)
        self._loaded = model
        return VramActionResult(
            ok=True,
            message=f"[stub] would load {model} into VRAM",
            model=model,
        )

    def swap(self, unload: str, load: str) -> VramActionResult:
        self.unload(unload)
        return self.load(load)
