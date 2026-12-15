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
