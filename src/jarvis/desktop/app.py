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
    # Framed window: easy_drag must stay False. On older EdgeChromium builds,
    # easy_drag=True can steal mousedown (native move loop) so SEND/MIC/collapse
    # never fire — especially noticeable when started from a hidden .vbs/.bat
    # with no console. text_select=True is required for the chat input.
    window = webview.create_window(
        title="JARVIS",
        url=str(index),
        width=FULL_W,
        height=FULL_H,
        on_top=True,
        resizable=True,
        background_color="#03080f",
        frameless=False,
        easy_drag=False,
        text_select=True,
        focus=True,
        js_api=bridge,
    )
    bridge.bind_window(window)

    def _on_ready() -> None:
        """Activate + focus after start (hidden VBS parent often skips activation)."""
        try:
            window.show()
        except Exception as exc:
            log.debug("window.show: %s", exc)
        try:
            window.restore()
        except Exception as exc:
            log.debug("window.restore: %s", exc)
        try:
            window.evaluate_js(
                "try { document.body && document.body.focus(); "
                "var i=document.getElementById('input'); if(i) i.focus(); "
                "window.jarvisBridgeReady && window.jarvisBridgeReady(); } catch (e) {}"
            )
        except Exception as exc:
            log.debug("focus evaluate_js: %s", exc)

    log.info("Starting JARVIS HUD (always on top)")
    # Private HTTP server: file:// + WebView2 is flaky for js_api when the
    # process is spawned from WScript with a hidden console.
    webview.start(_on_ready, http_server=True, debug=False)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_desktop())
