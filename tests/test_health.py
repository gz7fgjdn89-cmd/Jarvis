"""Mandatory sanity check before self-evolve merges (blueprint Phase 1 + Phase 5 gate)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import yaml

from jarvis.config import repo_root
from jarvis.core.orchestrator import BrainOrchestrator, ChatTurn, load_models_config
from jarvis.core.self_evolve import SelfEvolve
from jarvis.core.vram_manager import VramManager
from jarvis.system_check import run_system_check
from jarvis.tools.model_3d_worker import Model3DWorker
from jarvis.tools.vm_controller import VmController
from jarvis.tools.web_search import WebSearchTool


def test_blueprint_config_files_exist():
    root = repo_root()
    assert (root / "config" / "models.yaml").is_file()
    assert (root / "config" / "permissions.yaml").is_file()
    assert (root / "config" / "memory.yaml").is_file()
    assert (root / "main.py").is_file()
    assert (root / "sandbox_vm").is_dir()
    assert (root / "sandbox_vm" / "Dockerfile").is_file()
    assert (root / "sandbox_vm" / "docker-compose.yml").is_file()
    assert (root / "sandbox_vm" / "start.sh").is_file()
    assert (root / "scripts" / "windows" / "check-local-inference.ps1").is_file()
    assert (root / ".gitattributes").is_file()


def test_sandbox_entrypoint_is_lf():
    """CRLF shebang → 'bash\\r' exit 127 → Restarting → noVNC ERR_EMPTY_RESPONSE."""
    root = repo_root()
    start = (root / "sandbox_vm" / "start.sh").read_bytes()
    assert b"\r\n" not in start, "sandbox_vm/start.sh must be LF (not CRLF)"
    assert start.startswith(b"#!/usr/bin/env bash\n")
    gitattributes = (root / ".gitattributes").read_text(encoding="utf-8")
    assert "eol=lf" in gitattributes
    assert "start.sh" in gitattributes
    dockerfile = (root / "sandbox_vm" / "Dockerfile").read_text(encoding="utf-8")
    assert "sed" in dockerfile and r"\r" in dockerfile


def test_models_yaml_routing_rules():
    cfg = load_models_config()
    assert cfg["dispatcher"]["model"] == "qwen2.5:7b"
    assert "complex_code" in cfg["routing"]["force_grok_intents"]
    assert "deep_reasoning" in cfg["routing"]["force_grok_intents"]
    assert cfg["grok"]["model"] == "grok-4.7"
    ollama = cfg["dispatcher"]["ollama"]["host"]
    assert "11434" in ollama
    assert "1234" in cfg["dispatcher"]["lmstudio"]["host"]
    assert cfg["web_search"]["preferred_provider"] == "auto"


def test_permissions_yaml_no_host_hijack():
    path = repo_root() / "config" / "permissions.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert data["sandbox_vm"]["hijack_host_desktop"] is False


def test_intent_classification_simple_vs_heavy():
    def route_ask(prompt: str) -> str:
        marker = "User request:\n"
        text = prompt.split(marker, 1)[-1].strip().lower() if marker in prompt else ""
        if "open chrome" in text:
            return '{"use_sandbox": true, "goal": false, "reason": "gui"}'
        return '{"use_sandbox": false, "goal": false, "reason": "not sandbox"}'

    orch = BrainOrchestrator(route_ask=route_ask)
    assert orch.classify_intent("hello there") == "simple_chat"
    assert orch.classify_intent("please refactor the multi-file architecture") == "complex_code"
    assert orch.classify_intent("prove the tradeoffs with deep analysis") == "deep_reasoning"
    assert orch.classify_intent("search for AMD Vulkan drivers") == "web_search"
    assert orch.classify_intent("open chrome and go to https://example.com") == "desktop"
    assert (
        orch.classify_intent("search up the definition of grey on the web")
        == "web_search"
    )


def test_force_complex_code_routes_to_grok_without_key(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    orch = BrainOrchestrator()
    turn = orch.chat("design a multi-file architecture", force_intent="complex_code")
    assert turn.lane == "grok"
    assert turn.ok is False
    assert "XAI_API_KEY" in turn.text


def test_local_failure_fallback_mentions_engines(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)

    def boom(*_a, **_k):
        raise RuntimeError("down")

    orch = BrainOrchestrator()
    with patch.object(orch, "_chat_ollama", side_effect=boom):
        with patch.object(orch, "_chat_lmstudio", side_effect=boom):
            turn = orch.chat("what is 2+2?", force_intent="simple_chat")
    assert turn.ok is False
    assert turn.lane in {"error", "grok"}


def test_local_success_short_circuits_grok(monkeypatch):
    orch = BrainOrchestrator()
    fake = ChatTurn(
        intent="simple_chat",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="hi",
        ok=True,
        reason="test",
    )
    with patch.object(orch, "_chat_local", return_value=fake):
        turn = orch.chat("hello")
    assert turn.ok and turn.lane == "local" and turn.text == "hi"


def test_stubs_are_honest():
    # Phase 2: web_search is live (may hit network); empty query stays not-ok offline.
    assert WebSearchTool().search("").ok is False
    # Phase 3: VmController is live but refuses work without a running Docker sandbox.
    assert VmController(which=lambda _n: None).screenshot().ok is False
    assert Model3DWorker().generate("a cube").ok is False
    assert VramManager().unload().ok is True
    assert SelfEvolve().propose_fix("boom").ok is False


def test_sandbox_permissions_shape():
    path = repo_root() / "config" / "permissions.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    sb = data["sandbox_vm"]
    assert sb["hijack_host_desktop"] is False
    assert sb["container_name"] == "jarvis-sandbox"
    assert "6080" in sb["novnc_url"]
    assert sb["display"] == ":99"
    assert sb.get("auto_start") is True


def test_web_search_config_present():
    cfg = load_models_config()
    assert cfg["web_search"]["enabled"] is True
    assert "searxng" in cfg["web_search"]
    assert "duckduckgo" in cfg["web_search"]
    assert "web_search" in cfg["routing"]["intent_hints"]


def test_system_check_runs_without_crash():
    # Cloud agents will usually see unreachable localhost engines — still must return a report.
    report = run_system_check()
    assert report.host_os
    assert report.ollama.url
    assert report.lmstudio.url
    assert isinstance(report.vulkan_notes, list)
    assert len(report.vulkan_notes) >= 1


def test_main_py_check_help():
    # Import path used by `python main.py`
    import runpy
    import sys

    main_path = repo_root() / "main.py"
    assert main_path.is_file()
    argv = sys.argv
    try:
        sys.argv = ["main.py", "check", "--help"]
        try:
            runpy.run_path(str(main_path), run_name="__main__")
        except SystemExit as exc:
            assert exc.code == 0
    finally:
        sys.argv = argv
