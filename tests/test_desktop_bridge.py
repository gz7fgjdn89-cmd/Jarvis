from jarvis.core.orchestrator import ChatTurn
from jarvis.desktop.bridge import JarvisBridge, _watching_label, is_screen_ask
from jarvis.desktop.status import StatusBus


class _FakeBrain:
    """Deterministic BrainOrchestrator stand-in for HUD bridge tests."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._intent = "simple_chat"
        self._turn: ChatTurn | None = None

    def classify_intent(self, message: str) -> str:
        text = message.lower()
        if "search" in text or "look up" in text:
            return "web_search"
        if "refactor" in text or "architecture" in text:
            return "complex_code"
        return self._intent

    def chat(self, message: str, *, force_intent: str | None = None) -> ChatTurn:
        self.calls.append(message)
        if self._turn is not None:
            return self._turn
        intent = force_intent or self.classify_intent(message)
        if intent == "web_search":
            return ChatTurn(
                intent="web_search",
                lane="local",
                engine="web_search",
                model="qwen2.5:7b",
                text=f"Search synthesis for: {message}",
                ok=True,
                reason="fake web_search",
                search_provider="duckduckgo",
                search_hits=[{"title": "hit", "url": "https://example.com", "snippet": "ok"}],
            )
        if intent == "complex_code":
            return ChatTurn(
                intent="complex_code",
                lane="grok",
                engine="grok",
                model="grok-4.7",
                text="Grok plan (fake)",
                ok=True,
                reason="intent=complex_code",
            )
        return ChatTurn(
            intent="simple_chat",
            lane="local",
            engine="ollama",
            model="qwen2.5:7b",
            text=f"Local reply: {message}",
            ok=True,
            reason="fake local",
        )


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


def test_smoke_turn_routes_chat_to_brain():
    brain = _FakeBrain()
    bridge = JarvisBridge(window=None, brain=brain)
    statuses: list[str] = []
    bridge.status.on_change(statuses.append)
    result = bridge.run_smoke_turn("hello")
    assert result["ok"] is True
    assert result["brain"] is True
    assert result["lane"] == "local"
    assert result["intent"] == "simple_chat"
    assert result["reply"] == "Local reply: hello"
    assert brain.calls == ["hello"]
    assert "Thinking…" in statuses
    assert bridge.get_status() == "Idle"


def test_smoke_turn_web_search_uses_brain():
    brain = _FakeBrain()
    bridge = JarvisBridge(window=None, brain=brain)
    statuses: list[str] = []
    bridge.status.on_change(statuses.append)
    result = bridge.run_smoke_turn("search for AMD Vulkan drivers")
    assert result["ok"] is True
    assert result["brain"] is True
    assert result["intent"] == "web_search"
    assert result["search_provider"] == "duckduckgo"
    assert "Search synthesis" in result["reply"]
    assert "Searching…" in statuses
    # Must not start host-desktop search pending confirm.
    assert bridge._pending_desktop is None
    assert result.get("desktop_action") is False


def test_smoke_turn_search_up_on_the_web_routes_web_search():
    """HUD MIC/text 'search up … on the web' must hit Phase 2 web_search (not local-only)."""
    brain = _FakeBrain()
    bridge = JarvisBridge(window=None, brain=brain)
    statuses: list[str] = []
    bridge.status.on_change(statuses.append)
    phrase = "search up the definition of grey on the web"
    result = bridge.run_smoke_turn(phrase)
    assert result["ok"] is True
    assert result["brain"] is True
    assert result["intent"] == "web_search"
    assert result["search_provider"] == "duckduckgo"
    assert "Searching…" in statuses
    assert bridge._pending_desktop is None
    assert result.get("desktop_action") is False
    assert brain.calls == [phrase]


def test_bridge_stores_window_as_private():
    """Public ``window`` on js_api triggers pywebview native AccessibilityObject recursion."""
    bridge = JarvisBridge(window=None)
    assert "window" not in bridge.__dict__
    assert bridge._window is None
    sentinel = object()
    bridge.bind_window(sentinel)
    assert bridge._window is sentinel
    assert "window" not in bridge.__dict__


def test_real_orchestrator_hud_web_phrase(monkeypatch):
    """End-to-end: real BrainOrchestrator classifies HUD web phrasing → web_search path."""
    from unittest.mock import patch

    from jarvis.core.orchestrator import BrainOrchestrator
    from jarvis.tools.web_search import WebSearchResult

    orch = BrainOrchestrator()
    phrase = "search up the definition of grey on the web"
    assert orch.classify_intent(phrase) == "web_search"
    fake = WebSearchResult(
        ok=True,
        query="the definition of grey",
        summary="1. Grey\n   URL: https://example.com/grey",
        hits=[{"title": "Grey", "url": "https://example.com/grey", "snippet": "color"}],
        provider="duckduckgo",
    )
    local = ChatTurn(
        intent="web_search",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="Grey is a neutral color between black and white.",
        ok=True,
        reason="local ollama",
    )
    bridge = JarvisBridge(window=None, brain=orch)
    with patch.object(orch.web_search, "search", return_value=fake) as search:
        with patch.object(orch, "_chat_local", return_value=local):
            result = bridge.run_smoke_turn(phrase)
    assert result["ok"] is True
    assert result["brain"] is True
    assert result["intent"] == "web_search"
    assert result["search_provider"] == "duckduckgo"
    assert "Grey" in result["reply"] or "grey" in result["reply"].lower()
    assert search.called
    queried = search.call_args.args[0]
    assert "grey" in queried.lower()
    assert "on the web" not in queried.lower()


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


def test_smoke_turn_complex_intent_sets_grok_chip():
    brain = _FakeBrain()
    bridge = JarvisBridge(window=None, brain=brain)
    statuses: list[str] = []
    bridge.status.on_change(statuses.append)
    result = bridge.run_smoke_turn("refactor the multi-file architecture")
    assert result["ok"] is True
    assert result["brain"] is True
    assert result["lane"] == "grok"
    assert result["intent"] == "complex_code"
    assert "Talking to Grok…" in statuses
    assert bridge.get_status() == "Idle"


def test_smoke_turn_empty_still_screen_describe(monkeypatch):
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
                summary="empty glance",
            )

    monkeypatch.setattr("jarvis.desktop.bridge.RoutingOrchestrator", FakeRouter)
    bridge = JarvisBridge(window=None, brain=_FakeBrain())
    bridge._cfgs["capture"] = {
        "provider": "stub",
        "default_target": "full",
        "output_dir": "out/captures",
    }
    bridge._cfgs["routing"] = {
        "local": {"provider": "stub"},
        "escalate_on_low_confidence": False,
    }
    result = bridge.run_smoke_turn("")
    assert result["ok"] is True
    assert result["screen_ask"] is True
    assert result["brain"] is False
    assert "empty glance" in result["reply"]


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


def test_speech_prefs_expose_brief_tts_flags():
    bridge = JarvisBridge(window=None)
    prefs = bridge.speech_prefs()
    assert prefs["speak_status_cues"] is True
    assert prefs["max_spoken_chars"] >= 24
    assert "Oliver" in prefs["edge_voice"] or prefs["edge_voice"].startswith("en-GB")
    assert bridge.spoken_cue_for_status("Searching…") == "Searching the web."


def test_brain_turn_includes_brief_spoken(monkeypatch):
    from jarvis.core.orchestrator import ChatTurn

    bridge = JarvisBridge(window=None)

    class FakeOrch:
        def classify_intent(self, text):
            return "web_search"

        def chat(self, text):
            return ChatTurn(
                ok=True,
                text=(
                    "Here is a long synthesized answer about drivers with many "
                    "sentences that must not be spoken aloud in full by TTS.\n"
                    "- hit one\n- hit two\n- hit three"
                ),
                lane="local",
                intent="web_search",
                engine="stub",
                model="stub",
                reason="test",
                search_provider="ddg",
                search_hits=[{"title": "a"}],
            )

    monkeypatch.setattr(bridge, "_orchestrator", lambda: FakeOrch())
    result = bridge.run_smoke_turn("search for AMD Vulkan")
    assert result["brain"] is True
    assert "long synthesized" in result["reply"]
    assert result["spoken"] == "Search complete."
    assert len(result["spoken"]) <= bridge._spoken_max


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


def test_bridge_does_not_eager_import_brain():
    """HUD open must not construct BrainOrchestrator (Ollama probe risk)."""
    import jarvis.desktop.bridge as bridge_mod

    bridge = JarvisBridge(window=None)
    assert bridge._brain is None
    # Runtime module must not bind BrainOrchestrator at import time (TYPE_CHECKING only).
    assert getattr(bridge_mod, "BrainOrchestrator", None) is None
    src = __import__("pathlib").Path(bridge_mod.__file__).read_text(encoding="utf-8")
    assert "TYPE_CHECKING" in src
    assert "def _orchestrator" in src
    # Lazy runtime import lives inside _orchestrator, not as an eager top-level binding.
    assert src.count("from jarvis.core.orchestrator import BrainOrchestrator") >= 1


def test_eval_js_is_fire_and_forget():
    """evaluate_js must not block the caller (ActionQueue / status push deadlock)."""
    import time

    bridge = JarvisBridge(window=None)

    class SlowWindow:
        def __init__(self) -> None:
            self.calls = 0
            self.started = __import__("threading").Event()
            self.release = __import__("threading").Event()

        def evaluate_js(self, _expr: str) -> None:
            self.calls += 1
            self.started.set()
            self.release.wait(2.0)

    win = SlowWindow()
    bridge.bind_window(win)
    t0 = time.perf_counter()
    bridge._eval_js("1+1")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.2, f"_eval_js blocked for {elapsed:.3f}s"
    assert win.started.wait(1.0)
    win.release.set()


def test_eval_js_is_serialized_on_one_worker():
    """Concurrent _eval_js must not spawn parallel evaluate_js (WebView2 COM crash)."""
    import threading
    import time

    bridge = JarvisBridge(window=None)
    active = 0
    max_active = 0
    lock = threading.Lock()
    done = threading.Event()
    seen = 0

    class CountingWindow:
        def evaluate_js(self, _expr: str) -> None:
            nonlocal active, max_active, seen
            with lock:
                active += 1
                max_active = max(max_active, active)
                seen += 1
            time.sleep(0.03)
            with lock:
                active -= 1
                if seen >= 4:
                    done.set()

    bridge.bind_window(CountingWindow())
    for i in range(4):
        bridge._eval_js(f"{i}")
    assert done.wait(2.0)
    assert max_active == 1, f"expected serialized eval, max_active={max_active}"


def test_status_push_gated_until_boot_ready():
    bridge = JarvisBridge(window=None)
    seen: list[str] = []
    monkey_calls: list[str] = []

    class Win:
        def evaluate_js(self, expr: str) -> None:
            seen.append(expr)

    bridge.bind_window(Win())
    bridge._eval_js = lambda expr: monkey_calls.append(expr)  # type: ignore[method-assign]
    bridge.status.set("Checking updates…")
    assert not monkey_calls, "status must not push JS before notify_boot_ready"
    # settle_sec=0: unit test must not wait for production JS-return settle.
    assert bridge.notify_boot_ready(settle_sec=0).get("ok") is True
    bridge.status.set("Up to date")
    assert monkey_calls and "jarvisOnStatus" in monkey_calls[0]


def test_notify_boot_ready_dedupes():
    bridge = JarvisBridge(window=None)
    first = bridge.notify_boot_ready(source="js", settle_sec=0)
    second = bridge.notify_boot_ready(source="python-failsafe", settle_sec=0)
    assert first.get("ok") is True
    assert second.get("deduped") is True
    assert bridge._ui_ready.is_set()


def test_schedule_launch_update_check_dedupes(monkeypatch):
    import time

    bridge = JarvisBridge(window=None)
    bridge._cfgs["desktop"] = {"check_updates_on_launch": False}
    calls: list[dict] = []
    monkeypatch.setattr(
        bridge, "_push_js", lambda cb, result: calls.append({"cb": cb, "result": result})
    )
    # Launch update waits for boot ready — unlock immediately for the test.
    bridge.notify_boot_ready(settle_sec=0)
    bridge.schedule_launch_update_check(delay_sec=0.05)
    bridge.schedule_launch_update_check(delay_sec=0.05)
    # Wait for settle + job; second schedule should dedupe once first starts.
    time.sleep(0.35)
    # Force immediate path as well — second accept should be deduped.
    a1 = bridge.on_launch_update_check_async()
    a2 = bridge.on_launch_update_check_async()
    assert a1.get("deduped") is True or a1.get("accepted") is True
    assert a2.get("deduped") is True or a2.get("accepted") is True
    deadline = time.time() + 2.0
    while time.time() < deadline and not calls:
        time.sleep(0.02)
    assert calls and calls[0]["cb"] == "jarvisOnLaunchUpdate"
    assert calls[0]["result"].get("skipped") is True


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
    from pathlib import Path

    from jarvis.desktop.shortcut import launcher_paths

    paths = launcher_paths()
    for key in ("bat", "vbs", "install_vbs", "install_ps1"):
        data = paths[key].read_bytes()
        assert data[:3] != b"\xef\xbb\xbf", f"{key} has UTF-8 BOM"
        non_ascii = [b for b in data if b > 127]
        assert not non_ascii, f"{key} has non-ASCII bytes: {non_ascii[:8]!r}"
    inference = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "check-local-inference.ps1"
    )
    data = inference.read_bytes()
    assert data[:3] != b"\xef\xbb\xbf"
    assert not [b for b in data if b > 127]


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
