from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw

from jarvis.capture.base import CaptureTarget
from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)


class StubCaptureProvider:
    """Synthetic frame — no display / GPU / permissions required."""

    name = "stub"

    def __init__(self, output_dir: Path | None = None) -> None:
        self.output_dir = output_dir or Path("out/captures")

    def capture(self, target: CaptureTarget | None = None) -> ContextPacket:
        target = target or CaptureTarget()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / "stub_capture.png"
        img = Image.new("RGB", (640, 360), color=(32, 48, 64))
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 40, 600, 320), outline=(120, 200, 255), width=3)
        label = f"JARVIS stub ({target.mode})"
        if target.mode == "window":
            label += f" bg={target.allow_background} title={target.title_contains!r}"
        draw.text((60, 60), label, fill=(220, 230, 240))
        img.save(path)
        log.info(
            "stub capture written to %s target.mode=%s allow_background=%s",
            path,
            target.mode,
            target.allow_background,
        )
        return ContextPacket(
            source=self.name,
            width=640,
            height=360,
            image_path=path,
            note="synthetic frame for smoke / CI",
            meta={
                "provider": self.name,
                "target_mode": target.mode,
                "allow_background": target.allow_background,
                "title_contains": target.title_contains,
                "hwnd": target.hwnd,
            },
        )
