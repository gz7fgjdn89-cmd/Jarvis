"""Decide when a request needs Jarvis's sandboxed desktop.

GUI work belongs in ``sandbox_vm`` (Docker + Xvfb + noVNC). The user does not
have to say "use your desktop" — computer-use phrasing is enough. Host Windows
mouse/keyboard stay unused unless the user explicitly asks for *their* screen
or *their* Windows desktop.
"""

from __future__ import annotations

import re

from jarvis.desktop.intent import parse_desktop_intent
from jarvis.tools.vm_controller import parse_sandbox_command, wants_sandbox

# User is talking about *their* Windows desktop / screen — keep the gated
# host path or the legacy capture→VLM glance.
_HOST_SCREEN_RE = re.compile(
    r"(?:"
    r"\bon my screen\b|"
    r"\bon my desktop\b|"
    r"\bon my (?:windows|pc|computer)\b|"
    r"\bmy screen\b|"
    r"\bmy desktop\b|"
    r"\bmy windows\b|"
    r"\bwindows desktop\b|"
    r"\bhost desktop\b|"
    r"\bthis pc\b|"
    r"\bmy pc\b|"
    r"\bmy computer\b"
    r")",
    re.I,
)

_HOST_ACTION_RE = re.compile(
    r"(?:"
    r"\bon my (?:windows|pc|computer|desktop|screen)\b|"
    r"\bon (?:the )?windows(?: desktop)?\b|"
    r"\bon (?:the )?host(?: desktop)?\b|"
    r"\bwindows desktop\b|"
    r"\bhost desktop\b|"
    r"\bmy windows\b"
    r")",
    re.I,
)

# Phase 2 web-search stays text/HTML unless the user wants a real browser GUI.
_WEB_SEARCH_KEEP_RE = re.compile(
    r"(?:"
    r"\bsearch(?:\s+up)?(?:\s+the\s+web)?(?:\s+for)?\b|"
    r"\blook\s+up\b|"
    r"\bon the web\b|"
    r"\bon the internet\b|"
    r"\bweb\s*search\b|"
    r"\bgoogle\b|"
    r"\bbing\b"
    r")",
    re.I,
)

_BROWSER_GUI_RE = re.compile(
    r"(?:"
    r"\bin (?:the )?(?:chrome|browser|chromium|firefox|edge)\b|"
    r"\bopen (?:the )?(?:chrome|browser|chromium|firefox)\b|"
    r"\bbrowse\b|"
    r"\bnavigate\b|"
    r"https?://"
    r")",
    re.I,
)

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)

_COMPUTER_USE_RE = re.compile(
    r"(?:"
    r"\b(?:open|launch|start)\s+(?:the\s+)?(?:chrome|chromium|firefox|browser|notepad)\b|"
    r"\b(?:browse|navigate|visit|go)\s+(?:to\s+)?(?:https?://|www\.|(?:[a-z0-9-]+\.)+[a-z]{2,})|"
    r"\bgo to\s+(?:https?://|www\.|[a-z0-9.-]+\.[a-z]{2,})|"
    r"\bopen\s+(?:https?://|www\.|(?:[a-z0-9-]+\.)+[a-z]{2,})|"
    r"\bvisit\s+|"
    r"\bclick\b|"
    r"\bdouble[- ]click\b|"
    r"\bright[- ]click\b|"
    r"\btype\s+|"
    r"\bfill(?:\s+in|\s+out)?\b|"
    r"\bscroll\b|"
    r"\bpress\s+(?:enter|return|tab|escape|esc)\b|"
    r"\bhit\s+enter\b|"
    r"\bsign\s*in\b|"
    r"\blog\s*in\b|"
    r"\blog\s*into\b|"
    r"\bdownload\b.+\b(?:from|file|page|site)\b|"
    r"\buse (?:your|the) (?:desktop|computer|browser|sandbox)\b|"
    r"\bon your (?:desktop|computer|screen)\b|"
    r"\byour (?:desktop|computer|screen)\b|"
    r"\bwhat do you see\b|"
    r"\bwhat(?:'s| is) on your screen\b|"
    r"\blook at your screen\b|"
    r"\bscreenshot your\b"
    r")",
    re.I,
)

_SEE_SANDBOX_RE = re.compile(
    r"(?:"
    r"\bwhat do you see\b|"
    r"\bwhat(?:'s| is) on your screen\b|"
    r"\blook at your screen\b|"
    r"\byour screen\b|"
    r"\byour desktop\b|"
    r"\bscreenshot your\b"
    r")",
    re.I,
)


def wants_host_screen(user_text: str) -> bool:
    """True when the user asked about *their* Windows screen (legacy VLM)."""
    text = (user_text or "").strip()
    if not text:
        return False
    if wants_sandbox(text):
        return False
    return _HOST_SCREEN_RE.search(text) is not None


def wants_host_desktop(user_text: str) -> bool:
    """True when GUI type/click is explicitly aimed at the Windows host."""
    text = (user_text or "").strip()
    if not text:
        return False
    if wants_sandbox(text):
        return False
    return _HOST_ACTION_RE.search(text) is not None


def extract_http_url(user_text: str) -> str | None:
    """First http(s) URL in the utterance, if any."""
    match = _URL_RE.search(user_text or "")
    if not match:
        return None
    return match.group(0).rstrip(").,;]")


def needs_sandbox_desktop(user_text: str) -> bool:
    """True when Jarvis should use the sandboxed desktop for this request."""
    text = (user_text or "").strip()
    if not text:
        return False
    if wants_host_desktop(text) or wants_host_screen(text):
        return False
    if wants_sandbox(text) or parse_sandbox_command(text) is not None:
        return True
    if _SEE_SANDBOX_RE.search(text):
        return True
    # Bare "search for …" / "look up …" stays Phase 2 web_search.
    if _WEB_SEARCH_KEEP_RE.search(text) and not _BROWSER_GUI_RE.search(text):
        return False
    if parse_desktop_intent(text) is not None:
        intent = parse_desktop_intent(text)
        # parse_desktop_intent("search for X") matches — keep web_search.
        if intent is not None and intent.action == "search":
            if _BROWSER_GUI_RE.search(text) or extract_http_url(text):
                return True
            return False
        return True
    if extract_http_url(text) and re.search(
        r"\b(?:open|browse|visit|go|navigate|check|read)\b", text, re.I
    ):
        return True
    return _COMPUTER_USE_RE.search(text) is not None


def sandbox_unavailable_prompt(detail: str = "") -> str:
    """Clear user-facing prompt when Docker/sandbox cannot be started."""
    extra = f" Detail: {detail}" if detail else ""
    return (
        "The sandboxed desktop is down, so I did not touch your Windows mouse. "
        "Start Docker Desktop (WSL2), then I can auto-start it — or run "
        "`jarvis sandbox start` / `cd sandbox_vm && docker compose up -d --build`. "
        "Watch at http://127.0.0.1:6080/vnc.html."
        + extra
    )
