from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from jarvis.config import repo_root
from jarvis.desktop.bridge import FULL_H, FULL_W, JarvisBridge

log = logging.getLogger(__name__)


def ui_root() -> Path:
    return Path(__file__).resolve().parent / "ui"


def _configure_ui_logging() -> Path:
    """File log so pythonw / hidden .vbs launches are debuggable."""
    log_dir = repo_root() / "out"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "jarvis-ui.log"
    root = logging.getLogger()
    if not any(
        isinstance(h, logging.FileHandler)
        and Path(getattr(h, "baseFilename", "")).resolve() == log_path.resolve()
        for h in root.handlers
    ):
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root.addHandler(fh)
        if root.level > logging.INFO:
            root.setLevel(logging.INFO)
    return log_path


def run_desktop() -> int:
    """
    Launch always-on-top JARVIS HUD.

    Stack: pywebview + local HTML/CSS/JS calling the existing Python jarvis
    capture/routing stubs. Chosen so Ferdinand’s Windows box stays on one
    Python venv without a separate Node/Electron toolchain.
    """
    log_path = _configure_ui_logging()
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
    window_kwargs = dict(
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
    try:
        window = webview.create_window(**window_kwargs)
    except TypeError:
        # Older pywebview without some kwargs — retry minimal safe set.
        window_kwargs.pop("text_select", None)
        window = webview.create_window(**window_kwargs)
    if window is None:
        print("pywebview failed to create the HUD window.", file=sys.stderr)
        return 1
    bridge.bind_window(window)

    def _activate_window() -> None:
        """Show/restore only — never evaluate_js from Timer threads (WebView2 COM crash)."""
        try:
            window.show()
        except Exception as exc:
            log.debug("window.show: %s", exc)
        try:
            restore = getattr(window, "restore", None)
            if callable(restore):
                restore()
        except Exception as exc:
            log.debug("window.restore: %s", exc)

    def _force_interactive() -> None:
        """Python-side failsafe if the boot overlay JS timer never fires."""
        try:
            # Serialized eval queue — never a raw Timer-thread evaluate_js.
            bridge._eval_js(
                "try {"
                "  window.jarvisForceInteractive && window.jarvisForceInteractive();"
                "} catch (e) {}"
            )
            # Unlock even if JS never responds (launch update must not hang forever).
            bridge.notify_boot_ready()
        except Exception as exc:
            log.debug("force interactive: %s", exc)

    def _on_ready() -> None:
        """First paint + retries — Desktop .vbs launch often needs a second focus."""
        try:
            _activate_window()
            # Staggered show/restore only (no evaluate_js). JS owns focus + boot unlock.
            for delay_ms in (200, 600, 1200):
                try:
                    threading.Timer(delay_ms / 1000.0, _activate_window).start()
                except Exception as exc:
                    log.debug("focus retry schedule: %s", exc)
            # Absolute unlock if JS BOOT_MAX_MS / bridge poll stalled (hidden .vbs).
            try:
                threading.Timer(5.5, _force_interactive).start()
            except Exception as exc:
                log.debug("force-interactive schedule: %s", exc)
            # Launch git fetch waits for notify_boot_ready (+ settle) — not a fixed
            # 2s-from-paint timer (that raced mid-boot and killed WebView2 silently).
            try:
                bridge.schedule_launch_update_check()
            except Exception as exc:
                log.debug("launch update schedule: %s", exc)
        except Exception:
            log.exception("HUD _on_ready failed (window kept open)")

    log.info("Starting JARVIS HUD (always on top); log=%s", log_path)
    # Private HTTP server: file:// + WebView2 is flaky for js_api when the
    # process is spawned from WScript with a hidden console.
    start_kwargs: dict = {
        "http_server": True,
        "debug": False,
        "private_mode": True,
    }
    if sys.platform == "win32":
        start_kwargs["gui"] = "edgechromium"
    try:
        webview.start(_on_ready, **start_kwargs)
    except TypeError:
        # Older pywebview may not accept private_mode / gui.
        try:
            webview.start(_on_ready, http_server=True, debug=False)
        except Exception as exc:
            log.exception("HUD crashed: %s", exc)
            print(f"JARVIS HUD crashed: {exc}\nSee {log_path}", file=sys.stderr)
            return 1
    except Exception as exc:
        log.exception("HUD crashed: %s", exc)
        print(f"JARVIS HUD crashed: {exc}\nSee {log_path}", file=sys.stderr)
        return 1
    # Normal return = window closed (user or native tear-down). Leave a breadcrumb
    # so silent WebView2 exits are visible in jarvis-ui.log.
    log.info("JARVIS HUD window closed (webview.start returned)")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_desktop())
