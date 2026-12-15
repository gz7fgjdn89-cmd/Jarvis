"""Windows HWND / title window capture (background-friendly via PrintWindow).

Uses only stdlib ctypes on win32 — no pywin32 required. Full Graphics Capture
(WinRT) remains a later upgrade if PrintWindow fails for a given app.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Callable

from jarvis.capture.base import CaptureTarget
from jarvis.core.types import ContextPacket

log = logging.getLogger(__name__)

PW_RENDERFULLCONTENT = 0x2
SRCCOPY = 0x00CC0020
BI_RGB = 0
DIB_RGB_COLORS = 0


def list_windows() -> list[tuple[int, str]]:
    """Visible top-level windows as (hwnd, title)."""
    if sys.platform != "win32":
        return []

    from ctypes import WINFUNCTYPE, create_unicode_buffer, windll
    from ctypes.wintypes import BOOL, HWND, LPARAM

    user32 = windll.user32
    results: list[tuple[int, str]] = []

    @WINFUNCTYPE(BOOL, HWND, LPARAM)
    def _enum(hwnd: HWND, _lparam: LPARAM) -> bool:  # type: ignore[misc]
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title:
            results.append((int(hwnd), title))
        return True

    user32.EnumWindows(_enum, 0)
    return results


def resolve_hwnd(
    target: CaptureTarget,
    enumerator: Callable[[], list[tuple[int, str]]] | None = None,
) -> tuple[int | None, str | None]:
    """Resolve hwnd + matched title from CaptureTarget."""
    if target.hwnd is not None:
        return int(target.hwnd), None

    needle = (target.title_contains or "").strip().lower()
    if not needle:
        return None, None

    windows = enumerator() if enumerator is not None else list_windows()
    for hwnd, title in windows:
        if needle in title.lower():
            return hwnd, title
    return None, None


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    from ctypes import byref, windll
    from ctypes.wintypes import RECT

    rect = RECT()
    if not windll.user32.GetWindowRect(hwnd, byref(rect)):
        raise OSError(f"GetWindowRect failed for hwnd={hwnd}")
    width = max(1, rect.right - rect.left)
    height = max(1, rect.bottom - rect.top)
    return rect.left, rect.top, width, height


def grab_window_rgba(hwnd: int) -> tuple[bytes, int, int]:
    """Capture window pixels as RGB bytes (top-down) via PrintWindow + BitBlt."""
    from ctypes import Structure, byref, c_ubyte, sizeof, windll
    from ctypes.wintypes import DWORD, LONG, UINT

    class BITMAPINFOHEADER(Structure):
        _fields_ = [
            ("biSize", DWORD),
            ("biWidth", LONG),
            ("biHeight", LONG),
            ("biPlanes", UINT),
            ("biBitCount", UINT),
            ("biCompression", DWORD),
            ("biSizeImage", DWORD),
            ("biXPelsPerMeter", LONG),
            ("biYPelsPerMeter", LONG),
            ("biClrUsed", DWORD),
            ("biClrImportant", DWORD),
        ]

    class BITMAPINFO(Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", DWORD * 3)]

    user32 = windll.user32
    gdi32 = windll.gdi32
    _left, _top, width, height = _window_rect(hwnd)

    hwnd_dc = user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        raise OSError(f"GetWindowDC failed for hwnd={hwnd}")
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
    old = gdi32.SelectObject(mem_dc, bmp)

    ok = user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
    if not ok:
        ok = user32.PrintWindow(hwnd, mem_dc, 0)
    if not ok:
        gdi32.BitBlt(mem_dc, 0, 0, width, height, hwnd_dc, 0, 0, SRCCOPY)

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    buf_len = width * height * 4
    buf = (c_ubyte * buf_len)()
    got = gdi32.GetDIBits(mem_dc, bmp, 0, height, byref(buf), byref(bmi), DIB_RGB_COLORS)

    gdi32.SelectObject(mem_dc, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem_dc)
    user32.ReleaseDC(hwnd, hwnd_dc)

    if not got:
        raise OSError(f"GetDIBits failed for hwnd={hwnd}")

    raw = bytes(buf)
    rgb = bytearray(width * height * 3)
    for i in range(width * height):
        b = raw[i * 4]
        g = raw[i * 4 + 1]
        r = raw[i * 4 + 2]
        rgb[i * 3] = r
        rgb[i * 3 + 1] = g
        rgb[i * 3 + 2] = b
    return bytes(rgb), width, height


class WindowsWindowCaptureProvider:
    """Grab a specific HWND / title_contains window on Windows."""

    name = "windows_window"

    def __init__(self, output_dir: Path | None = None, max_width: int = 1280) -> None:
        self.output_dir = output_dir or Path("out/captures")
        self.max_width = max_width

    def capture(self, target: CaptureTarget | None = None) -> ContextPacket:
        if sys.platform != "win32":
            raise RuntimeError("WindowsWindowCaptureProvider only runs on Windows")

        target = target or CaptureTarget(mode="window")
        hwnd, matched_title = resolve_hwnd(target)
        if hwnd is None:
            raise RuntimeError(
                "No window matched "
                f"title_contains={target.title_contains!r} hwnd={target.hwnd!r}. "
                "Set configs/capture.yaml window.title_contains to a substring of "
                "the window title (e.g. Notepad, Chrome)."
            )

        from PIL import Image

        rgb, width, height = grab_window_rgba(hwnd)
        img = Image.frombytes("RGB", (width, height), rgb)
        if img.width > self.max_width:
            ratio = self.max_width / img.width
            img = img.resize((self.max_width, int(img.height * ratio)))

        self.output_dir.mkdir(parents=True, exist_ok=True)
        path = self.output_dir / "window_capture.png"
        img.save(path)
        title = matched_title or (target.title_contains or str(hwnd))
        log.info(
            "window capture hwnd=%s title=%r -> %s (%sx%s) background=%s",
            hwnd,
            title,
            path,
            img.width,
            img.height,
            target.allow_background,
        )
        return ContextPacket(
            source=self.name,
            width=img.width,
            height=img.height,
            image_path=path,
            note=f"hwnd={hwnd}; title={title!r}; background={target.allow_background}",
            meta={
                "provider": self.name,
                "platform": sys.platform,
                "target_mode": "window",
                "hwnd": hwnd,
                "title": title,
                "title_contains": target.title_contains,
                "allow_background": target.allow_background,
            },
        )


def build_windows_window_provider(
    output_dir: Path, max_width: int
) -> WindowsWindowCaptureProvider | None:
    if sys.platform != "win32":
        return None
    return WindowsWindowCaptureProvider(output_dir=output_dir, max_width=max_width)
