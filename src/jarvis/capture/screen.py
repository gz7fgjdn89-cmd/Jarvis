from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from jarvis.capture.base import CaptureTarget
from jarvis.capture.stub import StubCaptureProvider
from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)


def target_from_config(cfg: dict[str, Any] | None = None) -> CaptureTarget:
    """Build CaptureTarget from configs/capture.yaml (full desktop or window)."""
    cfg = cfg or {}
    mode = str(cfg.get("default_target") or cfg.get("default_roi") or "full")
    win = cfg.get("window") or {}
    hwnd = win.get("hwnd")
    return CaptureTarget(
        mode=mode,
        title_contains=(win.get("title_contains") or None) or None,
        hwnd=int(hwnd) if hwnd is not None else None,
        allow_background=bool(win.get("allow_background", True)),
    )


class MssCaptureProvider:
    """Best-effort screen grab via mss when installed and a display exists.

    Full-desktop path works today. Window / background-window targeting needs a
    Windows Graphics Capture (or HWND) backend — stubbed in config/interface;
    mss alone cannot reliably grab a non-foreground window.
    """

    name = "mss"

    def __init__(self, output_dir: Path | None = None, max_width: int = 1280) -> None:
        self.output_dir = output_dir or Path("out/captures")
        self.max_width = max_width

    def capture(self, target: CaptureTarget | None = None) -> ContextPacket:
        target = target or CaptureTarget()
        if target.mode == "window":
            log.warning(
                "window/background capture requested (title=%r hwnd=%s allow_background=%s) "
                "but mss provider only grabs full monitor — Windows Graphics Capture TBD",
                target.title_contains,
                target.hwnd,
                target.allow_background,
            )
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
        return ContextPacket(
            source=self.name,
            width=img.width,
            height=img.height,
            image_path=path,
            note=f"platform={sys.platform}; target={target.mode}",
            meta={
                "provider": self.name,
                "platform": sys.platform,
                "target_mode": target.mode,
                "allow_background": target.allow_background,
            },
        )


def build_capture_provider(cfg: dict[str, Any] | None = None):
    """Factory: stub by default; mss when configured and available."""
    cfg = cfg or {}
    provider = str(cfg.get("provider", "stub")).lower()
    out = Path(cfg.get("output_dir", "out/captures"))
    max_w = int(cfg.get("downsample_max_width", 1280))

    if provider == "stub":
        return StubCaptureProvider(output_dir=out)

    if provider in {"mss", "screen", "portal", "windows_graphics_capture"}:
        if provider == "windows_graphics_capture":
            log.warning(
                "windows_graphics_capture not implemented yet; "
                "using mss full-desktop fallback (window target still stubbed)"
            )
        try:
            import mss  # noqa: F401

            return MssCaptureProvider(output_dir=out, max_width=max_w)
        except ImportError:
            log.warning("mss not installed; falling back to stub capture")
            return StubCaptureProvider(output_dir=out)

    log.warning("unknown capture provider %r; using stub", provider)
    return StubCaptureProvider(output_dir=out)
