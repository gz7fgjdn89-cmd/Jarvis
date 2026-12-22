"""Auto-routing: computer-use requests pick the sandbox without 'use your desktop'."""

from __future__ import annotations

from jarvis.core.orchestrator import BrainOrchestrator
from jarvis.tools.sandbox_route import (
    needs_sandbox_desktop,
    wants_host_desktop,
    wants_host_screen,
)


def test_computer_use_needs_sandbox_without_keyword():
    assert needs_sandbox_desktop("open chrome and go to https://example.com")
    assert needs_sandbox_desktop("browse to python.org")
    assert needs_sandbox_desktop('type "hello" in chrome')
    assert needs_sandbox_desktop("click 640 360")
    assert needs_sandbox_desktop("what do you see")
    assert needs_sandbox_desktop("what's on your screen")
    assert needs_sandbox_desktop("fill in the login form")
    assert needs_sandbox_desktop("type hi in sandbox")


def test_chat_and_web_search_do_not_need_sandbox():
    assert not needs_sandbox_desktop("hello there")
    assert not needs_sandbox_desktop("search for AMD Vulkan drivers")
    assert not needs_sandbox_desktop("search up the definition of grey on the web")
    assert not needs_sandbox_desktop("look up current events about Vulkan")
    assert not needs_sandbox_desktop("please refactor the multi-file architecture")


def test_host_screen_and_desktop_stay_off_sandbox():
    assert wants_host_screen("what's on my screen?")
    assert wants_host_desktop('type "hello" on my windows desktop')
    assert not needs_sandbox_desktop("what's on my screen?")
    assert not needs_sandbox_desktop('type "hello" on my windows desktop')
    assert not needs_sandbox_desktop("describe my desktop")


def test_orchestrator_classifies_desktop_intent():
    orch = BrainOrchestrator()
    assert orch.classify_intent("open chrome and visit https://example.com") == "desktop"
    assert orch.classify_intent('type "hello" in chrome') == "desktop"
    assert orch.classify_intent("search for AMD Vulkan drivers") == "web_search"
    assert orch.classify_intent("hello there") == "simple_chat"
    assert orch.classify_intent("search for cats in chrome") == "desktop"
    assert orch.classify_intent("remember that I prefer brief replies") == "memory"
