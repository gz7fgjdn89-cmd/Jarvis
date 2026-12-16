"""Local web search stub — SearXNG / DuckDuckGo land in Phase 2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class WebSearchResult:
    ok: bool
    query: str
    summary: str
    hits: list[dict[str, Any]]


class WebSearchTool:
    """Phase 1 stub: no network scrape yet."""

    name = "web_search"

    def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        return WebSearchResult(
            ok=False,
            query=query,
            summary=(
                "web_search is a Phase 2 stub. "
                f"Would search for {query!r} (max_results={max_results}) via local SearXNG/DDG."
            ),
            hits=[],
        )
