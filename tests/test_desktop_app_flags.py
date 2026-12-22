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
    # Stale Desktop .lnk diagnosis — which editable install the icon runs.
    assert "identity probe" in text
    assert "jarvis.__file__" in text
    assert "rev-parse" in text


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
    assert 'id="task-progress"' in html
    assert 'id="task-detail"' in html
    assert "get_task_progress" in js
    assert "isTaskStatusAsk" in js
    assert "jarvisOnTaskProgress" in js
    assert "showDesktopConfirm" in js
    assert "confirm_desktop_action" in js
    assert "force-interactive" in app_py or "_force_interactive" in app_py
    assert "schedule_launch_update_check" in app_py
    assert "notify_boot_ready" in app_py or "notify_boot_ready" in js
    assert "notifyBootReady" in js or "notify_boot_ready" in js
    assert "JARVIS HUD window closed" in app_py
    assert "HUD boot identity" in app_py
    assert "faulthandler" in app_py
    assert "events.closing" in app_py or "events.closed" in app_py
    # Focus/show must NOT be Timer-retried; force path must NOT evaluate_js
    # (Timer-thread / mid-boot COM → silent WebView2 exit or freeze).
    assert "_activate_window" in app_py
    assert "window.evaluate_js(" not in app_py
    assert "bridge._eval_js(" not in app_py
    assert "for delay_ms in" not in app_py
    assert "schedule_ui_restart" not in app_py  # restart lives in updater
    # js_api must not hold a public Window ref (AccessibilityObject recursion spam).
    assert "JS_API_MAX_DEPTH" in app_py
    bridge_py = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "jarvis"
        / "desktop"
        / "bridge.py"
    ).read_text(encoding="utf-8")
    assert "self._window" in bridge_py
    assert "self.window =" not in bridge_py
    # Boot must not await sync/heavy bridge calls; brain/Ollama stay off js_api thread.
    assert "withTimeout" in js
    assert "run_smoke_turn_async" in js
    assert "await bridge.run_smoke_turn(" not in js
    assert "await bridge.on_launch_update_check(" not in js
    assert "await bridge.speak(" not in js
    # Brief Jarvis voice: prefer bridge `spoken`, never narrate full reply.
    assert "lineToSpeak" in js
    assert "result.spoken" in js
    assert "speak_status_cues" in js
    assert "Searching the web." in js
    assert ".slice(0, 400)" not in js
    assert "await bridge.listen()" not in js
    assert "await bridge.check_for_updates()" not in js
    assert "await bridge.apply_updates(" not in js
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


def test_check_local_inference_ps1_is_ascii():
    """PowerShell 5.1 chokes on UTF-8 em-dashes / smart quotes without BOM."""
    ps1 = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "check-local-inference.ps1"
    )
    data = ps1.read_bytes()
    assert data[:3] != b"\xef\xbb\xbf"
    non_ascii = [b for b in data if b > 127]
    assert not non_ascii, f"non-ASCII bytes: {non_ascii[:12]!r}"
    text = data.decode("ascii")
    assert 'Write-Host "Ollama @ $OllamaHost"' in text
    assert "ASCII-only" in text
