from jarvis.desktop.bridge import JarvisBridge, _watching_label, is_screen_ask
from jarvis.desktop.status import StatusBus


def test_status_bus():
    bus = StatusBus()
    seen: list[str] = []
    bus.on_change(seen.append)
    bus.set("Watching…")
    assert bus.text == "Watching…"
    assert seen[-1] == "Watching…"


def test_watching_label_window_and_desktop():
    assert _watching_label("full", None) == "Watching…"
    assert "Notepad" in _watching_label("window", "Notepad")


def test_is_screen_ask():
    assert is_screen_ask("") is True
    assert is_screen_ask("what's on screen?") is True
    assert is_screen_ask("describe this") is True
    assert is_screen_ask("hello jarvis") is False


def test_smoke_turn_updates_status_and_routes(monkeypatch):
    # Keep this unit test offline: no VLM probe / escalation.
    monkeypatch.setattr(
        "jarvis.routing.local_vlm.probe_url",
        lambda *_a, **_k: False,
    )
    bridge = JarvisBridge(window=None)
    # Force stub local for deterministic lane in CI
    bridge._cfgs["routing"] = {
        **(bridge._cfgs.get("routing") or {}),
        "local": {"provider": "stub", "vlm_model": "qwen3-vl:4b"},
        "escalate_on_low_confidence": False,
    }
    bridge._cfgs["capture"] = {**(bridge._cfgs.get("capture") or {}), "provider": "stub"}
    result = bridge.run_smoke_turn("hello")
    assert result["ok"] is True
    assert result["lane"] == "local"
    assert "Lane:" in result["reply"]
    assert bridge.get_status() == "Idle"


def test_screen_ask_upgrades_stub_to_auto(monkeypatch):
    seen: dict[str, str] = {}

    class FakeRouter:
        def __init__(self, cfg, *, on_status=None):
            seen["local_provider"] = str((cfg.get("local") or {}).get("provider"))
            seen["has_on_status"] = on_status is not None

        def decide(self, packet, workflow_id="describe"):
            from jarvis.core.types import RouteDecision

            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason="test",
                confidence=0.9,
                summary="test description",
            )

    monkeypatch.setattr("jarvis.desktop.bridge.RoutingOrchestrator", FakeRouter)
    bridge = JarvisBridge(window=None)
    bridge._cfgs["capture"] = {"provider": "stub", "default_target": "full", "output_dir": "out/captures"}
    bridge._cfgs["routing"] = {
        "local": {"provider": "stub"},
        "escalate_on_low_confidence": False,
    }
    result = bridge.run_smoke_turn("what's on screen?")
    assert result["ok"] is True
    assert result["screen_ask"] is True
    assert seen["local_provider"] == "auto"
    assert seen["has_on_status"] is True
    assert "test description" in result["reply"]
    assert "You said:" not in result["reply"]


def test_screen_ask_truncates_verbose_describe(monkeypatch):
    verbose = " ".join(
        ["The screen shows the same browser panel with identical toolbars again."] * 40
    )

    class FakeRouter:
        def __init__(self, cfg, *, on_status=None):
            pass

        def decide(self, packet, workflow_id="describe"):
            from jarvis.core.types import RouteDecision

            return RouteDecision(
                lane="local",
                workflow_id=workflow_id,
                reason="test",
                confidence=0.9,
                summary=verbose,
            )

    monkeypatch.setattr("jarvis.desktop.bridge.RoutingOrchestrator", FakeRouter)
    bridge = JarvisBridge(window=None)
    bridge._cfgs["capture"] = {
        "provider": "stub",
        "default_target": "full",
        "output_dir": "out/captures",
    }
    bridge._cfgs["routing"] = {
        "local": {"provider": "stub"},
        "escalate_on_low_confidence": False,
    }
    result = bridge.run_smoke_turn("whats on my screen")
    assert result["ok"] is True
    # Description body (before Lane/Note) stays HUD-short.
    body = result["reply"].split("Lane:")[0]
    assert len(body) <= 420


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


def test_async_turn_accepts_immediately(monkeypatch):
    bridge = JarvisBridge(window=None)
    seen: list[dict] = []

    def fake_turn(text=""):
        return {"ok": True, "reply": "hi", "status": "Idle"}

    monkeypatch.setattr(bridge, "run_smoke_turn", fake_turn)
    # Capture evaluate path without a real window.
    monkeypatch.setattr(bridge, "_eval_js", lambda expr: seen.append({"expr": expr}))
    accepted = bridge.run_smoke_turn_async("hello")
    assert accepted["accepted"] is True
    # Give the daemon thread a moment.
    import time

    time.sleep(0.08)
    assert seen, "expected jarvisOnTurn evaluate_js"


def test_apply_updates_rejects_reentrant(monkeypatch):
    bridge = JarvisBridge(window=None)
    calls = {"n": 0}
    release = __import__("threading").Event()

    def slow_apply(**kwargs):
        calls["n"] += 1
        release.wait(2.0)
        return {
            "ok": True,
            "behind": False,
            "updated": False,
            "message": "Already up to date",
        }

    monkeypatch.setattr("jarvis.desktop.bridge.apply_updates", slow_apply)
    # Claim as if an apply is in flight.
    assert bridge._claim_update() is True
    second = bridge.apply_updates(confirm_dirty=False)
    assert second["ok"] is False
    assert "already in progress" in second["message"].lower()
    bridge._release_update()
    release.set()


def test_apply_updates_async_serializes(monkeypatch):
    import time

    bridge = JarvisBridge(window=None)
    results: list[dict] = []
    started = __import__("threading").Event()
    release = __import__("threading").Event()

    def slow_apply(**kwargs):
        started.set()
        release.wait(2.0)
        return {
            "ok": True,
            "behind": False,
            "updated": False,
            "needs_confirm": False,
            "message": "Already up to date",
        }

    monkeypatch.setattr("jarvis.desktop.bridge.apply_updates", slow_apply)
    monkeypatch.setattr(
        bridge, "_push_js", lambda cb, result: results.append({"cb": cb, "result": result})
    )
    a1 = bridge.apply_updates_async(False)
    assert a1["accepted"] is True
    assert started.wait(1.0)
    # Second apply while _updating is claimed by the first job once it enters apply_updates.
    # Wait until first job has claimed.
    deadline = time.time() + 1.0
    while time.time() < deadline and not bridge._updating:
        time.sleep(0.01)
    a2 = bridge.apply_updates_async(False)
    assert a2["accepted"] is False or a2.get("busy")
    release.set()
    deadline = time.time() + 2.0
    while time.time() < deadline and not results:
        time.sleep(0.02)
    assert results and results[0]["cb"] == "jarvisOnUpdateApply"


def test_listen_async_pushes_callback(monkeypatch):
    import time

    bridge = JarvisBridge(window=None)
    seen: list[dict] = []
    monkeypatch.setattr(
        bridge,
        "listen",
        lambda: {"ok": True, "stub": True, "text": "", "message": "stub"},
    )
    monkeypatch.setattr(
        bridge, "_push_js", lambda cb, result: seen.append({"cb": cb, "result": result})
    )
    accepted = bridge.listen_async()
    assert accepted["accepted"] is True
    deadline = time.time() + 2.0
    while time.time() < deadline and not seen:
        time.sleep(0.02)
    assert seen and seen[0]["cb"] == "jarvisOnListen"


def test_ping_reports_bridge_health():
    bridge = JarvisBridge(window=None)
    assert bridge.ping()["ok"] is True


def test_shortcut_paths_exist():
    from jarvis.desktop.shortcut import launcher_paths

    paths = launcher_paths()
    assert paths["bat"].exists()
    assert paths["vbs"].exists()
    assert paths["ico"].exists()
    assert paths["install_vbs"].exists()
    assert paths["install_ps1"].exists()


def test_windows_launcher_scripts_are_ascii():
    """cmd / WScript / legacy PS1 all stay ASCII (no smart quotes / em-dashes)."""
    from jarvis.desktop.shortcut import launcher_paths

    paths = launcher_paths()
    for key in ("bat", "vbs", "install_vbs", "install_ps1"):
        data = paths[key].read_bytes()
        assert data[:3] != b"\xef\xbb\xbf", f"{key} has UTF-8 BOM"
        non_ascii = [b for b in data if b > 127]
        assert not non_ascii, f"{key} has non-ASCII bytes: {non_ascii[:8]!r}"


def test_shortcut_installer_avoids_powershell():
    from pathlib import Path

    src = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "jarvis"
        / "desktop"
        / "shortcut.py"
    )
    text = src.read_text(encoding="utf-8")
    # Primary install path must be WScript / VBS, never invoke powershell.exe.
    assert "_install_via_com" in text
    assert "wscript" in text.lower()
    assert '"powershell"' not in text
    assert "'powershell'" not in text
    assert "powershell.exe" not in text.lower()
