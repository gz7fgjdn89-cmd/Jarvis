"""Guardrails for HUD window flags that broke clicks under .vbs launch."""

from pathlib import Path


def test_app_py_disables_easy_drag_and_enables_text_select():
    src = Path(__file__).resolve().parents[1] / "src" / "jarvis" / "desktop" / "app.py"
    text = src.read_text(encoding="utf-8")
    assert "easy_drag=False" in text
    assert "text_select=True" in text
    assert "http_server=True" in text
    assert "private_mode" in text
    assert "edgechromium" in text
    assert "jarvis-ui.log" in text
    # Must not reintroduce the click-stealing kwarg (ignore comments).
    assert "easy_drag=True," not in text and "easy_drag = True" not in text


def test_launcher_bat_logs_and_prefers_pythonw():
    bat = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "launch-jarvis.bat"
    )
    text = bat.read_text(encoding="ascii")
    assert "pythonw.exe" in text
    assert "jarvis-launch.log" in text
    assert "Git\\cmd" in text
    assert "Git\\bin" in text
    assert "jarvis.desktop.deps" in text
    assert "%PY%" in text  # deps / retry always use console python.exe


def test_launcher_vbs_prepends_git_path():
    vbs = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "launch-jarvis.vbs"
    )
    text = vbs.read_text(encoding="ascii")
    assert "Git\\cmd" in text
    assert "PATH" in text
    assert "launch-jarvis.bat" in text


def test_boot_overlay_markup_and_guards():
    root = Path(__file__).resolve().parents[1] / "src" / "jarvis" / "desktop" / "ui"
    html = (root / "index.html").read_text(encoding="utf-8")
    css = (root / "styles.css").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")
    app_py = (
        Path(__file__).resolve().parents[1] / "src" / "jarvis" / "desktop" / "app.py"
    ).read_text(encoding="utf-8")
    assert 'id="boot-overlay"' in html
    assert 'class="booting"' in html
    assert "boot-reactor" in css
    assert "body.booting" in css
    assert "body:not(.booting)" in css
    assert "requireInteractive" in js
    assert "BOOT_MIN_MS" in js
    assert "BOOT_MAX_MS" in js
    assert "jarvisForceInteractive" in js
    assert "finishBootOverlay" in js
    assert "bootOverlay.style.display" in js or 'display = "none"' in js
    assert "Analyzing…" in js
    assert 'id="desktop-confirm"' in html
    assert "showDesktopConfirm" in js
    assert "confirm_desktop_action" in js
    assert "focus retry" in app_py or "Timer" in app_py
    assert "jarvisBridgeReady" in app_py
    assert "jarvisForceInteractive" in app_py
    assert "force-interactive" in app_py or "_force_interactive" in app_py
    assert "schedule_ui_restart" not in app_py  # restart lives in updater
    updater = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "jarvis"
        / "desktop"
        / "updater.py"
    ).read_text(encoding="utf-8")
    assert "launch-jarvis.vbs" in updater
    assert "console_python" in updater
    assert "resolve_git_exe" in updater
