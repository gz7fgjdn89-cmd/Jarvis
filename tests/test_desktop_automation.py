from jarvis.desktop.automation import (
    DesktopAutomation,
    DesktopSafetyGate,
    StubBackend,
)
from jarvis.desktop.bridge import JarvisBridge
from jarvis.desktop.intent import parse_desktop_intent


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
    result = bridge.run_smoke_turn('type "hello" in chrome')
    assert result["ok"] is True
    assert result["desktop_action"] is True
    assert result["lane"] == "desktop"
    assert "DRY-RUN" in result["reply"] or "type" in result["reply"].lower()
    assert result.get("needs_confirm") is False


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
    pending = bridge.run_smoke_turn("search for quantum")
    assert pending["needs_confirm"] is True
    assert bridge._pending_desktop is not None
    cancelled = bridge.confirm_desktop_action(confirm=False)
    assert cancelled.get("cancelled") is True
    assert bridge._pending_desktop is None

    pending2 = bridge.run_smoke_turn("focus chrome")
    assert pending2["needs_confirm"] is True
    done = bridge.confirm_desktop_action(confirm=True)
    assert done["ok"] is True
    assert done.get("needs_confirm") is False
