"""Sandbox routing comes from local-model reasoning, not keyword lists."""

from __future__ import annotations

from jarvis.core.orchestrator import BrainOrchestrator
from jarvis.tools.sandbox_route import (
    decide_sandbox_route,
    needs_sandbox_desktop,
    parse_route_json,
    wants_host_desktop,
    wants_host_screen,
)


def _ask_from_request(mapping: dict[str, str]):
    def ask(prompt: str) -> str:
        marker = "User request:\n"
        text = prompt.split(marker, 1)[-1].strip().lower() if marker in prompt else prompt.lower()
        for needle, payload in mapping.items():
            if needle in text:
                return payload
        return '{"use_sandbox": false, "goal": false, "reason": "ordinary chat"}'

    return ask


_SANDBOX_YES = '{"use_sandbox": true, "goal": false, "reason": "needs a browser GUI"}'
_GOAL_YES = '{"use_sandbox": true, "goal": true, "reason": "research goal needs sites"}'
_SANDBOX_NO = '{"use_sandbox": false, "goal": false, "reason": "text is enough"}'


def test_model_decides_sandbox_not_keywords():
    ask = _ask_from_request(
        {
            "open chrome": _SANDBOX_YES,
            "research marketing": _GOAL_YES,
            "click 640": _SANDBOX_YES,
        }
    )
    opened = decide_sandbox_route("open chrome and go to https://example.com", ask_model=ask)
    assert opened.use_sandbox is True
    assert opened.source == "model"
    research = decide_sandbox_route("research marketing strategies", ask_model=ask)
    assert research.use_sandbox is True
    assert research.goal is True
    # Same GUI words, but the model said no — keywords must not override.
    refused = decide_sandbox_route(
        "open chrome and go to https://example.com",
        ask_model=lambda _p: _SANDBOX_NO,
    )
    assert refused.use_sandbox is False
    assert refused.source == "model"


def test_unavailable_model_does_not_keyword_route_to_sandbox():
    assert needs_sandbox_desktop("open chrome and go to https://example.com") is False
    assert needs_sandbox_desktop("research marketing strategies") is False
    assert needs_sandbox_desktop("hello there") is False
    down = decide_sandbox_route("browse to python.org", ask_model=None)
    assert down.use_sandbox is False
    assert down.source == "unavailable"


def test_explicit_sandbox_operator_and_host_safety():
    assert decide_sandbox_route("type hi in sandbox").use_sandbox is True
    assert decide_sandbox_route("type hi in sandbox").source == "explicit"
    assert wants_host_screen("what's on my screen?")
    assert wants_host_desktop('type "hello" on my windows desktop')
    host = decide_sandbox_route(
        "what's on my screen?",
        ask_model=lambda _p: _SANDBOX_YES,
    )
    assert host.use_sandbox is False
    assert host.source == "safety"
    desk = decide_sandbox_route(
        'type "hello" on my windows desktop',
        ask_model=lambda _p: _SANDBOX_YES,
    )
    assert desk.use_sandbox is False


def test_parse_route_json_from_prose():
    data = parse_route_json('Sure.\n{"use_sandbox": true, "goal": true, "reason": "sites"}\n')
    assert data == {"use_sandbox": True, "goal": True, "reason": "sites"}


def test_orchestrator_classifies_from_injected_local_router():
    ask = _ask_from_request(
        {
            "open chrome": _SANDBOX_YES,
            "research marketing": _GOAL_YES,
            "type \"hello\" in chrome": _SANDBOX_YES,
        }
    )
    orch = BrainOrchestrator(route_ask=ask)
    assert orch.classify_intent("open chrome and visit https://example.com") == "desktop"
    assert orch.classify_intent('type "hello" in chrome') == "desktop"
    assert orch.classify_intent("research marketing strategies") == "desktop"
    assert orch.reason_sandbox("research marketing strategies").goal is True
    # Without a sandbox yes from the model, web-search heuristics still apply.
    assert orch.classify_intent("search for AMD Vulkan drivers") == "web_search"
    assert orch.classify_intent("hello there") == "simple_chat"
    assert orch.classify_intent("remember that I prefer brief replies") == "memory"


def test_orchestrator_does_not_route_sandbox_when_model_refuses():
    orch = BrainOrchestrator(route_ask=lambda _p: _SANDBOX_NO)
    assert orch.classify_intent("open chrome and visit https://example.com") != "desktop"
    assert orch.classify_intent("click 640 360") != "desktop"
