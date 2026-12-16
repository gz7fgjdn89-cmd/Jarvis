"""Phase 2 web search + orchestrator routing tests (no live network required)."""

from __future__ import annotations

from unittest.mock import patch

from jarvis.core.orchestrator import BrainOrchestrator, ChatTurn
from jarvis.tools.web_search import (
    WebSearchHit,
    WebSearchResult,
    WebSearchTool,
    extract_search_query,
    format_hits_for_prompt,
)


SAMPLE_SEARX = {
    "results": [
        {
            "title": "AMD Radeon RX 5700",
            "url": "https://example.com/rx5700",
            "content": "8 GB GDDR6 RDNA graphics card.",
        },
        {
            "title": "Vulkan on AMD",
            "url": "https://example.com/vulkan",
            "content": "Vulkan backend notes.",
        },
    ]
}

SAMPLE_DDG_HTML = """
<html><body>
<a rel="nofollow" class="result__a" href="https://example.com/a">Alpha Result</a>
<a class="result__snippet" href="#">Alpha snippet about cats.</a>
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fb">Beta Result</a>
<a class="result__snippet" href="#">Beta snippet.</a>
</body></html>
"""


def test_extract_search_query_strips_prefixes():
    assert extract_search_query("search for AMD RX 5700") == "AMD RX 5700"
    assert extract_search_query("look up current events") == "current events"
    assert extract_search_query("/search vulkan drivers") == "/search vulkan drivers"
    assert extract_search_query("hello there") == "hello there"
    assert (
        extract_search_query("search up the definition of grey on the web")
        == "the definition of grey"
    )
    assert extract_search_query("look up grey online") == "grey"


def test_format_hits_for_prompt():
    text = format_hits_for_prompt(
        "cats",
        [{"title": "Cats", "url": "https://ex.com", "snippet": "meow"}],
        provider="duckduckgo",
    )
    assert "cats" in text and "https://ex.com" in text and "duckduckgo" in text


def test_searxng_provider_parses_json():
    tool = WebSearchTool(
        {
            "enabled": True,
            "preferred_provider": "searxng",
            "max_results": 5,
            "timeout_sec": 5,
            "searxng": {"enabled": True, "host": "http://127.0.0.1:8080", "path": "/search"},
            "duckduckgo": {"enabled": False},
        }
    )
    with patch("jarvis.tools.web_search._http_get_json", return_value=SAMPLE_SEARX):
        result = tool.search("RX 5700")
    assert result.ok
    assert result.provider == "searxng"
    assert len(result.hits) == 2
    assert result.hits[0]["url"] == "https://example.com/rx5700"


def test_duckduckgo_fallback_parses_html():
    tool = WebSearchTool(
        {
            "enabled": True,
            "preferred_provider": "duckduckgo",
            "max_results": 5,
            "timeout_sec": 5,
            "searxng": {"enabled": False},
            "duckduckgo": {"enabled": True, "html_url": "https://html.duckduckgo.com/html/"},
        }
    )
    with patch("jarvis.tools.web_search._http_post_form", return_value=SAMPLE_DDG_HTML):
        result = tool.search("cats")
    assert result.ok
    assert result.provider == "duckduckgo"
    assert len(result.hits) >= 2
    assert result.hits[0]["title"] == "Alpha Result"
    assert result.hits[1]["url"] == "https://example.com/b"


def test_auto_falls_back_when_searxng_down():
    tool = WebSearchTool(
        {
            "enabled": True,
            "preferred_provider": "auto",
            "max_results": 3,
            "timeout_sec": 5,
            "searxng": {"enabled": True, "host": "http://127.0.0.1:8080", "path": "/search"},
            "duckduckgo": {"enabled": True, "html_url": "https://html.duckduckgo.com/html/"},
        }
    )

    def boom(*_a, **_k):
        raise RuntimeError("connection refused")

    with patch("jarvis.tools.web_search._http_get_json", side_effect=boom):
        with patch("jarvis.tools.web_search._http_post_form", return_value=SAMPLE_DDG_HTML):
            result = tool.search("cats")
    assert result.ok and result.provider == "duckduckgo"


def test_disabled_search_returns_not_ok():
    tool = WebSearchTool({"enabled": False, "allow": False})
    result = tool.search("anything")
    assert result.ok is False
    assert "disabled" in result.summary.lower()


def test_intent_web_search():
    orch = BrainOrchestrator()
    assert orch.classify_intent("search for latest AMD drivers") == "web_search"
    assert orch.classify_intent("look up current events about Vulkan") == "web_search"
    assert orch.classify_intent("/search qwen2.5") == "web_search"
    assert orch.classify_intent("hello there") == "simple_chat"
    # Ferdinand HUD phrasing — must not fall through to simple_chat / local-only reply.
    assert (
        orch.classify_intent("search up the definition of grey on the web")
        == "web_search"
    )
    assert orch.classify_intent("look up the definition of grey online") == "web_search"
    assert orch.classify_intent("find the meaning of grey on the internet") == "web_search"
    assert BrainOrchestrator.looks_like_web_search(
        "search up the definition of grey on the web"
    )


def test_orchestrator_web_search_injects_hits_then_synthesizes():
    fake_search = WebSearchResult(
        ok=True,
        query="AMD RX 5700",
        summary="Live web search results…",
        hits=[{"title": "RX 5700", "url": "https://ex.com", "snippet": "8GB"}],
        provider="duckduckgo",
    )
    fake_local = ChatTurn(
        intent="web_search",
        lane="local",
        engine="ollama",
        model="qwen2.5:7b",
        text="The RX 5700 has 8 GB VRAM.",
        ok=True,
        reason="local ollama",
    )
    orch = BrainOrchestrator()
    with patch.object(orch.web_search, "search", return_value=fake_search):
        with patch.object(orch, "_chat_local", return_value=fake_local) as chat_local:
            turn = orch.chat("search for AMD RX 5700", force_intent="web_search")
    assert turn.ok and turn.intent == "web_search"
    assert turn.search_provider == "duckduckgo"
    assert turn.search_hits[0]["url"] == "https://ex.com"
    assert "8 GB" in turn.text
    # Augmented prompt must include search context
    assert chat_local.call_args is not None
    prompted = chat_local.call_args.args[0]
    assert "Live web search" in prompted or "RX 5700" in prompted


def test_orchestrator_returns_hits_when_llm_down():
    fake_search = WebSearchResult(
        ok=True,
        query="news",
        summary="1. Headline\n   URL: https://ex.com",
        hits=[{"title": "Headline", "url": "https://ex.com", "snippet": ""}],
        provider="searxng",
    )
    failed = ChatTurn(
        intent="web_search",
        lane="error",
        engine="none",
        model="qwen2.5:7b",
        text="down",
        ok=False,
        reason="no local engine",
    )
    orch = BrainOrchestrator()
    with patch.object(orch.web_search, "search", return_value=fake_search):
        with patch.object(orch, "_chat_local", return_value=failed):
            turn = orch.chat("search for news", force_intent="web_search")
    assert turn.ok is True
    assert turn.search_provider == "searxng"
    assert "https://ex.com" in turn.text
    assert "synthesis" in turn.reason.lower() or "skipped" in turn.reason.lower()


def test_web_search_hit_as_dict():
    hit = WebSearchHit(title="t", url="u", snippet="s")
    assert hit.as_dict() == {"title": "t", "url": "u", "snippet": "s"}
