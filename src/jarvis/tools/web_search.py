"""Local-first web search — SearXNG (optional Docker) + DuckDuckGo HTML fallback.

Zero cloud search credits. Stdlib HTTP only (no extra pip deps).
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from typing import Any

from jarvis.config import load_yaml, repo_root

log = logging.getLogger(__name__)

# Real browser UA — DDG HTML often serves an anomaly/captcha challenge to bot UAs.
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
_TAG_RE = re.compile(r"<[^>]+>")
_RESULT_BLOCK_RE = re.compile(
    r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>'
    r'.*?(?:class="result__snippet"[^>]*>(.*?)</(?:a|td|div)|$)',
    re.I | re.S,
)
_LITE_LINK_RE = re.compile(
    r'<a[^>]+rel="nofollow"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.I | re.S,
)
_QUERY_PREFIX_RE = re.compile(
    r"^(?:"
    r"search(?:\s+up)?(?:\s+the\s+web)?(?:\s+for)?|"
    r"web\s*search(?:\s*for)?|"
    r"look\s*up|"
    r"google|"
    r"bing|"
    r"find\s+(?:online|on\s+the\s+web)|"
    r"what(?:'s|\s+is)\s+the\s+latest\s+on|"
    r"news\s+about"
    r")\s*[:\-]?\s*",
    re.I,
)
# Trailing location cues: "… on the web" / "… online"
_QUERY_SUFFIX_RE = re.compile(
    r"\s+(?:on\s+the\s+web|on\s+the\s+internet|online)\s*[.?!]*\s*$",
    re.I,
)


@dataclass(frozen=True)
class WebSearchHit:
    title: str
    url: str
    snippet: str

    def as_dict(self) -> dict[str, str]:
        return {"title": self.title, "url": self.url, "snippet": self.snippet}


@dataclass(frozen=True)
class WebSearchResult:
    ok: bool
    query: str
    summary: str
    hits: list[dict[str, Any]] = field(default_factory=list)
    provider: str = ""


def load_web_search_config(config_dir: Path | None = None) -> dict[str, Any]:
    root = config_dir or (repo_root() / "config")
    models = load_yaml(root / "models.yaml")
    perms = load_yaml(root / "permissions.yaml")
    cfg = dict(models.get("web_search") or {})
    perm = dict(perms.get("web_search") or {})
    if "allow" in perm:
        cfg["allow"] = bool(perm["allow"])
    return cfg


def extract_search_query(message: str) -> str:
    """Strip common 'search for …' / '… on the web' phrasing; otherwise return the message."""
    text = message.strip()
    stripped = _QUERY_PREFIX_RE.sub("", text).strip()
    stripped = _QUERY_SUFFIX_RE.sub("", stripped).strip()
    return stripped or text


def format_hits_for_prompt(query: str, hits: list[dict[str, Any]], *, provider: str) -> str:
    if not hits:
        return f"Web search for {query!r} via {provider} returned no hits."
    lines = [
        f"Live web search results for {query!r} (provider={provider}).",
        "Use these facts; cite titles/URLs when relevant. Do not invent sources.",
        "",
    ]
    for i, hit in enumerate(hits, start=1):
        title = str(hit.get("title") or "(untitled)").strip()
        url = str(hit.get("url") or "").strip()
        snippet = str(hit.get("snippet") or "").strip()
        lines.append(f"{i}. {title}")
        if url:
            lines.append(f"   URL: {url}")
        if snippet:
            lines.append(f"   {snippet}")
    return "\n".join(lines)


def _strip_html(raw: str) -> str:
    text = _TAG_RE.sub(" ", unescape(raw or ""))
    return re.sub(r"\s+", " ", text).strip()


def _http_get_bytes(url: str, *, timeout: float, headers: dict[str, str] | None = None) -> bytes:
    req_headers = {"User-Agent": _USER_AGENT, "Accept": "*/*"}
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"unreachable {url}: {exc.reason}") from exc


def _http_get_json(url: str, *, timeout: float) -> dict[str, Any]:
    raw = _http_get_bytes(
        url,
        timeout=timeout,
        headers={"Accept": "application/json"},
    )
    parsed = json.loads(raw.decode("utf-8") if raw else "{}")
    if not isinstance(parsed, dict):
        raise RuntimeError(f"unexpected JSON from {url}")
    return parsed


def _http_post_form(url: str, form: dict[str, str], *, timeout: float) -> str:
    body = urllib.parse.urlencode(form).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "User-Agent": _USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://html.duckduckgo.com/",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"unreachable {url}: {exc.reason}") from exc


def _normalize_ddg_href(href: str) -> str:
    href = unescape(href.strip())
    if href.startswith("//"):
        href = "https:" + href
    # DDG wraps outbound links: /l/?uddg=<urlencoded>
    if "uddg=" in href:
        parsed = urllib.parse.urlparse(href)
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return urllib.parse.unquote(qs["uddg"][0])
    return href


class WebSearchTool:
    """SearXNG first (local), DuckDuckGo HTML fallback (no Docker)."""

    name = "web_search"

    def __init__(
        self,
        cfg: dict[str, Any] | None = None,
        *,
        config_dir: Path | None = None,
    ) -> None:
        self.cfg = cfg if cfg is not None else load_web_search_config(config_dir)

    @property
    def enabled(self) -> bool:
        if self.cfg.get("allow") is False:
            return False
        return bool(self.cfg.get("enabled", True))

    def search(self, query: str, *, max_results: int | None = None) -> WebSearchResult:
        q = (query or "").strip()
        if not q:
            return WebSearchResult(
                ok=False,
                query="",
                summary="Empty search query.",
                hits=[],
                provider="",
            )
        if not self.enabled:
            return WebSearchResult(
                ok=False,
                query=q,
                summary="web_search is disabled in config (models.yaml / permissions.yaml).",
                hits=[],
                provider="",
            )

        limit = int(max_results if max_results is not None else self.cfg.get("max_results") or 5)
        limit = max(1, min(limit, 20))
        preferred = str(self.cfg.get("preferred_provider") or "auto").lower()
        timeout = float(self.cfg.get("timeout_sec") or 15)
        errors: list[str] = []

        providers = self._provider_order(preferred)
        for provider in providers:
            try:
                if provider == "searxng":
                    hits = self._search_searxng(q, limit=limit, timeout=timeout)
                else:
                    hits = self._search_duckduckgo(q, limit=limit, timeout=timeout)
                if hits:
                    summary = format_hits_for_prompt(
                        q, [h.as_dict() for h in hits], provider=provider
                    )
                    return WebSearchResult(
                        ok=True,
                        query=q,
                        summary=summary,
                        hits=[h.as_dict() for h in hits],
                        provider=provider,
                    )
                errors.append(f"{provider}: no hits")
            except Exception as exc:
                log.warning("web_search %s failed: %s", provider, exc)
                errors.append(f"{provider}: {exc}")

        return WebSearchResult(
            ok=False,
            query=q,
            summary="Web search failed. " + "; ".join(errors) if errors else "Web search failed.",
            hits=[],
            provider="",
        )

    def _provider_order(self, preferred: str) -> list[str]:
        ddg_enabled = bool((self.cfg.get("duckduckgo") or {}).get("enabled", True))
        searx_cfg = dict(self.cfg.get("searxng") or {})
        searx_enabled = bool(searx_cfg.get("enabled", True))

        if preferred == "duckduckgo":
            order = ["duckduckgo"]
            if searx_enabled:
                order.append("searxng")
        elif preferred == "searxng":
            order = ["searxng"]
            if ddg_enabled:
                order.append("duckduckgo")
        else:
            # auto: try local SearXNG first, then DDG (day-one without Docker)
            order = []
            if searx_enabled:
                order.append("searxng")
            if ddg_enabled:
                order.append("duckduckgo")
        return order or ["duckduckgo"]

    def _search_searxng(self, query: str, *, limit: int, timeout: float) -> list[WebSearchHit]:
        searx = dict(self.cfg.get("searxng") or {})
        host = str(searx.get("host") or "http://127.0.0.1:8080").rstrip("/")
        path = str(searx.get("path") or "/search")
        params = urllib.parse.urlencode(
            {
                "q": query,
                "format": "json",
                "language": str(searx.get("language") or "en"),
            }
        )
        url = f"{host}{path}?{params}"
        data = _http_get_json(url, timeout=timeout)
        hits: list[WebSearchHit] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            link = str(item.get("url") or item.get("pretty_url") or "").strip()
            snippet = str(item.get("content") or item.get("snippet") or "").strip()
            if not link and not title:
                continue
            hits.append(WebSearchHit(title=title or link, url=link, snippet=snippet))
            if len(hits) >= limit:
                break
        return hits

    def _search_duckduckgo(self, query: str, *, limit: int, timeout: float) -> list[WebSearchHit]:
        ddg = dict(self.cfg.get("duckduckgo") or {})
        html_url = str(ddg.get("html_url") or "https://html.duckduckgo.com/html/")
        html = _http_post_form(
            html_url,
            {"q": query, "b": "", "kl": str(ddg.get("region") or "us-en")},
            timeout=timeout,
        )
        if self._is_ddg_challenge(html):
            raise RuntimeError(
                "DuckDuckGo returned a bot challenge page; "
                "retry from your PC or start local SearXNG (deploy/searxng)."
            )
        hits = self._parse_ddg_html(html, limit=limit)
        if hits:
            return hits
        # Lite page as second HTML shape
        lite_base = str(ddg.get("lite_url") or "https://lite.duckduckgo.com/lite/")
        lite_url = f"{lite_base}?{urllib.parse.urlencode({'q': query})}"
        lite_html = _http_get_bytes(
            lite_url,
            timeout=timeout,
            headers={
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": "https://lite.duckduckgo.com/",
            },
        ).decode("utf-8", errors="replace")
        if self._is_ddg_challenge(lite_html):
            raise RuntimeError(
                "DuckDuckGo lite returned a bot challenge; "
                "retry from your PC or start local SearXNG (deploy/searxng)."
            )
        return self._parse_ddg_lite(lite_html, limit=limit)

    @staticmethod
    def _is_ddg_challenge(html: str) -> bool:
        lower = html.lower()
        return "anomaly-modal" in lower or "bots use duckduckgo too" in lower

    def _parse_ddg_html(self, html: str, *, limit: int) -> list[WebSearchHit]:
        hits: list[WebSearchHit] = []
        for match in _RESULT_BLOCK_RE.finditer(html):
            url = _normalize_ddg_href(match.group(1))
            title = _strip_html(match.group(2))
            snippet = _strip_html(match.group(3) or "")
            if not url or url.startswith("javascript:"):
                continue
            if not title:
                title = url
            hits.append(WebSearchHit(title=title, url=url, snippet=snippet))
            if len(hits) >= limit:
                break
        return hits

    def _parse_ddg_lite(self, html: str, *, limit: int) -> list[WebSearchHit]:
        hits: list[WebSearchHit] = []
        seen: set[str] = set()
        for match in _LITE_LINK_RE.finditer(html):
            url = _normalize_ddg_href(match.group(1))
            title = _strip_html(match.group(2))
            if not url or url in seen or url.startswith("javascript:"):
                continue
            if "duckduckgo.com" in urllib.parse.urlparse(url).netloc and "/y.js" in url:
                continue
            seen.add(url)
            hits.append(WebSearchHit(title=title or url, url=url, snippet=""))
            if len(hits) >= limit:
                break
        return hits
