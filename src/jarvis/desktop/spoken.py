"""Brief spoken lines for HUD TTS — doer assistant, not a chat monologue.

Full reply text stays in the chat pane; TTS speaks one short status/summary line.
"""

from __future__ import annotations

import re
from typing import Any

# Soft cap so edge-tts stays snappy; user reads the rest in chat.
DEFAULT_MAX_SPOKEN_CHARS = 110

_SKIP_PREFIXES = (
    "you said:",
    "lane:",
    "capture:",
    "note:",
    "outsource (",
    "engine:",
    "model:",
    "intent:",
    "search_provider:",
)

# Chip status → optional one-line spoken cue (action confirmations).
_STATUS_CUES: dict[str, str] = {
    "Searching…": "Searching the web.",
    "Analyzing…": "Analyzing.",
    "Talking to Grok…": "Outsourcing.",
    "On sandbox…": "Using my desktop.",
    "Starting sandbox…": "Starting my desktop.",
    "Typing…": "Typing.",
    "Acting…": "Acting.",
    "Listening…": "Listening.",
    "Updating…": "Updating.",
    "Checking updates…": "Checking for updates.",
    "Confirm action": "Confirm when ready.",
    "Memory…": "Memory updated.",
    "Working…": "Still working.",
    "Task done": "That task is finished.",
}

_META_LINE = re.compile(
    r"^(lane|capture|note|engine|model|intent|you said)\s*[:·]",
    re.IGNORECASE,
)


def spoken_status_cue(status: str | None) -> str:
    """Map a HUD chip status to a brief spoken confirmation, or empty."""
    text = (status or "").strip()
    if not text:
        return ""
    if text in _STATUS_CUES:
        return _STATUS_CUES[text]
    # Watching «Window»… → Watching.
    if text.startswith("Watching"):
        return "Watching."
    if text.startswith("Working"):
        return "Still working."
    return ""


def brief_spoken_line(
    reply: str | None,
    *,
    max_chars: int = DEFAULT_MAX_SPOKEN_CHARS,
    intent: str | None = None,
    ok: bool | None = None,
    desktop_action: bool = False,
    cancelled: bool = False,
) -> str:
    """
    Collapse a full chat reply into one short line a human assistant would say.

    Prefer action status over reading search hits / long reasoning aloud.
    """
    raw = (reply or "").strip()
    if not raw:
        return ""

    if cancelled:
        return _clip("Cancelled.", max_chars)

    if desktop_action and ok is True:
        # Prefer a crisp done cue when the reply is a long plan dump.
        first = _first_content_line(raw)
        if first and len(first) <= max_chars and not first.lower().startswith("dry-run"):
            return _clip(first, max_chars)
        return _clip("Done.", max_chars)

    if intent in ("desktop", "sandbox_agent") or (
        isinstance(intent, str) and intent.startswith("sandbox_")
    ):
        if ok is False:
            return _clip(_first_content_line(raw) or "Sandbox desktop unavailable.", max_chars)
        return _clip("Done on my desktop.", max_chars)

    if intent == "web_search":
        # Doer: confirm completion; user reads hits in chat.
        if ok is False:
            return _clip(_first_content_line(raw) or "Search failed.", max_chars)
        first = _first_content_line(raw)
        # If the model already opened with a short status, keep it.
        if first and len(first) <= max_chars and _looks_like_status(first):
            return _clip(first, max_chars)
        return _clip("Search complete.", max_chars)

    if intent in ("complex_code", "deep_reasoning"):
        if ok is False:
            return _clip(_first_content_line(raw) or "That failed.", max_chars)
        return _clip("Done.", max_chars)

    line = _first_content_line(raw)
    if not line:
        return ""

    # Multi-bullet screen describe / long dump → one cue, not a monologue.
    content_lines = _content_lines(raw)
    if len(content_lines) >= 3 or len(raw) > max_chars * 2:
        if _looks_like_status(line) and len(line) <= max_chars:
            return _clip(line, max_chars)
        if len(content_lines) >= 3:
            # Lists / screen bullets: user reads chat; TTS stays brief.
            return _clip("Ready — details in chat.", max_chars)
        return _clip(_first_sentence(line), max_chars)

    return _clip(_first_sentence(line), max_chars)


def attach_spoken(result: dict[str, Any], *, max_chars: int = DEFAULT_MAX_SPOKEN_CHARS) -> dict[str, Any]:
    """Ensure turn result dicts carry a ``spoken`` field for HUD TTS."""
    if not isinstance(result, dict):
        return result
    if result.get("spoken"):
        return result
    if result.get("needs_confirm"):
        # Confirm UI handles its own copy; avoid speaking the long confirm essay.
        summary = (result.get("action_summary") or "").strip()
        result["spoken"] = _clip(summary or "Confirm when ready.", max_chars)
        return result
    result["spoken"] = brief_spoken_line(
        result.get("reply"),
        max_chars=max_chars,
        intent=result.get("intent"),
        ok=result.get("ok"),
        desktop_action=bool(result.get("desktop_action")),
        cancelled=bool(result.get("cancelled")),
    )
    return result


def _content_lines(reply: str) -> list[str]:
    lines: list[str] = []
    for part in reply.splitlines():
        line = part.strip()
        if not line or line == "Analyzing…":
            continue
        lowered = line.lower()
        if any(lowered.startswith(p) for p in _SKIP_PREFIXES):
            continue
        if _META_LINE.match(line):
            continue
        line = re.sub(r"^[-*•]\s*", "", line).strip()
        if line:
            lines.append(line)
    return lines


def _first_content_line(reply: str) -> str:
    lines = _content_lines(reply)
    return lines[0] if lines else ""


def _first_sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    match = re.search(r"[.!?…](\s|$)", text)
    if match and match.start() >= 12:
        return text[: match.end()].strip()
    return text


def _looks_like_status(text: str) -> bool:
    lowered = text.lower().rstrip(".")
    cues = (
        "done",
        "ready",
        "search complete",
        "searching",
        "failed",
        "cancelled",
        "canceled",
        "complete",
        "systems online",
        "working",
        "analyzing",
        "good evening",
        "online",
    )
    if any(lowered == c or lowered.startswith(c + " ") for c in cues):
        return True
    # Very short imperative/status fragments only (not arbitrary bullets).
    return len(text) <= 28 and " " not in text.strip()


def _clip(text: str, max_chars: int) -> str:
    text = " ".join((text or "").split())
    if not text:
        return ""
    max_chars = max(24, int(max_chars))
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1].rstrip(" ,;:-")
    # Prefer word boundary.
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"
