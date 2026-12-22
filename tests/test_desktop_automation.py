from jarvis.desktop.automation import (
    DesktopAutomation,
    DesktopSafetyGate,
    StubBackend,
)
from jarvis.desktop.bridge import JarvisBridge
from jarvis.desktop.intent import (
    is_cancel_utterance,
    is_confirm_utterance,
    parse_desktop_intent,
)


def test_parse_type_in_chrome():
    intent = parse_desktop_intent('type "hello world" in chrome')
    assert intent is not None
    assert intent.action == "type_text"
    assert intent.text == "hello world"
    assert intent.window_title == "Chrome"


def test_parse_search_for():
    intent = parse_desktop_intent("search for cats in browser")
    assert intent is not None
    assert intent.action == "search"
    assert intent.text == "cats"
    assert intent.window_title == "Chrome"


def test_parse_focus_and_click():
    focus = parse_desktop_intent("focus edge")
    assert focus is not None and focus.action == "focus_window"
    assert focus.window_title == "Edge"
    click = parse_desktop_intent("click at 120, 340")
    assert click is not None and click.action == "click"
    assert click.x == 120 and click.y == 340
    bar = parse_desktop_intent("click address bar")
    assert bar is not None and bar.heuristic == "address_bar"


def test_parse_ignores_describe_chat():
    assert parse_desktop_intent("what's on screen?") is None
    assert parse_desktop_intent("hello jarvis") is None
    assert parse_desktop_intent("describe the browser") is None


def test_confirm_and_cancel_utterances():
    assert is_confirm_utterance("confirm")
    assert is_confirm_utterance("Yes")
    assert is_confirm_utterance("approve")
    assert is_confirm_utterance("go ahead")
    assert not is_confirm_utterance("confirm this on screen")
    assert not is_confirm_utterance("type confirm in chrome")
    assert is_cancel_utterance("cancel")
    assert is_cancel_utterance("never mind")
    assert not is_cancel_utterance("cancel my flight plan")


def test_dry_run_type_and_search():
    backend = StubBackend()
    auto = DesktopAutomation(
        {"desktop": {"dry_run": True, "require_confirm": True, "enabled": True}},
        backend=backend,
    )
    typed = auto.execute(parse_desktop_intent('type "hi" in chrome'))
    assert typed.ok and typed.dry_run
    assert "[DRY-RUN]" in typed.message
    assert any(c["op"] == "type_text" for c in backend.calls)

    searched = auto.execute(parse_desktop_intent("search for pandas"))
    assert searched.ok and searched.dry_run
    ops = [c["op"] for c in backend.calls]
    assert "focus_window" in ops
    assert "hotkey" in ops


def test_require_confirm_blocks_live_until_confirmed():
    backend = StubBackend()
    auto = DesktopAutomation(
        {
            "desktop": {
                "dry_run": False,
                "require_confirm": True,
                "enabled": True,
                "allowlisted_actions": [
                    "focus_window",
                    "type_text",
                    "click",
                    "search",
                    "hotkey",
                ],
            }
        },
        backend=backend,
    )
    intent = parse_desktop_intent('type "secret" in notepad')
    pending = auto.execute(intent, confirmed=False)
    assert pending.needs_confirm is True
    assert pending.ok is True
    # No live type yet (backend may still be stub — count type calls before confirm).
    types_before = sum(1 for c in backend.calls if c["op"] == "type_text")
    done = auto.execute(intent, confirmed=True)
    assert done.ok and not done.needs_confirm
    types_after = sum(1 for c in backend.calls if c["op"] == "type_text")
    assert types_after > types_before


def test_blocks_win_hotkey_privilege():
    gate = DesktopSafetyGate(
        {
            "dry_run": False,
            "require_confirm": False,
            "block_privilege_escalation": True,
            "allowlisted_actions": ["hotkey"],
        }
    )
    rejected = gate.check("hotkey", confirmed=True, hotkeys=("win", "x"))
    assert rejected is not None
    assert rejected.ok is False
    assert "privilege" in rejected.message.lower() or "Blocked" in rejected.message


def test_bridge_routes_type_without_capture(monkeypatch):
    bridge = JarvisBridge(window=None)
    bridge._cfgs["safety"] = {
        "desktop": {
            "enabled": True,
            "dry_run": True,
            "require_confirm": True,
        }
    }
    result = bridge.run_smoke_turn('type "hello" on my windows desktop')
    assert result["ok"] is True
    assert result["desktop_action"] is True
    assert result["lane"] == "desktop"
    assert "DRY-RUN" in result["reply"] or "type" in result["reply"].lower()
    # Dry-run holds pending so chat confirm is not routed to describe.
    assert result.get("needs_confirm") is True
    assert bridge._pending_desktop is not None


def test_dry_run_confirm_does_not_describe(monkeypatch):
    """Bug: after [DRY-RUN] type_text, typing confirm must not run VLM/describe."""
    bridge = JarvisBridge(window=None)
    bridge._cfgs["safety"] = {
        "desktop": {
            "enabled": True,
            "dry_run": True,
            "require_confirm": True,
        }
    }
    # Force stub routing so a mistaken describe path would still be detectable.
    bridge._cfgs["routing"] = {
        "local": {"provider": "stub"},
        "escalate_on_low_confidence": False,
    }
    bridge._cfgs["capture"] = {
        "provider": "stub",
        "default_target": "full",
        "output_dir": "out/captures",
    }
    first = bridge.run_smoke_turn('type "hello" on my windows desktop')
    assert first["desktop_action"] is True
    assert first.get("dry_run") is True
    assert bridge._pending_desktop is not None

    # Keep dry_run true on reload so confirm asks to flip the flag.
    monkeypatch.setattr(
        bridge,
        "_reload_safety_cfg",
        lambda: None,
    )
    second = bridge.run_smoke_turn("confirm")
    assert second["desktop_action"] is True
    assert second.get("lane") == "desktop"
    assert "Lane:" not in second["reply"]
    assert "dry-run" in second["reply"].lower()
    assert second.get("needs_confirm") is True
    assert bridge._pending_desktop is not None


def test_chat_confirm_runs_live_require_confirm(monkeypatch):
    """Chat confirm/yes/approve executes pending live action (require_confirm)."""
    bridge = JarvisBridge(window=None)
    safety = {
        "desktop": {
            "enabled": True,
            "dry_run": False,
            "require_confirm": True,
            "allowlisted_actions": [
                "focus_window",
                "type_text",
                "click",
                "search",
                "hotkey",
            ],
        }
    }
    bridge._cfgs["safety"] = safety
    monkeypatch.setattr(
        "jarvis.desktop.automation.build_backend",
        lambda **_k: StubBackend(),
    )
    monkeypatch.setattr(
        bridge,
        "_reload_safety_cfg",
        lambda: None,
    )
    pending = bridge.run_smoke_turn('type "hello" on my windows desktop')
    assert pending["needs_confirm"] is True
    assert bridge._pending_desktop is not None

    done = bridge.run_smoke_turn("yes")
    assert done["ok"] is True
    assert done.get("desktop_action") is True
    assert done.get("needs_confirm") is False
    assert done.get("dry_run") is False
    assert bridge._pending_desktop is None


def test_confirm_without_pending_skips_describe():
    bridge = JarvisBridge(window=None)
    result = bridge.run_smoke_turn("confirm")
    assert result["desktop_action"] is True
    assert result["ok"] is False
    assert "No desktop action" in result["reply"]
    assert result.get("lane") == "desktop"


def test_bridge_confirm_flow_for_live(monkeypatch):
    bridge = JarvisBridge(window=None)
    bridge._cfgs["safety"] = {
        "desktop": {
            "enabled": True,
            "dry_run": False,
            "require_confirm": True,
            "allowlisted_actions": [
                "focus_window",
                "type_text",
                "click",
                "search",
                "hotkey",
            ],
        }
    }
    # Force stub backend even when dry_run is false (CI / Linux).
    from jarvis.desktop.automation import StubBackend

    monkeypatch.setattr(
        "jarvis.desktop.automation.build_backend",
        lambda **_k: StubBackend(),
    )
    monkeypatch.setattr(bridge, "_reload_safety_cfg", lambda: None)
    # Host type still uses confirm; HUD "search for …" goes to brain web_search.
    pending = bridge.run_smoke_turn('type "quantum" on my windows desktop')
    assert pending["needs_confirm"] is True
    assert bridge._pending_desktop is not None
    cancelled = bridge.confirm_desktop_action(confirm=False)
    assert cancelled.get("cancelled") is True
    assert bridge._pending_desktop is None

    pending2 = bridge.run_smoke_turn("focus chrome on my windows desktop")
    assert pending2["needs_confirm"] is True
    done = bridge.confirm_desktop_action(confirm=True)
    assert done["ok"] is True
    assert done.get("needs_confirm") is False


def test_dry_run_confirm_then_live_after_reload(monkeypatch):
    """After dry-run hold, flipping dry_run false + confirm runs live."""
    bridge = JarvisBridge(window=None)
    bridge._cfgs["safety"] = {
        "desktop": {
            "enabled": True,
            "dry_run": True,
            "require_confirm": True,
            "allowlisted_actions": [
                "focus_window",
                "type_text",
                "click",
                "search",
                "hotkey",
            ],
        }
    }
    monkeypatch.setattr(
        "jarvis.desktop.automation.build_backend",
        lambda **_k: StubBackend(),
    )
    first = bridge.run_smoke_turn('type "hello" on my windows desktop')
    assert first.get("dry_run") is True
    assert bridge._pending_desktop is not None

    def flip_to_live() -> None:
        bridge._cfgs["safety"] = {
            "desktop": {
                "enabled": True,
                "dry_run": False,
                "require_confirm": True,
                "allowlisted_actions": [
                    "focus_window",
                    "type_text",
                    "click",
                    "search",
                    "hotkey",
                ],
            }
        }

    monkeypatch.setattr(bridge, "_reload_safety_cfg", flip_to_live)
    done = bridge.run_smoke_turn("approve")
    assert done["ok"] is True
    assert done.get("dry_run") is False
    assert done.get("needs_confirm") is False
    assert bridge._pending_desktop is None
