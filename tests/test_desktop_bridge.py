from jarvis.desktop.bridge import JarvisBridge, _watching_label
from jarvis.desktop.status import StatusBus


def test_status_bus():
    bus = StatusBus()
    seen: list[str] = []
    bus.on_change(seen.append)
    bus.set("Watching desktop…")
    assert bus.text == "Watching desktop…"
    assert seen[-1] == "Watching desktop…"


def test_watching_label_window_and_desktop():
    assert _watching_label("full", None) == "Watching desktop…"
    assert "Notepad" in _watching_label("window", "Notepad")


def test_smoke_turn_updates_status_and_routes():
    bridge = JarvisBridge(window=None)
    result = bridge.run_smoke_turn("watch desktop")
    assert result["ok"] is True
    assert result["lane"] == "local"
    assert "Lane:" in result["reply"]
    assert bridge.get_status() == "Idle"


def test_smoke_turn_grok_keyword_triggers_outsource_note():
    bridge = JarvisBridge(window=None)
    result = bridge.run_smoke_turn("please ask grok")
    assert "Outsource" in result["reply"] or "specialist" in result["reply"].lower()
    assert bridge.get_status() == "Idle"


def test_collapse_expand_without_window():
    bridge = JarvisBridge(window=None)
    assert bridge.collapse()["collapsed"] is True
    assert bridge.expand()["collapsed"] is False


def test_speak_and_listen_return_to_idle():
    bridge = JarvisBridge(window=None)
    bridge.speech = type(bridge.speech)(
        {"tts": {"provider": "stub"}, "stt": {"provider": "stub"}}
    )
    assert bridge.speak("Good evening")["stub"] is True
    assert bridge.get_status() == "Idle"
    assert bridge.listen()["stub"] is True
    assert bridge.get_status() == "Idle"


def test_apply_updates_asks_before_dirty(monkeypatch):
    bridge = JarvisBridge(window=None)

    def fake_apply(**kwargs):
        assert kwargs.get("confirm_dirty") is False
        return {
            "ok": False,
            "behind": True,
            "dirty": True,
            "needs_confirm": True,
            "updated": False,
            "message": "Local changes present — confirm before updating.",
        }

    monkeypatch.setattr("jarvis.desktop.bridge.apply_updates", fake_apply)
    result = bridge.apply_updates(confirm_dirty=False)
    assert result["needs_confirm"] is True
    assert result["restarting"] is False
    assert bridge.get_status() == "Confirm update"


def test_on_launch_update_check_can_skip(monkeypatch):
    bridge = JarvisBridge(window=None)
    bridge._cfgs["desktop"] = {"check_updates_on_launch": False}
    result = bridge.on_launch_update_check()
    assert result["skipped"] is True


def test_shortcut_paths_exist():
    from jarvis.desktop.shortcut import launcher_paths

    paths = launcher_paths()
    assert paths["bat"].exists()
    assert paths["vbs"].exists()
    assert paths["ico"].exists()
    assert paths["install_ps1"].exists()


def test_windows_launcher_scripts_are_ascii():
    """PowerShell 5.1 chokes on smart quotes / em-dashes in .ps1 files."""
    from jarvis.desktop.shortcut import launcher_paths

    paths = launcher_paths()
    for key in ("bat", "vbs", "install_ps1"):
        data = paths[key].read_bytes()
        assert data[:3] != b"\xef\xbb\xbf", f"{key} has UTF-8 BOM"
        non_ascii = [b for b in data if b > 127]
        assert not non_ascii, f"{key} has non-ASCII bytes: {non_ascii[:8]!r}"
