from __future__ import annotations

import faulthandler
import logging
import subprocess
import sys
import threading
from pathlib import Path

from jarvis import __version__ as jarvis_version
from jarvis.config import repo_root
from jarvis.desktop.bridge import FULL_H, FULL_W, JarvisBridge
from jarvis.win_subprocess import hidden_subprocess_kwargs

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


def _git_head(root: Path) -> str:
    """Best-effort short HEAD for stale-install diagnosis (Desktop icon vs repo CLI)."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
            **hidden_subprocess_kwargs(),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception as exc:
        log.debug("git rev-parse failed: %s", exc)
    return "unknown"


def _log_boot_identity(log_path: Path) -> None:
    """
    Prove which checkout/venv is running.

    Desktop JARVIS.lnk can point at an older clone or pre-pull tree; without this
    line, jarvis-ui.log looks identical for stale vs current installs.
    """
    root = repo_root()
    try:
        import jarvis as jarvis_pkg

        jarvis_file = Path(jarvis_pkg.__file__ or "").resolve()
    except Exception:
        jarvis_file = Path("unknown")
    log.info(
        "HUD boot identity version=%s git=%s repo=%s jarvis=%s python=%s "
        "exe=%s platform=%s log=%s",
        jarvis_version,
        _git_head(root),
        root,
        jarvis_file,
        sys.version.split()[0],
        sys.executable,
        sys.platform,
        log_path,
    )


def run_desktop() -> int:
    """
    Launch always-on-top JARVIS HUD.

    Stack: pywebview + local HTML/CSS/JS calling the existing Python jarvis
    capture/routing stubs. Chosen so Ferdinand’s Windows box stays on one
    Python venv without a separate Node/Electron toolchain.
    """
    # Native crash breadcrumbs even when pythonw swallows stderr (Desktop .vbs).
    try:
        faulthandler.enable(all_threads=True)
    except Exception:
        pass

    log_path = _configure_ui_logging()
    _log_boot_identity(log_path)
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

    # Cap js_api attribute walk depth (pywebview ≥5.4 / master #1838). Older
    # builds ignore unknown settings keys; still safe as a belt-and-suspenders
    # guard if a public Window ref ever lands on the bridge again.
    try:
        webview.settings["JS_API_MAX_DEPTH"] = 5
    except Exception as exc:
        log.debug("webview.settings JS_API_MAX_DEPTH: %s", exc)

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
    # Bind after create; store as bridge._window (private) so js_api discovery
    # does not recurse into Window.native (AccessibilityObject spam).
    bridge.bind_window(window)

    exit_reason = {"value": "webview.start returned (no close event)"}

    def _on_closing() -> None:
        exit_reason["value"] = "window closing event"
        log.info("HUD window closing (pywebview events.closing)")

    def _on_closed() -> None:
        exit_reason["value"] = "window closed event"
        log.info("HUD window closed (pywebview events.closed)")

    try:
        window.events.closing += _on_closing
    except Exception as exc:
        log.debug("events.closing hook: %s", exc)
    try:
        window.events.closed += _on_closed
    except Exception as exc:
        log.debug("events.closed hook: %s", exc)

    def _activate_window() -> None:
        """Show/restore once from the GUI ready callback — never from Timer threads."""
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
        """
        Python-side failsafe if the boot overlay JS timer never fires.

        Intentionally does NOT call evaluate_js — Timer-thread / mid-boot COM
        against WebView2 caused silent native exits. JS has BOOT_MAX_MS; we only
        unlock the Python gate so launch-update cannot hang forever.
        """
        try:
            log.info("HUD force-interactive failsafe (no evaluate_js)")
            bridge.notify_boot_ready(source="python-failsafe")
        except Exception as exc:
            log.debug("force interactive: %s", exc)

    def _on_ready() -> None:
        """First paint — single show/restore; JS owns focus + boot unlock."""
        try:
            log.info("HUD webview ready (first paint)")
            _activate_window()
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
    log.info(
        "JARVIS HUD window closed (webview.start returned); reason=%s",
        exit_reason["value"],
    )
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run_desktop())
