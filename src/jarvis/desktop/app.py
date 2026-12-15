from __future__ import annotations

import logging
import sys
from pathlib import Path

from jarvis.desktop.bridge import FULL_H, FULL_W, JarvisBridge

log = logging.getLogger(__name__)


def ui_root() -> Path:
    return Path(__file__).resolve().parent / "ui"


def run_desktop() -> int:
    """
    Launch always-on-top JARVIS HUD.

    Stack: pywebview + local HTML/CSS/JS calling the existing Python jarvis
    capture/routing stubs. Chosen so Ferdinand’s Windows box stays on one
    Python venv without a separate Node/Electron toolchain.
    """
    try:
        import webview
    except ImportError:
        print(
            "Desktop UI needs pywebview. Install with:\n"
            "  pip install -e \".[desktop]\"\n"
            "On Windows, Edge WebView2 is usually already present.",
            file=sys.stderr,
        )
        return 1

    index = ui_root() / "index.html"
    if not index.exists():
        print(f"Missing UI file: {index}", file=sys.stderr)
        return 1

    bridge = JarvisBridge()
    window = webview.create_window(
        title="JARVIS",
        url=index.as_uri(),
        width=FULL_W,
        height=FULL_H,
        on_top=True,
        resizable=True,
        background_color="#03080f",
        frameless=False,
        easy_drag=True,
        js_api=bridge,
    )
    bridge.bind_window(window)

    log.info("Starting JARVIS HUD (always on top)")
    webview.start(debug=False)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_desktop())
