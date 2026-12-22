"""Live sandbox/goal task progress — persist, HUD/CLI status asks, no restart."""

from __future__ import annotations

import threading
import time

from jarvis.cli import cmd_task
from jarvis.core.orchestrator import BrainOrchestrator
from jarvis.core.task_progress import (
    TaskStore,
    get_task_store,
    looks_like_task_status_ask,
    task_store_path,
)
from jarvis.desktop.bridge import JarvisBridge
from jarvis.tools.desktop_agent import DesktopAgent
from jarvis.tools.vm_controller import VmActionResult, VmController


class _FakeVm(VmController):
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self._cfg = {"hijack_host_desktop": False}
        self.novnc_url = "http://127.0.0.1:6080"
        self.display = ":99"
        self.container = "jarvis-sandbox"
        self.width = 1280
        self.height = 720

    def start(self, *, build: bool = True) -> VmActionResult:
        self.calls.append(("start", build))
        return VmActionResult(
            ok=True,
            message="sandbox running",
            meta={"running": True, "hijack_host_desktop": False},
        )

    def status(self) -> VmActionResult:
        self.calls.append(("status",))
        return VmActionResult(
            ok=True,
            message="sandbox ready",
            meta={
                "running": True,
                "docker": True,
                "novnc_url": "http://127.0.0.1:6080/vnc.html",
                "hijack_host_desktop": False,
            },
        )

    def screenshot(self, dest=None) -> VmActionResult:
        self.calls.append(("screenshot", dest))
        return VmActionResult(ok=True, message="shot", path="/tmp/sandbox-shot.png")

    def click(self, x: int, y: int, *, button: int = 1) -> VmActionResult:
        self.calls.append(("click", x, y, button))
        return VmActionResult(ok=True, message=f"sandbox click ({x}, {y})")

    def open_browser(self, url: str = "about:blank") -> VmActionResult:
        self.calls.append(("open_browser", url))
        return VmActionResult(ok=True, message=f"sandbox opened browser → {url}")

    def navigate(self, url: str) -> VmActionResult:
        self.calls.append(("navigate", url))
        return VmActionResult(ok=True, message=f"sandbox navigated → {url}")

    def press_key(self, key: str) -> VmActionResult:
        self.calls.append(("press_key", key))
        return VmActionResult(ok=True, message=f"sandbox key {key}")

    def scroll(self, direction: str = "down", *, clicks: int = 3) -> VmActionResult:
        self.calls.append(("scroll", direction))
        return VmActionResult(ok=True, message=f"sandbox scroll {direction}")

    def fetch_page_text(self, url: str, **_kwargs) -> VmActionResult:
        self.calls.append(("fetch_page_text", url))
        return VmActionResult(
            ok=True,
            message=f"sandbox read {url}",
            meta={
                "url": url,
                "text": "Example marketing guide.",
                "links": ["https://example.com/marketing-guide"],
                "hijack_host_desktop": False,
            },
        )


def _see(_path) -> str:
    return "- Chromium is open"


def _route_research(_prompt: str) -> str:
    return '{"use_sandbox": true, "goal": true, "reason": "research needs sites"}'


def test_status_ask_phrases():
    assert looks_like_task_status_ask("how's it going")
    assert looks_like_task_status_ask("How is it going?")
    assert looks_like_task_status_ask("what are you working on")
    assert looks_like_task_status_ask("what are you doing?")
    assert looks_like_task_status_ask("progress")
    assert looks_like_task_status_ask("jarvis") is False
    assert looks_like_task_status_ask("sandbox status") is False
    assert looks_like_task_status_ask("research marketing strategies") is False
    assert looks_like_task_status_ask("what's on my screen?") is False


def test_store_persists_across_instances():
    store = get_task_store()
    store.start("research marketing strategies", step_budget=16, doing="Searching")
    store.update(
        current_step="Searching",
        doing="Searching for marketing strategies",
        action="sandbox searched 'marketing strategies'",
        step_index=1,
        step_budget=16,
    )
    path = task_store_path()
    assert path.is_file()
    other = TaskStore(path)
    snap = other.snapshot()
    assert snap.is_active is True
    assert snap.goal == "research marketing strategies"
    assert snap.step_index == 1
    assert "marketing" in snap.doing
    assert snap.recent_actions[-1].startswith("sandbox searched")
    reply = snap.format_reply()
    assert "Still working on" in reply
    assert "Current step" in reply
    assert "Recent actions" in reply
    store.finish(ok=True, result_preview="Found three strategy notes.")
    done = TaskStore(path).snapshot()
    assert done.is_active is False
    assert done.status == "done"
    assert "Finished" in done.format_reply()


def test_dead_pid_marks_interrupted():
    store = get_task_store()
    snap = store.start("research ESP32", doing="Searching")
    # Pretend another process owned the task and then died.
    snap.pid = 999_999_999
    store._save_unlocked(snap)
    loaded = store.snapshot()
    assert loaded.status == "interrupted"
    assert loaded.is_active is False
    assert "interrupted" in loaded.format_reply().lower()


def test_goal_loop_records_live_progress():
    vm = _FakeVm()
    seen: list[str] = []
    store = get_task_store()
    store.on_change(lambda snap: seen.append(snap.doing or snap.current_step))
    planned = [
        {"action": "search", "query": "marketing strategies"},
        {"action": "read_page"},
        {"action": "done", "report": "Summarized marketing strategies."},
    ]

    def plan(_task, _vision, _history):
        if not planned:
            return {"action": "done", "report": "done"}
        return planned.pop(0)

    from jarvis.tools.web_search import WebSearchResult

    def _search(query: str) -> WebSearchResult:
        return WebSearchResult(
            ok=True,
            query=query,
            summary="hits",
            hits=[
                {
                    "title": "Marketing",
                    "url": "https://example.com/marketing-guide",
                    "snippet": "SEO",
                }
            ],
            provider="searxng",
        )

    agent = DesktopAgent(vm=vm, see=_see, plan=plan, progress=store, web_search=_search)
    agent.cfg["browse_settle_sec"] = 0
    result = agent.run("research marketing strategies", goal=True)
    assert result.ok is True
    assert result.hijack_host_desktop is False
    assert any("Searching" in (item or "") or "Planning" in (item or "") for item in seen)
    snap = store.snapshot()
    assert snap.status == "done"
    assert snap.goal == "research marketing strategies"
    assert snap.recent_actions
    assert "pyautogui" not in " ".join(str(c) for c in vm.calls)


def test_status_ask_does_not_restart_goal():
    vm = _FakeVm()
    store = get_task_store()
    store.start(
        "research marketing strategies",
        doing="Reading the current page",
        current_step="Reading the current page",
        step_budget=16,
    )
    store.update(
        action="sandbox searched 'marketing strategies'",
        doing="Reading the current page",
        current_step="Reading the current page",
        step_index=2,
    )
    agent = DesktopAgent(vm=vm, see=_see, progress=store)
    before = list(vm.calls)
    result = agent.run("how's it going")
    assert result.reason == "task status"
    assert "Still working on: research marketing strategies" in result.text
    assert "Reading the current page" in result.text
    assert vm.calls == before
    busy = agent.run("research marketing strategies", goal=True)
    assert busy.reason == "task already running"
    assert "will not start a new sandbox task" in busy.text
    assert vm.calls == before
    store.finish(ok=True, result_preview="done")


def test_orchestrator_status_ask_skips_router_and_agent():
    calls: list[str] = []

    class _BoomAgent:
        def run(self, message, goal=None):
            calls.append(message)
            raise AssertionError("status ask must not start the sandbox agent")

    store = get_task_store()
    store.start("research the ESP32-S3", doing="Opening a result page", step_budget=16)
    store.update(
        current_step="Opening a result page",
        doing="Opening https://www.espressif.com",
        action="sandbox opened browser → https://www.espressif.com",
        step_index=3,
    )
    orch = BrainOrchestrator(
        desktop_agent=_BoomAgent(),
        route_ask=lambda _p: (_ for _ in ()).throw(AssertionError("no router")),
    )
    turn = orch.chat("what are you working on")
    assert turn.intent == "task_status"
    assert turn.lane == "task"
    assert "ESP32-S3" in turn.text
    assert "espressif" in turn.text.lower()
    assert calls == []
    again = orch.chat("how's it going")
    assert "Still working on" in again.text
    store.finish(ok=True, result_preview="ESP32-S3 notes")
    finished = orch.chat("how's it going")
    assert "Finished" in finished.text
    assert "ESP32-S3" in finished.text


def test_hud_status_ask_and_progress_api():
    store = get_task_store()
    store.start("research marketing strategies", doing="Searching", step_budget=16)
    store.update(
        current_step="Searching",
        doing="Searching for marketing strategies",
        action="sandbox searched 'marketing strategies'",
        step_index=1,
    )
    orch = BrainOrchestrator(route_ask=_route_research)
    bridge = JarvisBridge(window=None, brain=orch)
    progress = bridge.get_task_progress()
    assert progress["active"] is True
    assert progress["goal"] == "research marketing strategies"
    assert progress["recent_actions"]
    result = bridge.run_smoke_turn("how's it going")
    assert result["intent"] == "task_status"
    assert result["hijack_host_desktop"] is False
    assert "Still working on" in result["reply"]
    busy = bridge.run_smoke_turn("research marketing strategies")
    assert busy["intent"] == "task_busy"
    assert "will not start a new sandbox task" in busy["reply"]
    store.finish(ok=True, result_preview="done")
    idle = bridge.run_smoke_turn("what are you working on")
    assert "Finished" in idle["reply"] or "marketing" in idle["reply"]


def test_hud_status_overlay_while_turn_busy():
    store = get_task_store()
    store.start("research marketing strategies", doing="Searching")
    bridge = JarvisBridge(window=None)
    started = threading.Event()
    release = threading.Event()

    def blocker() -> dict:
        started.set()
        release.wait(timeout=2)
        return {"ok": True, "reply": "done", "status": "Idle"}

    accepted = bridge._actions.submit("turn", blocker, coalesce_key="turn")
    assert accepted["accepted"] is True
    assert started.wait(timeout=1)
    overlay = bridge.run_smoke_turn_async("how's it going")
    assert overlay.get("accepted") is True
    assert overlay.get("overlay") is True
    release.set()
    # Give the overlay thread a moment to read the store.
    time.sleep(0.05)
    snap = bridge.get_task_progress()
    assert snap["active"] is True
    store.finish(ok=True)


def test_cli_task_and_brain_status(capsys):
    store = get_task_store()
    store.start("research marketing strategies", doing="Reading the current page")
    store.update(
        current_step="Reading the current page",
        doing="Reading DuckDuckGo results",
        action="sandbox read https://html.duckduckgo.com/html/?q=marketing",
        step_index=2,
        step_budget=16,
    )
    args = type("Args", (), {"json": False})()
    assert cmd_task(args) == 0
    out = capsys.readouterr().out
    assert "Still working on: research marketing strategies" in out
    assert "Reading DuckDuckGo" in out
    orch = BrainOrchestrator(route_ask=_route_research)
    turn = orch.chat("how's it going")
    assert turn.intent == "task_status"
    assert "Still working on" in turn.text
    store.finish(ok=True, result_preview="done")


def test_status_ask_idle_when_no_task():
    reply = get_task_store().answer_status_ask()
    assert "idle" in reply.lower()
    orch = BrainOrchestrator(route_ask=lambda _p: '{"use_sandbox": false}')
    turn = orch.chat("how's it going")
    assert turn.intent == "task_status"
    assert "idle" in turn.text.lower()
