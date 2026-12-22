"""Phase 3 sandbox VmController — unit tests with mocked docker."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Sequence

import pytest

from jarvis.tools.vm_controller import (
    VmController,
    load_sandbox_config,
    parse_sandbox_command,
    strip_sandbox_hint,
    wants_sandbox,
)


def _proc(stdout: str = "", stderr: str = "", code: int = 0) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["docker"],
        returncode=code,
        stdout=stdout,
        stderr=stderr,
    )


class _FakeRunner:
    """Records docker argv and returns scripted CompletedProcess results."""

    def __init__(self, script: list[subprocess.CompletedProcess[str]] | None = None) -> None:
        self.calls: list[list[str]] = []
        self.script = list(script or [])

    def __call__(
        self, argv: Sequence[str], timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(argv))
        if self.script:
            return self.script.pop(0)
        return _proc()


def test_load_sandbox_config_defaults():
    cfg = load_sandbox_config()
    assert cfg["hijack_host_desktop"] is False
    assert "6080" in cfg["novnc_url"]
    assert cfg["display"] == ":99"
    assert cfg["container_name"] == "jarvis-sandbox"


def test_hijack_flag_refused():
    with pytest.raises(ValueError, match="hijack_host_desktop"):
        VmController(config={"hijack_host_desktop": True})


def test_status_without_docker():
    vm = VmController(
        config={"hijack_host_desktop": False},
        which=lambda _name: None,
    )
    result = vm.status()
    assert result.ok is False
    assert "docker" in result.message.lower()
    assert result.meta.get("running") is False
    assert result.meta.get("docker") is False


def test_status_running_display_up(tmp_path: Path):
    runner = _FakeRunner(
        [
            _proc("true\n"),  # inspect Running
            _proc(""),  # xdpyinfo ok
        ]
    )
    vm = VmController(
        config={
            "hijack_host_desktop": False,
            "container_name": "jarvis-sandbox",
            "compose_dir": "sandbox_vm",
        },
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "/usr/bin/docker",
        start_settle_sec=0,
    )
    result = vm.status()
    assert result.ok is True
    assert result.meta["running"] is True
    assert result.meta["display_up"] is True
    assert result.meta["hijack_host_desktop"] is False
    assert "6080" in result.message


def test_click_and_type_use_xdotool(tmp_path: Path):
    runner = _FakeRunner(
        [
            _proc("true\n"),  # status inspect
            _proc(""),  # status xdpyinfo
            _proc(""),  # click exec
            _proc("true\n"),  # type status inspect
            _proc(""),  # type status xdpyinfo
            _proc(""),  # type exec
        ]
    )
    vm = VmController(
        config={"hijack_host_desktop": False, "compose_dir": "."},
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
        start_settle_sec=0,
    )
    click = vm.click(100, 200)
    assert click.ok is True
    assert "100" in click.message and "200" in click.message
    assert any("xdotool" in " ".join(c) for c in runner.calls)

    typed = vm.type_text("hello")
    assert typed.ok is True
    assert typed.meta["hijack_host_desktop"] is False
    # Ensure host pyautogui never appears in argv
    flat = " ".join(" ".join(c) for c in runner.calls)
    assert "pyautogui" not in flat


def test_screenshot_copies_png(tmp_path: Path):
    out = tmp_path / "shot.png"
    runner = _FakeRunner(
        [
            _proc("true\n"),  # status inspect
            _proc(""),  # status xdpyinfo
            _proc(""),  # scrot inside container
            _proc(""),  # docker cp
            _proc(""),  # cleanup rm
        ]
    )
    vm = VmController(
        config={
            "hijack_host_desktop": False,
            "screenshot_dir": "shots",
            "compose_dir": ".",
        },
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
        start_settle_sec=0,
    )
    result = vm.screenshot(out)
    assert result.ok is True
    assert result.path == str(out)
    assert any(c[:2] == ["docker", "cp"] for c in runner.calls)


def test_start_compose(tmp_path: Path):
    compose = tmp_path / "sandbox_vm"
    compose.mkdir()
    (compose / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    runner = _FakeRunner(
        [
            _proc(""),  # compose up
            _proc("true\n"),  # status inspect after start
            _proc(""),  # status xdpyinfo
        ]
    )
    vm = VmController(
        config={
            "hijack_host_desktop": False,
            "compose_dir": "sandbox_vm",
            "compose_file": "docker-compose.yml",
        },
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
        start_settle_sec=0,
    )
    result = vm.start()
    assert result.ok is True
    assert any("compose" in c and "up" in c for c in runner.calls)


def test_wants_sandbox_and_strip():
    assert wants_sandbox("type hello in sandbox")
    assert wants_sandbox("click 1 2 in the vm")
    assert wants_sandbox("start sandbox")
    assert wants_sandbox("sandbox status")
    assert not wants_sandbox("type hello in chrome")
    assert not wants_sandbox("hello jarvis")
    from jarvis.tools.sandbox_route import decide_sandbox_route

    decided = decide_sandbox_route(
        "type hello in chrome",
        ask_model=lambda _p: '{"use_sandbox": true, "goal": false, "reason": "gui"}',
    )
    assert decided.use_sandbox is True
    assert decide_sandbox_route("type hello in chrome").use_sandbox is False

    assert strip_sandbox_hint("type hello in sandbox") == "type hello"
    assert strip_sandbox_hint("click 10 20 in the vm") == "click 10 20"
    assert strip_sandbox_hint("sandbox: type hi") == "type hi"


def test_parse_sandbox_command():
    assert parse_sandbox_command("start sandbox") == "start"
    assert parse_sandbox_command("stop sandbox") == "stop"
    assert parse_sandbox_command("sandbox status") == "status"
    assert parse_sandbox_command("sandbox screenshot") == "screenshot"
    assert parse_sandbox_command("type hi in sandbox") is None


def test_press_key_allowlist(tmp_path: Path):
    runner = _FakeRunner(
        [
            _proc("true\n"),
            _proc(""),
            _proc(""),
        ]
    )
    vm = VmController(
        config={"hijack_host_desktop": False, "compose_dir": "."},
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
        start_settle_sec=0,
    )
    bad = vm.press_key("rm -rf /")
    assert bad.ok is False
    ok = vm.press_key("enter")
    assert ok.ok is True
    flat = " ".join(" ".join(c) for c in runner.calls)
    assert "xdotool" in flat
    assert "pyautogui" not in flat


def test_ensure_ready_starts_when_down(tmp_path: Path):
    compose = tmp_path / "sandbox_vm"
    compose.mkdir()
    (compose / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    runner = _FakeRunner(
        [
            _proc("", "No such object", 1),  # status inspect — down
            _proc(""),  # compose up (no build)
            _proc("true\n"),  # start() status inspect
            _proc(""),  # start() xdpyinfo
            _proc("true\n"),  # ensure_ready poll inspect
            _proc(""),  # ensure_ready poll xdpyinfo
        ]
    )
    vm = VmController(
        config={
            "hijack_host_desktop": False,
            "compose_dir": "sandbox_vm",
            "compose_file": "docker-compose.yml",
        },
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
        start_settle_sec=0,
    )
    result = vm.ensure_ready(auto_start=True, wait_sec=0)
    assert result.ok is True
    assert any("compose" in c and "up" in c for c in runner.calls)


def test_open_browser_rejects_bad_url(tmp_path: Path):
    runner = _FakeRunner([_proc("true\n"), _proc("")])
    vm = VmController(
        config={"hijack_host_desktop": False, "compose_dir": "."},
        repo=tmp_path,
        runner=runner,
        which=lambda _n: "docker",
    )
    bad = vm.open_browser("file:///etc/passwd")
    assert bad.ok is False
