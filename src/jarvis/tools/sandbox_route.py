"""Decide when a request needs Jarvis's sandboxed desktop.

The local dispatcher (Qwen2.5-7B) reasons about the task. Keyword and phrase
lists are not the sandbox router. Host Windows mouse/keyboard stay unused
unless the user explicitly asks for *their* screen or *their* Windows desktop
— that host-safety check is a guardrail, not a task router.

Operator commands that name the sandbox (`start sandbox`, `in the vm`) still
go to the VM without a model call.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, Callable

from jarvis.tools.vm_controller import parse_sandbox_command, wants_sandbox

log = logging.getLogger(__name__)

AskModelFn = Callable[[str], str]

# Safety only: the user is talking about *their* Windows desktop / screen.
# These phrases keep the gated host path. They do not decide sandbox use.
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

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
_JSON_OBJ_RE = re.compile(r"\{.*\}", re.S)

ROUTE_PROMPT = """You are Jarvis's local task router on a Windows PC.
Decide whether this request needs Jarvis's sandboxed Linux desktop (Docker Chromium, watched at http://127.0.0.1:6080/vnc.html).
The user's Windows mouse must never be used for GUI work.

Use the sandbox when the job needs a real browser or GUI, including:
- researching by opening Chrome, searching, and reading sites
- browsing, clicking, typing in apps, filling forms, checking a page visually
- a goal where Jarvis must invent the steps instead of waiting for click/type instructions

Do not use the sandbox for:
- greetings, explanations from knowledge, coding, or lasting-memory commands
- a simple lookup that text web search can answer without operating a browser
- questions about the user's own Windows screen or Windows desktop

Reply with one JSON object and nothing else:
{"use_sandbox": true, "goal": true, "reason": "short"}
goal is true when Jarvis must figure out the steps itself (browser, search, read, report).
"""


@dataclass(frozen=True)
class SandboxRouteDecision:
    """Local-model (or safety/operator) decision about the sandboxed desktop."""

    use_sandbox: bool
    goal: bool
    reason: str
    source: str
    raw: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "use_sandbox": self.use_sandbox,
            "goal": self.goal,
            "reason": self.reason,
            "source": self.source,
            "raw": self.raw,
        }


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


def parse_route_json(raw: str) -> dict[str, Any] | None:
    """Extract the first JSON object from a router reply."""
    text = (raw or "").strip()
    if not text:
        return None
    data: Any = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = _JSON_OBJ_RE.search(text)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "1", "sandbox", "desktop"}:
            return True
        if lowered in {"false", "no", "0", "chat", "none"}:
            return False
    return None


def decision_from_model_json(data: dict[str, Any], *, raw: str = "") -> SandboxRouteDecision | None:
    """Turn a parsed router object into a decision, or None if unreadable."""
    use = _as_bool(data.get("use_sandbox"))
    if use is None:
        lane = str(data.get("lane") or data.get("intent") or "").strip().lower()
        if lane in {"sandbox", "desktop", "computer_use", "goal"}:
            use = True
        elif lane in {"chat", "web_search", "local", "grok", "memory", "host"}:
            use = False
    if use is None:
        return None
    goal_flag = _as_bool(data.get("goal"))
    if goal_flag is None:
        goal_flag = bool(use)
    reason = str(data.get("reason") or "local model route").strip() or "local model route"
    return SandboxRouteDecision(
        use_sandbox=bool(use),
        goal=bool(goal_flag) if use else False,
        reason=reason,
        source="model",
        raw=raw,
    )


def route_prompt_for(user_text: str) -> str:
    return f"{ROUTE_PROMPT}\nUser request:\n{(user_text or '').strip()}\n"


def decide_sandbox_route(
    user_text: str,
    *,
    ask_model: AskModelFn | None = None,
) -> SandboxRouteDecision:
    """Ask the local model whether this task needs the sandboxed desktop.

    Does not use keyword/phrase rules to pick the sandbox lane. If the local
    model is missing or returns unreadable JSON, ``use_sandbox`` is False and
    ``source`` is ``unavailable`` — callers then use the ordinary chat /
    web-search / host-screen lanes. ``jarvis desktop`` still forces the VM.
    """
    text = (user_text or "").strip()
    if not text:
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason="empty request",
            source="empty",
        )
    if wants_host_desktop(text) or wants_host_screen(text):
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason="explicit Windows host screen or desktop",
            source="safety",
        )
    if wants_sandbox(text) or parse_sandbox_command(text) is not None:
        return SandboxRouteDecision(
            use_sandbox=True,
            goal=False,
            reason="sandbox operator command",
            source="explicit",
        )
    if ask_model is None:
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason="local router unavailable",
            source="unavailable",
        )
    raw = ""
    try:
        raw = str(ask_model(route_prompt_for(text)) or "")
    except Exception as exc:  # noqa: BLE001 — routing must not crash a turn
        log.warning("sandbox router model failed: %s", exc)
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason=f"local router failed: {exc}",
            source="unavailable",
        )
    parsed = parse_route_json(raw)
    if parsed is None:
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason="local router returned unreadable JSON",
            source="unavailable",
            raw=raw,
        )
    decision = decision_from_model_json(parsed, raw=raw)
    if decision is None:
        return SandboxRouteDecision(
            use_sandbox=False,
            goal=False,
            reason="local router JSON missing use_sandbox",
            source="unavailable",
            raw=raw,
        )
    return decision


def needs_sandbox_desktop(
    user_text: str,
    *,
    ask_model: AskModelFn | None = None,
) -> bool:
    """True when the local router (or an operator sandbox command) chose the VM."""
    return decide_sandbox_route(user_text, ask_model=ask_model).use_sandbox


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
