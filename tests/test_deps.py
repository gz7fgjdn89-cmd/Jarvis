from jarvis.desktop.deps import ensure_windows_speech_deps, missing_speech_modules


def test_missing_speech_modules_lists_absent(monkeypatch):
    import importlib.util

    real_find = importlib.util.find_spec

    def fake_find(name, *args, **kwargs):
        if name in {"sounddevice", "speech_recognition"}:
            return None
        return real_find(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find)
    missing = missing_speech_modules()
    assert "sounddevice" in missing
    assert "speech_recognition" in missing


def test_ensure_skips_pip_when_present(monkeypatch):
    monkeypatch.setattr(
        "jarvis.desktop.deps.missing_speech_modules", lambda: []
    )
    called = {"pip": False}

    def fake_run(*_a, **_k):
        called["pip"] = True
        raise AssertionError("pip should not run")

    monkeypatch.setattr("jarvis.desktop.deps.subprocess.run", fake_run)
    result = ensure_windows_speech_deps()
    assert result["ok"] is True
    assert result["installed"] is False
    assert called["pip"] is False


def test_ensure_runs_pip_for_missing(monkeypatch, tmp_path):
    states = {"n": 0}

    def fake_missing():
        states["n"] += 1
        # First call: missing; after pip: present
        return ["sounddevice"] if states["n"] == 1 else []

    monkeypatch.setattr("jarvis.desktop.deps.missing_speech_modules", fake_missing)

    class Proc:
        returncode = 0
        stdout = "ok"
        stderr = ""

    monkeypatch.setattr(
        "jarvis.desktop.deps.subprocess.run", lambda *_a, **_k: Proc()
    )
    result = ensure_windows_speech_deps(root=tmp_path, extras="windows")
    assert result["ok"] is True
    assert result["installed"] is True
    assert "windows" in result["message"]
