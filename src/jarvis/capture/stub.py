from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw

from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)


class StubCaptureProvider:
    """Synthetic frame — no display / GPU / permissions required."""

    name = "stub"

    def __init__(self, output_dir: Path | None = None) -> None:
        self.output_dir = output_dir or Path("out/captures")

    def capture(self) -> ContextPacket:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / "stub_capture.png"
        img = Image.new("RGB", (640, 360), color=(32, 48, 64))
        draw = ImageDraw.Draw(img)
        draw.rectangle((40, 40, 600, 320), outline=(120, 200, 255), width=3)
        draw.text((60, 60), "JARVIS stub capture", fill=(220, 230, 240))
        img.save(path)
        log.info("stub capture written to %s", path)
        return ContextPacket(
            source=self.name,
            width=640,
            height=360,
            image_path=path,
            note="synthetic frame for smoke / CI",
            meta={"provider": self.name},
        )
