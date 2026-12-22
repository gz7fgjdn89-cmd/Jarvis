"""Windows CREATE_NO_WINDOW helper — keeps HUD child consoles off-screen."""

from __future__ import annotations

import subprocess
from pathlib import Path

from jarvis.win_subprocess import (
    WIN_CREATE_NEW_PROCESS_GROUP,
    WIN_CREATE_NO_WINDOW,
    WIN_DETACHED_PROCESS,
    hidden_creationflags,
    hidden_subprocess_kwargs,
)


def test_hidden_kwargs_empty_on_posix(monkeypatch):
    monkeypatch.setattr("jarvis.win_subprocess.sys.platform", "linux")
    assert hidden_creationflags() == 0
    assert hidden_subprocess_kwargs() == {}
    assert hidden_subprocess_kwargs(detached=True) == {}


def test_hidden_kwargs_create_no_window_on_win32(monkeypatch):
    monkeypatch.setattr("jarvis.win_subprocess.sys.platform", "win32")
    flags = hidden_creationflags()
    assert flags & WIN_CREATE_NO_WINDOW
    assert flags & WIN_DETACHED_PROCESS == 0
    kw = hidden_subprocess_kwargs()
    assert kw["creationflags"] & WIN_CREATE_NO_WINDOW


def test_hidden_kwargs_detached_includes_no_window(monkeypatch):
    monkeypatch.setattr("jarvis.win_subprocess.sys.platform", "win32")
    flags = hidden_creationflags(detached=True)
    assert flags & WIN_CREATE_NO_WINDOW
    assert flags & WIN_DETACHED_PROCESS
    assert flags & WIN_CREATE_NEW_PROCESS_GROUP


def test_speech_play_mp3_hides_powershell(monkeypatch, tmp_path: Path):
    from jarvis.desktop.speech import SpeechIO

    captured: dict = {}

    def fake_run(*_a, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(["powershell"], 0, "", "")

    monkeypatch.setattr("jarvis.desktop.speech.sys.platform", "win32")
    monkeypatch.setattr(
        "jarvis.win_subprocess.hidden_subprocess_kwargs",
        lambda **_k: {"creationflags": WIN_CREATE_NO_WINDOW},
    )
    monkeypatch.setattr(subprocess, "run", fake_run)
    mp3 = tmp_path / "line.mp3"
    mp3.write_bytes(b"ID3")
    SpeechIO({"tts": {"provider": "stub"}})._play_mp3(mp3)
    assert captured.get("creationflags", 0) & WIN_CREATE_NO_WINDOW
    assert captured.get("capture_output") is True


def test_updater_default_run_hides_console_on_windows(monkeypatch, tmp_path: Path):
    from jarvis.desktop.updater import _default_run

    captured: dict = {}

    def fake_run(argv, **kwargs):
        captured["argv"] = list(argv)
        captured.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    monkeypatch.setattr(
        "jarvis.desktop.updater.hidden_subprocess_kwargs",
        lambda **_k: {"creationflags": WIN_CREATE_NO_WINDOW},
    )
    monkeypatch.setattr("jarvis.desktop.updater.subprocess.run", fake_run)
    _default_run(["git", "status"], tmp_path)
    assert captured.get("creationflags", 0) & WIN_CREATE_NO_WINDOW
    assert captured.get("capture_output") is True


def test_deps_pip_hides_console_on_windows(monkeypatch, tmp_path: Path):
    from jarvis.desktop.deps import ensure_windows_speech_deps

    captured: dict = {}
    states = {"n": 0}

    def fake_missing():
        states["n"] += 1
        return ["sounddevice"] if states["n"] == 1 else []

    def fake_run(*_a, **kwargs):
        captured.update(kwargs)

        class Proc:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Proc()

    monkeypatch.setattr("jarvis.desktop.deps.missing_speech_modules", fake_missing)
    monkeypatch.setattr(
        "jarvis.desktop.deps.hidden_subprocess_kwargs",
        lambda **_k: {"creationflags": WIN_CREATE_NO_WINDOW},
    )
    monkeypatch.setattr("jarvis.desktop.deps.subprocess.run", fake_run)
    result = ensure_windows_speech_deps(root=tmp_path, extras="windows")
    assert result["ok"] is True
    assert captured.get("creationflags", 0) & WIN_CREATE_NO_WINDOW


def test_vm_controller_default_run_hides_docker_console(monkeypatch):
    from jarvis.tools.vm_controller import _default_run

    captured: dict = {}

    def fake_run(argv, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(
        "jarvis.tools.vm_controller.hidden_subprocess_kwargs",
        lambda **_k: {"creationflags": WIN_CREATE_NO_WINDOW},
    )
    monkeypatch.setattr("jarvis.tools.vm_controller.subprocess.run", fake_run)
    _default_run(["docker", "ps"], timeout=5)
    assert captured.get("creationflags", 0) & WIN_CREATE_NO_WINDOW


def test_hud_git_and_restart_sources_use_hidden_helper():
    root = Path(__file__).resolve().parents[1] / "src" / "jarvis"
    speech = (root / "desktop" / "speech.py").read_text(encoding="utf-8")
    updater = (root / "desktop" / "updater.py").read_text(encoding="utf-8")
    app = (root / "desktop" / "app.py").read_text(encoding="utf-8")
    deps = (root / "desktop" / "deps.py").read_text(encoding="utf-8")
    vm = (root / "tools" / "vm_controller.py").read_text(encoding="utf-8")
    ollama = (root / "routing" / "ollama_lifecycle.py").read_text(encoding="utf-8")
    assert "hidden_subprocess_kwargs" in speech
    assert "powershell" in speech
    assert "hidden_subprocess_kwargs" in updater
    assert "detached=sys.platform == \"win32\"" in updater
    assert "hidden_subprocess_kwargs" in app
    assert "hidden_subprocess_kwargs" in deps
    assert "hidden_subprocess_kwargs" in vm
    assert "hidden_subprocess_kwargs(detached=True)" in ollama
