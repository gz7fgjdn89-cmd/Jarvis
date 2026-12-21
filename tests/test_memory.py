"""Lasting local memory: store, secrets, retrieval, orchestrator, HUD, CLI."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from jarvis.cli import build_parser, cmd_memory
from jarvis.core.memory import (
    MemoryStore,
    jarvis_data_dir,
    looks_like_secret,
    memory_store_path,
    parse_memory_command,
)
from jarvis.core.orchestrator import BrainOrchestrator, ChatTurn
from jarvis.desktop.bridge import JarvisBridge
from jarvis.tools.web_search import WebSearchResult


def test_windows_data_dir_uses_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("JARVIS_DATA_DIR", raising=False)
    local = tmp_path / "AppData" / "Local"
    monkeypatch.setattr("jarvis.core.memory.sys.platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    assert jarvis_data_dir() == local / "Jarvis"
    assert memory_store_path() == local / "Jarvis" / "memory.json"


def test_override_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path / "custom"))
    assert jarvis_data_dir() == tmp_path / "custom"


def test_store_roundtrip_and_forget(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    added = store.remember("Prefers brief replies", kind="preference")
    assert added.ok
    mid = added.records[0].id
    listed = store.list_memories()
    assert len(listed) == 1
    assert listed[0].text == "Prefers brief replies"
    forgotten = store.forget(mid)
    assert forgotten.ok
    assert store.list_memories() == []


def test_secrets_are_refused(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    assert looks_like_secret("my api key is sk-abc123456789")
    refused = store.remember("password is hunter2")
    assert refused.ok is False
    assert refused.refused_secret is True
    assert store.list_memories() == []
    token = store.remember("XAI_API_KEY=xai-secretsecret")
    assert token.ok is False


def test_relevant_injects_name_and_matching_pref_not_unrelated(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    store.remember("User's name is Ferdinand", kind="name")
    store.remember("Always answer briefly", kind="instruction")
    store.remember("Prefers British TTS voice", kind="preference")
    store.remember("GPU is AMD RX 5700", kind="fact")

    hello = store.relevant("hello")
    kinds = {r.kind for r in hello}
    texts = " ".join(r.text for r in hello)
    assert "name" in kinds
    assert "instruction" in kinds
    assert "RX 5700" not in texts
    assert "British" not in texts

    voice = store.relevant("which TTS voice should you use?")
    voice_text = " ".join(r.text for r in voice)
    assert "British TTS" in voice_text

    gpu = store.relevant("how much VRAM does the RX 5700 have?")
    assert any("RX 5700" in r.text for r in gpu)


def test_parse_memory_commands():
    assert parse_memory_command("remember that I prefer tea").action == "remember"
    assert parse_memory_command("list memories").action == "list"
    assert parse_memory_command("what do you remember").action == "list"
    forget = parse_memory_command("forget m_abcd1234")
    assert forget is not None and forget.action == "forget"
    assert parse_memory_command("forget it") is None
    assert parse_memory_command("do you remember my name?") is None
    assert parse_memory_command("hello") is None


def test_orchestrator_remember_list_forget_without_llm(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    orch = BrainOrchestrator(memory=store)
    noted = orch.chat("remember that I prefer brief replies")
    assert noted.ok and noted.intent == "memory"
    assert "brief replies" in noted.text
    listed = orch.chat("list memories")
    assert listed.ok and "brief replies" in listed.text
    mid = store.list_memories()[0].id
    dropped = orch.chat(f"forget {mid}")
    assert dropped.ok
    assert store.list_memories() == []


def test_orchestrator_injects_relevant_memory_into_local_prompt(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    store.remember("User's name is Ferdinand", kind="name")
    store.remember("Prefers British TTS voice", kind="preference")
    orch = BrainOrchestrator(memory=store)
    fake = ChatTurn(
        intent="simple_chat",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="Good evening.",
        ok=True,
        reason="test",
    )
    with patch.object(orch, "_chat_local", return_value=fake) as chat_local:
        turn = orch.chat("hello")
    assert turn.ok
    prompted = chat_local.call_args.args[0]
    assert "Ferdinand" in prompted
    assert "British TTS" not in prompted
    assert "hello" in prompted


def test_orchestrator_ingests_implicit_preference(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    orch = BrainOrchestrator(memory=store)
    fake = ChatTurn(
        intent="simple_chat",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="Noted.",
        ok=True,
        reason="test",
    )
    with patch.object(orch, "_chat_local", return_value=fake):
        orch.chat("I prefer brief replies")
    texts = [r.text.lower() for r in store.list_memories()]
    assert any("brief replies" in t for t in texts)


def test_web_search_prompt_includes_relevant_memory(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    store.remember("GPU is AMD RX 5700", kind="fact")
    orch = BrainOrchestrator(memory=store)
    fake_search = WebSearchResult(
        ok=True,
        query="RX 5700 VRAM",
        summary="Live web search results…",
        hits=[{"title": "RX 5700", "url": "https://ex.com", "snippet": "8GB"}],
        provider="duckduckgo",
    )
    fake_local = ChatTurn(
        intent="web_search",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="8 GB.",
        ok=True,
        reason="local ollama",
    )
    with patch.object(orch.web_search, "search", return_value=fake_search):
        with patch.object(orch, "_chat_local", return_value=fake_local) as chat_local:
            turn = orch.chat("search for RX 5700 VRAM", force_intent="web_search")
    assert turn.ok
    prompted = chat_local.call_args.args[0]
    assert "RX 5700" in prompted
    assert "Relevant lasting memories" in prompted


def test_hud_remember_and_list_without_llm(tmp_path):
    store = MemoryStore(path=tmp_path / "memory.json")
    orch = BrainOrchestrator(memory=store)
    bridge = JarvisBridge(window=None, brain=orch)
    noted = bridge.run_smoke_turn("remember that my name is Ferdinand")
    assert noted["ok"] is True
    assert noted["intent"] == "memory"
    assert "Ferdinand" in noted["reply"]
    listed = bridge.run_smoke_turn("list memories")
    assert listed["ok"] is True
    assert "Ferdinand" in listed["reply"]
    helper = bridge.list_memories()
    assert helper["count"] == 1
    dropped = bridge.forget_memory(helper["memories"][0]["id"])
    assert dropped["ok"] is True
    assert bridge.list_memories()["count"] == 0


def test_cli_memory_list_add_forget(tmp_path, capsys):
    parser = build_parser()
    args = parser.parse_args(["memory", "add", "Prefers brief replies"])
    assert cmd_memory(args) == 0
    out = capsys.readouterr().out
    assert "Remembered" in out
    assert cmd_memory(Namespace(memory_action="list")) == 0
    listed = capsys.readouterr().out
    assert "brief replies" in listed
    from jarvis.core.memory import build_memory_store

    store_path = Path(tmp_path / "jarvis-data" / "memory.json")
    assert store_path.exists()

    mid = build_memory_store().list_memories()[0].id
    assert cmd_memory(Namespace(memory_action="forget", query=mid)) == 0
    assert "Forgot" in capsys.readouterr().out


def test_cli_refuses_secret(capsys):
    assert cmd_memory(Namespace(memory_action="add", text="api key sk-abcdefghijk")) == 1
    assert "secret" in capsys.readouterr().out.lower() or "not store" in capsys.readouterr().out.lower()
