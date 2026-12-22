"""Sandbox desktop agent — fake VM, no Docker / GPU."""

from __future__ import annotations

from jarvis.core.orchestrator import BrainOrchestrator
from jarvis.desktop.bridge import JarvisBridge
from jarvis.tools.desktop_agent import DesktopAgent, parse_planner_json
from jarvis.tools.vm_controller import VmActionResult, VmController


class _FakeVm(VmController):
    def __init__(self, *, running: bool = True) -> None:
        self.calls: list[tuple] = []
        self._cfg = {"hijack_host_desktop": False}
        self.novnc_url = "http://127.0.0.1:6080"
        self.display = ":99"
        self.container = "jarvis-sandbox"
        self.width = 1280
        self.height = 720
        self._running = running
        self._docker = True

    def start(self, *, build: bool = True) -> VmActionResult:
        self.calls.append(("start", build))
        self._running = True
        return VmActionResult(
            ok=True,
            message="sandbox running — watch at http://127.0.0.1:6080/vnc.html",
            meta={
                "running": True,
                "novnc_url": "http://127.0.0.1:6080/vnc.html",
                "hijack_host_desktop": False,
            },
        )

    def stop(self) -> VmActionResult:
        self.calls.append(("stop",))
        self._running = False
        return VmActionResult(ok=True, message="sandbox stopped")

    def status(self) -> VmActionResult:
        self.calls.append(("status",))
        return VmActionResult(
            ok=self._running,
            message="sandbox ready" if self._running else "sandbox container is not running",
            meta={
                "running": self._running,
                "docker": self._docker,
                "novnc_url": "http://127.0.0.1:6080/vnc.html",
                "hijack_host_desktop": False,
            },
        )

    def screenshot(self, dest=None) -> VmActionResult:
        self.calls.append(("screenshot", dest))
        if not self._running:
            return VmActionResult(ok=False, message="sandbox not running")
        return VmActionResult(ok=True, message="shot", path="/tmp/sandbox-shot.png")

    def click(self, x: int, y: int, *, button: int = 1) -> VmActionResult:
        self.calls.append(("click", x, y, button))
        return VmActionResult(ok=True, message=f"sandbox click ({x}, {y})")

    def type_text(self, text: str, *, delay_ms: int = 12) -> VmActionResult:
        self.calls.append(("type_text", text))
        return VmActionResult(ok=True, message=f"sandbox typed {text!r}")

    def open_browser(self, url: str = "about:blank") -> VmActionResult:
        self.calls.append(("open_browser", url))
        return VmActionResult(ok=True, message=f"sandbox opened browser → {url}")

    def navigate(self, url: str) -> VmActionResult:
        self.calls.append(("navigate", url))
        return VmActionResult(ok=True, message=f"sandbox navigated → {url}")

    def fetch_page_text(self, url: str, **_kwargs) -> VmActionResult:
        self.calls.append(("fetch_page_text", url))
        if "duckduckgo.com" in url:
            text = (
                "Results for marketing. "
                "https://example.com/marketing-guide Content marketing and SEO."
            )
            links = ["https://example.com/marketing-guide"]
        else:
            text = "Example marketing guide: content, email, and social proof."
            links = []
        return VmActionResult(
            ok=True,
            message=f"sandbox read {url}",
            meta={"url": url, "text": text, "links": links, "hijack_host_desktop": False},
        )

    def press_key(self, key: str) -> VmActionResult:
        self.calls.append(("press_key", key))
        return VmActionResult(ok=True, message=f"sandbox key {key}")

    def scroll(self, direction: str = "down", *, clicks: int = 3) -> VmActionResult:
        self.calls.append(("scroll", direction))
        return VmActionResult(ok=True, message=f"sandbox scroll {direction}")


def _see(_path) -> str:
    return "- Chromium is open\n- Example Domain heading"


def test_agent_types_and_reports_without_host():
    vm = _FakeVm()
    agent = DesktopAgent(vm=vm, see=_see, auto_start=True)
    result = agent.run('type "hello" in chrome')
    assert result.ok is True
    assert result.hijack_host_desktop is False
    assert ("type_text", "hello") in vm.calls
    assert "6080" in result.text
    assert "Windows mouse was not moved" in result.text
    assert result.screenshot_path.endswith("sandbox-shot.png")


def test_agent_opens_url():
    vm = _FakeVm()
    agent = DesktopAgent(vm=vm, see=_see)
    result = agent.run("open https://example.com")
    assert result.ok is True
    assert ("open_browser", "https://example.com") in vm.calls
    assert "Example Domain" in result.text


def test_agent_auto_starts_when_down():
    vm = _FakeVm(running=False)
    agent = DesktopAgent(vm=vm, see=_see, auto_start=True)
    result = agent.run("what do you see")
    assert result.ok is True
    assert result.started is True
    assert any(c[0] == "start" for c in vm.calls)
    assert "started" in result.text.lower()


def test_agent_prompts_when_docker_missing():
    vm = _FakeVm(running=False)
    vm._docker = False

    def status() -> VmActionResult:
        vm.calls.append(("status",))
        return VmActionResult(
            ok=False,
            message="docker not found on PATH — install Docker Desktop (WSL2)",
            meta={"running": False, "docker": False},
        )

    vm.status = status  # type: ignore[method-assign]
    agent = DesktopAgent(vm=vm, see=_see, auto_start=True)
    result = agent.run("open chrome")
    assert result.ok is False
    assert "Docker Desktop" in result.text
    assert "Windows mouse" in result.text
    assert not any(c[0] == "click" for c in vm.calls)


def test_planner_loop_clicks_then_done():
    vm = _FakeVm()
    planned = [
        {"action": "click", "x": 100, "y": 200},
        {"action": "done", "report": "Clicked the login button."},
    ]

    def plan(_task, _vision, history):
        if not planned:
            return {"action": "done", "report": "done"}
        return planned.pop(0)

    agent = DesktopAgent(vm=vm, see=_see, plan=plan, max_steps=4)
    result = agent.run("click the login button")
    assert result.ok is True
    assert ("click", 100, 200, 1) in vm.calls
    assert "login" in result.text.lower() or "sandbox click" in result.text


def test_parse_planner_json_from_prose():
    data = parse_planner_json('Sure.\n{"action":"key","key":"Return"}\n')
    assert data == {"action": "key", "key": "Return"}


def _route_yes(prompt: str) -> str:
    marker = "User request:\n"
    text = prompt.split(marker, 1)[-1].strip().lower() if marker in prompt else prompt.lower()
    if "research marketing" in text:
        return '{"use_sandbox": true, "goal": true, "reason": "research needs sites"}'
    if any(k in text for k in ("example.com", "browse", "chrome", "marketing")):
        return '{"use_sandbox": true, "goal": false, "reason": "gui"}'
    return '{"use_sandbox": false, "goal": false, "reason": "chat"}'


def test_orchestrator_desktop_chat_uses_injected_agent():
    vm = _FakeVm()
    agent = DesktopAgent(vm=vm, see=_see)
    orch = BrainOrchestrator(desktop_agent=agent, route_ask=_route_yes)
    turn = orch.chat("open https://example.com")
    assert turn.intent == "desktop"
    assert turn.lane == "sandbox"
    assert turn.ok is True
    assert "6080" in (turn.novnc_url or turn.text)


def test_goal_research_invents_search_read_steps():
    vm = _FakeVm()
    planned = [
        {"action": "search", "query": "marketing strategies"},
        {"action": "read_page"},
        {"action": "open_browser", "url": "https://example.com/marketing-guide"},
        {"action": "read_page"},
        {"action": "done", "report": "Found content, email, and social proof tactics."},
    ]

    def plan(_task, _vision, history):
        if not planned:
            return {"action": "done", "report": "done"}
        return planned.pop(0)

    agent = DesktopAgent(vm=vm, see=_see, plan=plan, max_steps=8)
    result = agent.run("research marketing strategies", goal=True)
    assert result.ok is True
    assert result.goal is True
    assert result.hijack_host_desktop is False
    assert any(c[0] == "open_browser" and "duckduckgo.com" in str(c[1]) for c in vm.calls)
    assert _opened_url(vm, "https://example.com/marketing-guide")
    assert any(c[0] == "fetch_page_text" for c in vm.calls)
    assert "Windows mouse was not moved" in result.text
    assert "6080" in result.text
    assert "marketing" in result.text.lower() or "social proof" in result.text.lower()


def test_goal_bootstrap_without_planner_searches_and_reads():
    vm = _FakeVm()
    agent = DesktopAgent(vm=vm, see=_see, max_steps=8)
    result = agent.run("research marketing strategies", goal=True)
    assert result.ok is True
    assert any(c[0] == "open_browser" and "duckduckgo.com" in str(c[1]) for c in vm.calls)
    assert any(c[0] == "fetch_page_text" for c in vm.calls)
    assert _opened_url(vm, "https://example.com/marketing-guide")
    assert any(c[0] == "click" for c in vm.calls)
    assert "Windows mouse was not moved" in result.text


def test_hud_auto_routes_browse_and_never_sets_host_pending():
    vm = _FakeVm()
    orch = BrainOrchestrator(route_ask=_route_yes)
    bridge = JarvisBridge(window=None, vm=vm, brain=orch)
    result = bridge.run_smoke_turn("browse to https://example.com")
    assert result["lane"] == "sandbox"
    assert result["sandbox_action"] is True
    assert result["hijack_host_desktop"] is False
    assert bridge._pending_desktop is None
    assert any(c[0] == "open_browser" for c in vm.calls)


def test_hud_research_goal_uses_sandbox_not_host():
    vm = _FakeVm()
    planned = [
        {"action": "search", "query": "marketing strategies"},
        {"action": "read_page"},
        {"action": "done", "report": "Summarized marketing strategies from the sandbox browser."},
    ]

    def plan(_task, _vision, _history):
        if not planned:
            return {"action": "done", "report": "done"}
        return planned.pop(0)

    orch = BrainOrchestrator(route_ask=_route_yes)
    bridge = JarvisBridge(window=None, vm=vm, brain=orch)
    bridge._desktop_agent = DesktopAgent(vm=vm, see=_see, plan=plan)
    result = bridge.run_smoke_turn("research marketing strategies")
    assert result["lane"] == "sandbox"
    assert result["sandbox_action"] is True
    assert result["hijack_host_desktop"] is False
    assert bridge._pending_desktop is None
    assert any(c[0] == "open_browser" for c in vm.calls)


def _opened_url(vm: _FakeVm, url: str) -> bool:
    return ("navigate", url) in vm.calls or ("open_browser", url) in vm.calls


class _JsShellVm(_FakeVm):
    """DuckDuckGo JS results page: visible hits, but page text has no destination URLs."""

    def fetch_page_text(self, url: str, **_kwargs) -> VmActionResult:
        self.calls.append(("fetch_page_text", url))
        if "duckduckgo.com" in url:
            text = (
                "ESP32-S3 at DuckDuckGo. "
                "https://links.duckduckgo.com/d.js?q=ESP32-S3"
            )
            links = [
                "//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.espressif.com%2Fen%2Fproducts%2Fsocs%2Fesp32-s3%2F",
                "https://www.digikey.com/en/products/detail/espressif-systems/ESP32-S3/15822445",
            ]
        elif "espressif.com" in url:
            text = "ESP32-S3 is a dual-core Wi-Fi and Bluetooth MCU from Espressif."
            links = []
        else:
            text = "DigiKey lists ESP32-S3 chips, modules, and stock."
            links = []
        return VmActionResult(
            ok=True,
            message=f"sandbox read {url}",
            meta={"url": url, "text": text, "links": links, "hijack_host_desktop": False},
        )


def test_research_esp32_opens_espressif_and_digikey():
    vm = _JsShellVm()
    agent = DesktopAgent(
        vm=vm,
        see=_see,
        auto_start=True,
        config={
            "hijack_host_desktop": False,
            "browse_settle_sec": 0,
            "goal_max_steps": 16,
            "research_result_pages": 2,
        },
    )
    result = agent.run("research the ESP32-S3", goal=True)
    assert result.ok is True
    assert result.goal is True
    assert result.hijack_host_desktop is False
    assert any(c[0] == "open_browser" and "duckduckgo.com" in str(c[1]) for c in vm.calls)
    assert _opened_url(vm, "https://www.espressif.com/en/products/socs/esp32-s3/")
    assert _opened_url(
        vm,
        "https://www.digikey.com/en/products/detail/espressif-systems/ESP32-S3/15822445",
    )
    reads = [c[1] for c in vm.calls if c[0] == "fetch_page_text"]
    assert any("espressif.com" in url for url in reads)
    assert any("digikey.com" in url for url in reads)
    assert any(c[0] == "click" for c in vm.calls)
    assert any(c[0] == "navigate" for c in vm.calls)
    assert "Windows mouse was not moved" in result.text
    assert "6080" in result.text
    flat = " ".join(str(c) for c in vm.calls)
    assert "pyautogui" not in flat


def test_research_followthrough_when_planner_stops_on_results():
    vm = _JsShellVm()

    def plan(_task, _vision, history):
        if not history:
            return {"action": "search", "query": "ESP32-S3"}
        return {"action": "done", "report": "Looked at the DuckDuckGo results."}

    agent = DesktopAgent(
        vm=vm,
        see=_see,
        plan=plan,
        config={
            "hijack_host_desktop": False,
            "browse_settle_sec": 0,
            "goal_max_steps": 16,
            "research_result_pages": 2,
        },
    )
    result = agent.run("research the ESP32-S3", goal=True)
    assert result.ok is True
    assert _opened_url(vm, "https://www.espressif.com/en/products/socs/esp32-s3/")
    assert _opened_url(
        vm,
        "https://www.digikey.com/en/products/detail/espressif-systems/ESP32-S3/15822445",
    )
    assert any("espressif.com" in str(c) for c in vm.calls if c[0] == "fetch_page_text")
    assert "Windows mouse was not moved" in result.text


def test_hud_my_screen_still_legacy_describe():
    vm = _FakeVm()
    bridge = JarvisBridge(window=None, vm=vm)
    bridge._cfgs["routing"] = {
        "local": {"provider": "stub"},
        "escalate_on_low_confidence": False,
    }
    bridge._cfgs["capture"] = {
        "provider": "stub",
        "default_target": "full",
        "output_dir": "out/captures",
    }
    result = bridge.run_smoke_turn("what's on my screen?")
    assert result.get("sandbox_action") is not True
    assert result.get("screen_ask") is True
    assert vm.calls == []
