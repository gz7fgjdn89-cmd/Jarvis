"""HUD routes sandbox phrases to VmController; host desktop stays gated."""

from __future__ import annotations

from jarvis.desktop.bridge import JarvisBridge
from jarvis.tools.vm_controller import VmActionResult, VmController


class _FakeVm(VmController):
    """VmController stand-in — no docker, records calls."""

    def __init__(self) -> None:
        # Skip real __init__ docker wiring.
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
            message="sandbox running — watch at http://127.0.0.1:6080/vnc.html",
            meta={"novnc_url": "http://127.0.0.1:6080/vnc.html", "hijack_host_desktop": False},
        )

    def stop(self) -> VmActionResult:
        self.calls.append(("stop",))
        return VmActionResult(ok=True, message="sandbox stopped")

    def status(self) -> VmActionResult:
        self.calls.append(("status",))
        return VmActionResult(
            ok=True,
            message="sandbox ready",
            meta={
                "running": True,
                "novnc_url": "http://127.0.0.1:6080/vnc.html",
                "hijack_host_desktop": False,
            },
        )

    def screenshot(self, dest=None) -> VmActionResult:
        self.calls.append(("screenshot", dest))
        return VmActionResult(ok=True, message="shot", path="/tmp/shot.png")

    def click(self, x: int, y: int, *, button: int = 1) -> VmActionResult:
        self.calls.append(("click", x, y, button))
        return VmActionResult(
            ok=True,
            message=f"sandbox click ({x}, {y})",
            meta={"hijack_host_desktop": False},
        )

    def type_text(self, text: str, *, delay_ms: int = 12) -> VmActionResult:
        self.calls.append(("type_text", text))
        return VmActionResult(
            ok=True,
            message=f"sandbox typed {text!r}",
            meta={"hijack_host_desktop": False},
        )

    def open_browser(self, url: str = "about:blank") -> VmActionResult:
        self.calls.append(("open_browser", url))
        return VmActionResult(ok=True, message=f"opened {url}")


def test_hud_start_sandbox():
    vm = _FakeVm()
    bridge = JarvisBridge(window=None, vm=vm)
    result = bridge.run_smoke_turn("start sandbox")
    assert result["ok"] is True
    assert result["lane"] == "sandbox"
    assert result["sandbox_action"] is True
    assert result["hijack_host_desktop"] is False
    assert result["desktop_action"] is False
    assert any(c[0] == "start" for c in vm.calls)
    assert "6080" in result["reply"]


def test_hud_type_in_sandbox():
    vm = _FakeVm()
    bridge = JarvisBridge(window=None, vm=vm)
    result = bridge.run_smoke_turn('type "hello" in sandbox')
    assert result["ok"] is True
    assert result["lane"] == "sandbox"
    assert ("type_text", "hello") in vm.calls


def test_hud_click_in_vm():
    vm = _FakeVm()
    bridge = JarvisBridge(window=None, vm=vm)
    result = bridge.run_smoke_turn("click 100 200 in the vm")
    assert result["ok"] is True
    assert result["sandbox_action"] is True
    assert ("click", 100, 200, 1) in vm.calls


def test_type_in_chrome_auto_routes_to_sandbox():
    """GUI type/click uses the VM when the local router says so — never the host mouse."""
    from jarvis.core.orchestrator import BrainOrchestrator

    vm = _FakeVm()
    orch = BrainOrchestrator(
        route_ask=lambda _p: '{"use_sandbox": true, "goal": false, "reason": "gui"}'
    )
    bridge = JarvisBridge(window=None, vm=vm, brain=orch)
    result = bridge.run_smoke_turn('type "hello" in chrome')
    assert result["sandbox_action"] is True
    assert result["lane"] == "sandbox"
    assert result["desktop_action"] is False
    assert result["hijack_host_desktop"] is False
    assert ("type_text", "hello") in vm.calls


def test_explicit_host_type_stays_gated_desktop():
    vm = _FakeVm()
    bridge = JarvisBridge(window=None, vm=vm)
    result = bridge.run_smoke_turn('type "hello" on my windows desktop')
    assert result.get("sandbox_action") is not True
    assert result["desktop_action"] is True
    assert result["lane"] == "desktop"
    assert vm.calls == []
