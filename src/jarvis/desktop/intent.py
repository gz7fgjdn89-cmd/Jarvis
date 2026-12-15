"""Parse HUD chat into desktop automation intents (type / search / focus / click)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class DesktopIntent:
    """High-level desktop skill request parsed from user text."""

    action: str  # focus_window | type_text | click | search
    text: str | None = None
    window_title: str | None = None
    x: int | None = None
    y: int | None = None
    heuristic: str | None = None  # address_bar | search_box
    meta: dict[str, Any] = field(default_factory=dict)

    def summary(self) -> str:
        if self.action == "focus_window":
            target = self.window_title or "window"
            return f"Focus window matching «{target}»"
        if self.action == "type_text":
            where = f" in «{self.window_title}»" if self.window_title else ""
            preview = (self.text or "")[:80]
            return f"Type «{preview}»{where}"
        if self.action == "search":
            where = f" in «{self.window_title}»" if self.window_title else " in browser"
            preview = (self.text or "")[:80]
            return f"Search «{preview}»{where}"
        if self.action == "click":
            if self.heuristic:
                return f"Click {self.heuristic.replace('_', ' ')}"
            return f"Click at ({self.x}, {self.y})"
        return f"Desktop action {self.action}"


_FOCUS = re.compile(
    r"^(?:focus|switch\s+to|activate|bring\s+up)\s+(.+)$",
    re.I,
)
_TYPE = re.compile(
    r"^type\s+(?:[\"“](.+?)[\"”]|'(.+?)'|(.+?))(?:\s+(?:in|into|on)\s+(.+))?$",
    re.I,
)
_SEARCH = re.compile(
    r"^(?:search(?:\s+for)?|google|bing)\s+(.+?)(?:\s+in\s+(.+))?$",
    re.I,
)
_CLICK_XY = re.compile(
    r"^click(?:\s+at)?\s+(\d+)\s*[, ]\s*(\d+)$",
    re.I,
)
_CLICK_HEURISTIC = re.compile(
    r"^click(?:\s+(?:the|on))?\s+"
    r"(address\s*bar|url\s*bar|omnibox|search(?:\s*box)?)$",
    re.I,
)

_BROWSER_ALIASES = {
    "browser": "Chrome",
    "chrome": "Chrome",
    "google chrome": "Chrome",
    "edge": "Edge",
    "msedge": "Edge",
    "microsoft edge": "Edge",
    "firefox": "Firefox",
    "brave": "Brave",
}

# Whole-utterance confirm / cancel — never route these to describe/VLM.
_CONFIRM_UTTERANCE = re.compile(
    r"^(?:confirm|yes|y|approve|ok|okay|go\s+ahead|do\s+it|proceed)[.!]?$",
    re.I,
)
_CANCEL_UTTERANCE = re.compile(
    r"^(?:cancel|no|n|abort|never\s*mind|stop)[.!]?$",
    re.I,
)


def is_confirm_utterance(user_text: str) -> bool:
    """True when the chat turn is only a confirm/yes/approve (not describe)."""
    text = (user_text or "").strip()
    return bool(text) and _CONFIRM_UTTERANCE.match(text) is not None


def is_cancel_utterance(user_text: str) -> bool:
    """True when the chat turn is only cancel/no/abort."""
    text = (user_text or "").strip()
    return bool(text) and _CANCEL_UTTERANCE.match(text) is not None


def _normalize_window(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip().strip("\"'").strip()
    if not text:
        return None
    key = text.lower()
    if key in _BROWSER_ALIASES:
        return _BROWSER_ALIASES[key]
    return text


def _looks_like_desktop_verb(lowered: str) -> bool:
    starters = (
        "type ",
        "search ",
        "search for ",
        "google ",
        "bing ",
        "focus ",
        "switch to ",
        "activate ",
        "bring up ",
        "click ",
        "click at ",
    )
    return any(lowered.startswith(s) for s in starters)


def parse_desktop_intent(user_text: str) -> DesktopIntent | None:
    """
    Return a DesktopIntent when the utterance is clearly a screen action.

    Conservative: only matches leading verbs so describe/chat turns stay describe.
    """
    text = (user_text or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if not _looks_like_desktop_verb(lowered):
        return None

    m = _CLICK_XY.match(text)
    if m:
        return DesktopIntent(action="click", x=int(m.group(1)), y=int(m.group(2)))

    m = _CLICK_HEURISTIC.match(text)
    if m:
        label = re.sub(r"\s+", " ", m.group(1).strip().lower())
        if "address" in label or "url" in label or label == "omnibox":
            heuristic = "address_bar"
        else:
            heuristic = "search_box"
        return DesktopIntent(action="click", heuristic=heuristic)

    m = _FOCUS.match(text)
    if m:
        return DesktopIntent(
            action="focus_window",
            window_title=_normalize_window(m.group(1)),
        )

    m = _SEARCH.match(text)
    if m:
        query = m.group(1).strip().strip("\"'")
        where = _normalize_window(m.group(2)) if m.group(2) else "Chrome"
        # "search for cats in browser" → browser alias
        if where and where.lower() in ("browser", "the browser"):
            where = "Chrome"
        return DesktopIntent(
            action="search",
            text=query,
            window_title=where or "Chrome",
        )

    m = _TYPE.match(text)
    if m:
        typed = (m.group(1) or m.group(2) or m.group(3) or "").strip()
        # Avoid swallowing "type something about my screen" style chat.
        if not typed:
            return None
        where = _normalize_window(m.group(4)) if m.group(4) else None
        return DesktopIntent(action="type_text", text=typed, window_title=where)

    return None
