from __future__ import annotations

import logging
from typing import Any

from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)


class ImageTo3DSpecialist:
    """Placeholder for mesh/script reconstruction APIs — no network in stub mode."""

    name = "image_to_3d"

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.provider = str(self.cfg.get("provider", "stub")).lower()

    def run(self, packet: ContextPacket) -> str:
        msg = (
            f"[stub image-to-3d] would convert {packet.image_path} "
            f"via provider={self.provider} "
            "(choose mesh API vs Blender/CAD scripts — still an open product decision)"
        )
        log.info(msg)
        return msg
