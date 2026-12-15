from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from jarvis.capture.stub import StubCaptureProvider
from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)


class MssCaptureProvider:
    """Best-effort screen grab via mss when installed and a display exists."""

    name = "mss"

    def __init__(self, output_dir: Path | None = None, max_width: int = 1280) -> None:
        self.output_dir = output_dir or Path("out/captures")
        self.max_width = max_width

    def capture(self) -> ContextPacket:
        try:
            import mss
            from PIL import Image
        except ImportError as exc:
            raise RuntimeError(
                "mss/Pillow required for screen capture; pip install 'jarvis[screen]'"
            ) from exc

        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / "screen_capture.png"
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        if img.width > self.max_width:
            ratio = self.max_width / img.width
            img = img.resize((self.max_width, int(img.height * ratio)))
        img.save(path)
        log.info("screen capture saved to %s (%sx%s)", path, img.width, img.height)
        log.info(
            "OS permissions: macOS needs Screen Recording; "
            "Windows may prompt for capture consent; "
            "Linux Wayland needs xdg-desktop-portal/PipeWire"
        )
        return ContextPacket(
            source=self.name,
            width=img.width,
            height=img.height,
            image_path=path,
            note=f"platform={sys.platform}",
            meta={"provider": self.name, "platform": sys.platform},
        )


def build_capture_provider(cfg: dict[str, Any] | None = None):
    """Factory: stub by default; mss when configured and available."""
    cfg = cfg or {}
    provider = str(cfg.get("provider", "stub")).lower()
    out = Path(cfg.get("output_dir", "out/captures"))
    max_w = int(cfg.get("downsample_max_width", 1280))

    if provider == "stub":
        return StubCaptureProvider(output_dir=out)

    if provider in {"mss", "screen", "portal"}:
        try:
            import mss  # noqa: F401

            return MssCaptureProvider(output_dir=out, max_width=max_w)
        except ImportError:
            log.warning("mss not installed; falling back to stub capture")
            return StubCaptureProvider(output_dir=out)

    log.warning("unknown capture provider %r; using stub", provider)
    return StubCaptureProvider(output_dir=out)
