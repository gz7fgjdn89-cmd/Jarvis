"""Sandboxed desktop agent — see, click, type, browse, read, report.

Uses ``VmController`` only (Docker Xvfb + xdotool). The Windows host mouse is
never moved. Goal tasks (for example ``research marketing strategies``) let
the local dispatcher invent the steps: open Chrome, search, read sites, and
report back. One-shot type / click / open-URL asks still run directly.

This is a practical local stand-in for a Grok Bot computer, not a full
UI-TARS / continuous computer-use policy.
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from jarvis.config import load_configs, load_yaml, repo_root
from jarvis.core.task_progress import (
    TaskStore,
    get_task_store,
    looks_like_task_status_ask,
)
from jarvis.core.types import ContextPacket
from jarvis.desktop.intent import parse_desktop_intent
from jarvis.tools.sandbox_route import extract_http_url, sandbox_unavailable_prompt
from jarvis.tools.vm_controller import (
    VmActionResult,
    VmController,
    is_search_engine_url,
    load_sandbox_config,
    parse_sandbox_command,
    strip_sandbox_hint,
    unwrap_result_href,
)
from jarvis.tools.web_search import WebSearchResult, WebSearchTool, format_hits_for_prompt

log = logging.getLogger(__name__)

SeeFn = Callable[[Path | None], str]
PlanFn = Callable[[str, str, list[str]], dict[str, Any] | None]
ChatFn = Callable[[str], str]
SearchFn = Callable[[str], Any]

_JSON_OBJ_RE = re.compile(r"\{.*\}", re.S)
_WWW_RE = re.compile(r"\b((?:www\.)[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s]*)?)", re.I)
_BARE_DOMAIN_RE = re.compile(
    r"\b(?:go to|open|visit|browse(?:\s+to)?)\s+"
    r"((?:[a-z0-9-]+\.)+[a-z]{2,})(?:/\S*)?",
    re.I,
)
_HREF_RE = re.compile(r"https?://[^\s<>\"']+", re.I)

_PLANNER_PROMPT = """You operate a 1280x720 Linux desktop (Chromium + XFCE) for Jarvis.
The Windows host mouse is never used. Complete the user's GOAL. Invent the steps.
Do not wait for the user to say click, type, or open Chrome.

Reply with ONE JSON object and nothing else. Allowed actions:
{"action":"search","query":"..."}
{"action":"open_browser","url":"https://example.com"}
{"action":"read_page"}
{"action":"click","x":640,"y":360}
{"action":"type","text":"..."}
{"action":"key","key":"Return"}
{"action":"scroll","direction":"down"}
{"action":"wait"}
{"action":"done","report":"short summary of what you found or did"}

Typical research loop: search → open a result URL → read_page
→ open another result (for ESP32-S3 that is Espressif and DigiKey) → read_page → done.
Search uses Jarvis web_search (SearXNG, then DuckDuckGo HTTP). Do not open
html.duckduckgo.com or any bot-challenge page, and do not try to solve a captcha.
Open the destination result URLs in Chromium and read those pages.
Use the screen description and page notes. Do not invent coordinates you cannot justify.
If the goal is finished, use action done with a report grounded in what you read.
"""

_SYNTH_PROMPT = """You are Jarvis reporting back after using the sandboxed desktop.
Write a concise answer to the user's goal using only the notes below.
Do not invent sources. Mention that the work ran in the sandbox, not on the Windows desktop.
"""


@dataclass
class DesktopAgentResult:
    ok: bool
    text: str
    reason: str
    screenshot_path: str = ""
    novnc_url: str = ""
    steps: list[str] = field(default_factory=list)
    started: bool = False
    hijack_host_desktop: bool = False
    goal: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "text": self.text,
            "reason": self.reason,
            "screenshot_path": self.screenshot_path,
            "novnc_url": self.novnc_url,
            "steps": list(self.steps),
            "started": self.started,
            "hijack_host_desktop": False,
            "goal": self.goal,
        }


class DesktopAgent:
    """See → plan → act loop inside sandbox_vm."""

    def __init__(
        self,
        vm: VmController | None = None,
        *,
        config: dict[str, Any] | None = None,
        see: SeeFn | None = None,
        plan: PlanFn | None = None,
        chat: ChatFn | None = None,
        max_steps: int | None = None,
        auto_start: bool | None = None,
        progress: TaskStore | None = None,
        web_search: SearchFn | Any | None = None,
    ) -> None:
        self.cfg = dict(config) if config is not None else load_agent_config()
        self.vm = vm or VmController(self.cfg)
        self.see = see
        self.plan = plan
        self.chat = chat
        self.progress = progress
        self.web_search = web_search
        self.max_steps = int(
            max_steps
            if max_steps is not None
            else self.cfg.get("agent_max_steps") or 8
        )
        self.goal_max_steps = int(self.cfg.get("goal_max_steps") or max(self.max_steps, 16))
        self.auto_start = (
            bool(self.cfg.get("auto_start", True))
            if auto_start is None
            else bool(auto_start)
        )
        self.novnc_url = str(
            self.cfg.get("novnc_url") or getattr(self.vm, "novnc_url", "http://127.0.0.1:6080")
        ).rstrip("/")
        if not self.novnc_url.endswith("/vnc.html"):
            self.watch_url = f"{self.novnc_url}/vnc.html"
        else:
            self.watch_url = self.novnc_url
        self._last_url = ""
        self._page_notes: list[str] = []
        self._result_links: list[str] = []
        self._opened_results: list[str] = []
        self._read_urls: list[str] = []
        self._searched = False
        self.research_result_pages = int(self.cfg.get("research_result_pages") or 3)

    def _store(self) -> TaskStore:
        return self.progress if self.progress is not None else get_task_store()

    def _note(
        self,
        *,
        doing: str,
        current_step: str = "",
        action: str | None = None,
        step_index: int | None = None,
        step_budget: int | None = None,
    ) -> None:
        try:
            self._store().update(
                doing=doing,
                current_step=current_step or doing,
                action=action,
                step_index=step_index,
                step_budget=step_budget,
                novnc_url=self.watch_url,
            )
        except Exception as exc:  # noqa: BLE001 — progress must never crash the loop
            log.debug("task progress update skipped: %s", exc)

    def run(self, task: str, *, goal: bool | None = None) -> DesktopAgentResult:
        """Execute ``task`` on the sandboxed desktop and report back."""
        text = (task or "").strip()
        if not text:
            return DesktopAgentResult(
                ok=False,
                text="No desktop task given.",
                reason="empty task",
                novnc_url=self.watch_url,
            )

        if looks_like_task_status_ask(text):
            snap = self._store().snapshot()
            return DesktopAgentResult(
                ok=True,
                text=snap.format_reply(),
                reason="task status",
                novnc_url=snap.novnc_url or self.watch_url,
                steps=list(snap.recent_actions),
                goal=False,
            )

        control = parse_sandbox_command(text)
        if control in {"start", "stop", "status"}:
            return self._run_control(control)

        store = self._store()
        live = store.snapshot()
        if live.is_active:
            return DesktopAgentResult(
                ok=True,
                text=live.format_busy_reply(),
                reason="task already running",
                novnc_url=live.novnc_url or self.watch_url,
                steps=list(live.recent_actions),
                goal=True,
            )

        budget = self.goal_max_steps if goal is not False else max(1, self.max_steps)
        store.start(
            text,
            lane="sandbox",
            novnc_url=self.watch_url,
            step_budget=budget,
            doing="Preparing the sandboxed desktop",
            current_step="Starting",
        )
        try:
            result = self._run_started(text, goal=goal)
        except Exception as exc:  # noqa: BLE001
            store.finish(ok=False, result_preview=str(exc), doing="Task failed")
            raise
        preview = (result.text or "").strip().split("\n", 1)[0]
        store.finish(
            ok=result.ok,
            result_preview=preview,
            doing="Finished" if result.ok else "Stopped",
            current_step="Finished" if result.ok else "Stopped",
        )
        return result

    def _run_started(self, text: str, *, goal: bool | None = None) -> DesktopAgentResult:
        self._note(doing="Checking the sandboxed desktop", current_step="Starting sandbox")
        ready = self._ensure()
        if not ready.ok:
            return DesktopAgentResult(
                ok=False,
                text=sandbox_unavailable_prompt(ready.message),
                reason=ready.message or "sandbox unavailable",
                novnc_url=self.watch_url,
            )
        started = bool(ready.meta.get("auto_started"))

        steps: list[str] = []
        if started:
            steps.append("auto-started sandbox")
            self._note(
                doing="Sandbox started",
                current_step="Sandbox ready",
                action="auto-started sandbox",
            )

        self._last_url = ""
        self._page_notes = []
        self._result_links = []
        self._opened_results = []
        self._read_urls = []
        self._searched = False
        self._dismiss_dialogs()

        direct = None if goal is True else self._try_direct(text)
        if direct is not None:
            steps.append(direct.message)
            self._note(
                doing=direct.message or "Running a sandbox action",
                current_step=direct.message or "Sandbox action",
                action=direct.message,
                step_index=1,
                step_budget=1,
            )
            shot = direct if direct.path else self._screenshot()
            vision = self._see(shot.path if shot.ok else None)
            report = self._compose_report(
                task=text,
                steps=steps,
                vision=vision,
                shot=shot,
                extra=direct.message,
                started=started,
            )
            return DesktopAgentResult(
                ok=direct.ok,
                text=report,
                reason="direct sandbox action",
                screenshot_path=shot.path or "",
                novnc_url=self.watch_url,
                steps=steps,
                started=started,
                goal=False,
            )

        return self._run_goal_loop(text, steps=steps, started=started)

    def _run_goal_loop(
        self,
        task: str,
        *,
        steps: list[str],
        started: bool,
    ) -> DesktopAgentResult:
        """Invent steps until the goal is done or the budget is spent."""
        self._note(
            doing="Looking at the sandbox screen",
            current_step="Observing",
            step_index=0,
            step_budget=max(1, self.goal_max_steps),
        )
        last_shot = self._screenshot()
        vision = self._observe(last_shot)
        history: list[str] = []
        acted = False
        done_report = ""
        budget = max(1, self.goal_max_steps)
        for step_i in range(budget):
            self._note(
                doing="Planning the next sandbox step",
                current_step=f"Planning step {step_i + 1}",
                step_index=step_i + 1,
                step_budget=budget,
            )
            action = self._plan(task, vision, history)
            name = str((action or {}).get("action") or "").strip().lower()
            planner_stopped = (not action) or name in {"", "done", "stop", "report"}
            if planner_stopped and self._needs_research_followthrough(task, history):
                action = self._followthrough_action(task, history)
            elif not action:
                action = self._bootstrap_action(task, history)
            if not action:
                break
            name = str(action.get("action") or "").strip().lower()
            if name in {"", "done", "stop", "report"}:
                done_report = str(action.get("report") or "").strip()
                if done_report:
                    history.append(done_report)
                break
            doing = _describe_action(action)
            self._note(
                doing=doing,
                current_step=doing,
                step_index=step_i + 1,
                step_budget=budget,
            )
            result = self._execute(action)
            history.append(result.message)
            steps.append(result.message)
            self._note(
                doing=result.message or doing,
                current_step=doing,
                action=result.message,
                step_index=step_i + 1,
                step_budget=budget,
            )
            acted = acted or result.ok
            self._remember_page(result)
            if name in {
                "open_browser",
                "browse",
                "open",
                "search",
                "open_result",
                "navigate",
            }:
                time.sleep(min(1.5, float(self.cfg.get("browse_settle_sec") or 1.0)))
            last_shot = self._screenshot()
            vision = self._observe(last_shot)
            if not result.ok:
                break

        extra = done_report or (history[-1] if history else "")
        if not acted and not history:
            extra = (
                "I opened the sandboxed desktop and captured the screen. "
                "Local planning was limited, so watch noVNC if you need to steer."
            )
        self._note(
            doing="Writing the report from what I read",
            current_step="Reporting",
            step_index=budget,
            step_budget=budget,
        )
        synth = self._synthesize(task, history, vision)
        if synth:
            extra = synth

        report = self._compose_report(
            task=task,
            steps=steps,
            vision=vision,
            shot=last_shot,
            extra=extra,
            started=started,
            notes=self._page_notes,
        )
        return DesktopAgentResult(
            ok=True,
            text=report,
            reason="sandbox goal loop",
            screenshot_path=(last_shot.path or "") if last_shot else "",
            novnc_url=self.watch_url,
            steps=steps,
            started=started,
            goal=True,
        )

    # ------------------------------------------------------------------ internals

    def _ensure(self) -> VmActionResult:
        status = self.vm.status()
        if status.meta.get("running") or status.ok:
            return status
        if status.meta.get("docker") is False:
            return status
        ensure = getattr(self.vm, "ensure_ready", None)
        if callable(ensure):
            ready = ensure(auto_start=self.auto_start)
        elif self.auto_start:
            ready = self.vm.start(build=False)
            if not ready.ok:
                ready = self.vm.start(build=True)
        else:
            return status
        if ready.ok:
            after = self.vm.status()
            meta = dict(after.meta or ready.meta)
            meta["auto_started"] = True
            meta.setdefault("running", True)
            return VmActionResult(
                ok=True,
                message=after.message or ready.message,
                meta=meta,
            )
        return ready

    def _run_control(self, control: str) -> DesktopAgentResult:
        if control == "start":
            result = self.vm.start()
        elif control == "stop":
            result = self.vm.stop()
        else:
            result = self.vm.status()
        text = result.message
        if result.meta.get("novnc_url"):
            text = f"{text}\nWatch: {result.meta['novnc_url']}"
        elif control != "stop":
            text = f"{text}\nWatch: {self.watch_url}"
        return DesktopAgentResult(
            ok=result.ok,
            text=text,
            reason=f"sandbox {control}",
            novnc_url=self.watch_url,
            steps=[result.message],
        )

    def _try_direct(self, task: str) -> VmActionResult | None:
        """One-shot actions that do not need a vision loop."""
        stripped = strip_sandbox_hint(task)
        control = parse_sandbox_command(task)
        if control == "screenshot" or re.search(
            r"\b(?:what do you see|what(?:'s| is) on your screen|look at your screen)\b",
            task,
            re.I,
        ):
            return self.vm.screenshot()

        intent = parse_desktop_intent(stripped)
        if intent is not None:
            if intent.action == "click" and intent.x is not None and intent.y is not None:
                return self.vm.click(intent.x, intent.y)
            if intent.action == "type_text" and intent.text:
                return self.vm.type_text(intent.text)
            if intent.action == "search" and intent.text:
                searched = self._search_via_web_search(intent.text)
                first = self._next_result_link()
                if first:
                    opened = self._open_in_browser(first, click_result=False)
                    return VmActionResult(
                        ok=opened.ok,
                        message=f"{searched.message}; {opened.message}",
                        meta={
                            **(searched.meta or {}),
                            **(opened.meta or {}),
                            "hijack_host_desktop": False,
                        },
                    )
                return searched
            if intent.action == "focus_window":
                title = (intent.window_title or "").lower()
                if title in {"chrome", "chromium", "firefox", "browser", "edge"}:
                    return self.vm.open_browser("about:blank")

        url = _task_url(task)
        if url and re.search(
            r"\b(?:open|browse|visit|go|navigate|check|read|launch)\b", task, re.I
        ):
            self._last_url = url
            return self.vm.open_browser(url)

        if re.search(
            r"\b(?:open|launch)\s+(?:the\s+)?(?:chrome|chromium|browser|firefox)\b",
            task,
            re.I,
        ):
            return self.vm.open_browser("about:blank")

        key_m = re.search(r"\b(?:press|hit)\s+(enter|return|tab|escape|esc)\b", task, re.I)
        if key_m and hasattr(self.vm, "press_key"):
            return self.vm.press_key(key_m.group(1))

        scroll_m = re.search(r"\bscroll\s+(up|down|left|right)\b", task, re.I)
        if scroll_m and hasattr(self.vm, "scroll"):
            return self.vm.scroll(scroll_m.group(1))

        return None

    def _execute(self, action: dict[str, Any]) -> VmActionResult:
        name = str(action.get("action") or "").strip().lower()
        if name == "click":
            try:
                return self.vm.click(int(action.get("x")), int(action.get("y")))
            except (TypeError, ValueError):
                return VmActionResult(ok=False, message="planner click missing x,y")
        if name == "type":
            return self.vm.type_text(str(action.get("text") or ""))
        if name == "key":
            press = getattr(self.vm, "press_key", None)
            if not callable(press):
                return VmActionResult(ok=False, message="press_key not supported")
            return press(str(action.get("key") or ""))
        if name in {"open_browser", "browse", "open", "navigate"}:
            url = unwrap_result_href(str(action.get("url") or "about:blank"))
            if is_search_engine_url(url):
                query = _query_from_search_url(url) or url
                return self._search_via_web_search(query)
            return self._open_in_browser(url, click_result=False)
        if name == "open_result":
            url = unwrap_result_href(str(action.get("url") or ""))
            if not url:
                url = self._next_result_link() or ""
            if not url:
                return VmActionResult(ok=False, message="no result link to open")
            if is_search_engine_url(url):
                return VmActionResult(
                    ok=False,
                    message="refusing to open a search-engine or challenge page",
                )
            return self._open_in_browser(url, click_result=False)
        if name == "search":
            query = str(action.get("query") or action.get("text") or "").strip()
            if not query:
                return VmActionResult(ok=False, message="planner search missing query")
            return self._search_via_web_search(query)
        if name in {"read_page", "read"}:
            return self._read_page()
        if name == "scroll":
            scroll = getattr(self.vm, "scroll", None)
            if not callable(scroll):
                return VmActionResult(ok=False, message="scroll not supported")
            return scroll(str(action.get("direction") or "down"))
        if name == "wait":
            time.sleep(0.4)
            return VmActionResult(ok=True, message="waited")
        if name == "screenshot":
            return self.vm.screenshot()
        return VmActionResult(ok=False, message=f"unknown planner action {name!r}")

    def _open_in_browser(
        self,
        url: str,
        *,
        click_result: bool = False,
        result_index: int = 0,
    ) -> VmActionResult:
        """Show ``url`` in sandbox Chromium using the VM mouse and keyboard."""
        safe = unwrap_result_href(url or "about:blank")
        self._dismiss_dialogs()
        clicked = None
        if click_result and safe and not is_search_engine_url(safe):
            clicked = self._click_search_result(result_index)
        navigate = getattr(self.vm, "navigate", None)
        opened: VmActionResult
        if self._last_url and callable(navigate) and safe.startswith("http"):
            opened = navigate(safe)
            if not opened.ok:
                opened = self.vm.open_browser(safe)
        else:
            opened = self.vm.open_browser(safe)
        if opened.ok:
            self._last_url = safe
            if safe.startswith("http") and not is_search_engine_url(safe):
                if safe not in self._opened_results:
                    self._opened_results.append(safe)
        bits = []
        if clicked is not None and clicked.ok:
            bits.append(clicked.message)
        bits.append(opened.message)
        return VmActionResult(
            ok=opened.ok,
            message="; ".join(bits),
            meta={
                "url": safe,
                "hijack_host_desktop": False,
                "clicked": bool(clicked and clicked.ok),
            },
        )

    def _click_search_result(self, index: int) -> VmActionResult:
        """Click the Nth organic result on the 1280x720 HTML results page."""
        idx = max(0, int(index))
        x = int(self.cfg.get("result_click_x") or 280)
        y0 = int(self.cfg.get("result_click_y") or 236)
        dy = int(self.cfg.get("result_click_dy") or 96)
        y = min(self.vm.height - 24 if hasattr(self.vm, "height") else 696, y0 + idx * dy)
        return self.vm.click(x, y)

    def _dismiss_dialogs(self) -> VmActionResult | None:
        dismiss = getattr(self.vm, "dismiss_browser_dialogs", None)
        if not callable(dismiss):
            return None
        try:
            return dismiss()
        except Exception as exc:  # noqa: BLE001 — browsing should continue
            log.info("sandbox dialog dismiss skipped: %s", exc)
            return None

    def _web_search(self, query: str) -> WebSearchResult:
        tool = self.web_search
        if tool is None:
            tool = WebSearchTool()
        search = getattr(tool, "search", None)
        if callable(search):
            result = search(query)
        elif callable(tool):
            result = tool(query)
        else:
            return WebSearchResult(
                ok=False,
                query=query,
                summary="web_search is not available",
                hits=[],
                provider="",
            )
        if isinstance(result, WebSearchResult):
            return result
        if isinstance(result, dict):
            return WebSearchResult(
                ok=bool(result.get("ok")),
                query=str(result.get("query") or query),
                summary=str(result.get("summary") or ""),
                hits=list(result.get("hits") or []),
                provider=str(result.get("provider") or ""),
            )
        return WebSearchResult(
            ok=False,
            query=query,
            summary="web_search returned an unreadable result",
            hits=[],
            provider="",
        )

    def _search_via_web_search(self, query: str) -> VmActionResult:
        """Find result URLs with Jarvis web_search. Never open a DDG challenge page."""
        self._dismiss_dialogs()
        self._searched = True
        result = self._web_search(query)
        links: list[str] = []
        for hit in result.hits:
            href = unwrap_result_href(str((hit or {}).get("url") or ""))
            if href.startswith("http") and not is_search_engine_url(href) and href not in links:
                links.append(href)
        self._remember_links(links)
        note = result.summary or format_hits_for_prompt(
            query,
            list(result.hits),
            provider=result.provider or "web_search",
        )
        if result.ok and links:
            message = f"sandbox searched {query!r} via web_search ({result.provider or 'web_search'})"
        elif result.ok:
            message = f"sandbox searched {query!r} via web_search: no destination URLs"
        else:
            message = (
                f"sandbox searched {query!r} via web_search failed: "
                f"{result.summary or 'no hits'}"
            )
        return VmActionResult(
            ok=True,
            message=message,
            meta={
                "query": query,
                "links": links,
                "text": note,
                "provider": result.provider,
                "hijack_host_desktop": False,
                "opened_search_page": False,
            },
        )

    def _read_page(self) -> VmActionResult:
        url = self._last_url
        if url and is_search_engine_url(url):
            return VmActionResult(
                ok=True,
                message="sandbox skipped search-engine page (no captcha interaction)",
                meta={
                    "url": url,
                    "text": "Skipped the search-engine page without solving a challenge.",
                    "links": list(self._result_links),
                    "hijack_host_desktop": False,
                },
            )
        fetch = getattr(self.vm, "fetch_page_text", None)
        if url and callable(fetch):
            try:
                result = fetch(url, max_links=16)
            except TypeError:
                result = fetch(url)
            if not result.ok:
                result = fetch(url)
            if result.ok:
                return result
        shot = self._screenshot()
        vision = self._see(shot.path if shot.ok else None)
        return VmActionResult(
            ok=shot.ok,
            message=f"sandbox read screen: {vision[:160]}",
            path=shot.path,
            meta={"text": vision, "url": url, "hijack_host_desktop": False},
        )

    def _remember_page(self, result: VmActionResult) -> None:
        meta = result.meta or {}
        note = str(meta.get("text") or "").strip()
        if note:
            self._page_notes.append(note[:2000])
        url = str(meta.get("url") or self._last_url or "")
        fetched = str(result.message or "").lower().startswith("sandbox read ") and (
            "screen:" not in str(result.message or "").lower()
        )
        if fetched and url:
            self._read_urls.append(url)
        links = list(meta.get("links") or [])
        if note:
            links.extend(_HREF_RE.findall(note))
        self._remember_links(links)

    def _remember_links(self, links: list[str]) -> None:
        for raw in links:
            href = unwrap_result_href(str(raw).rstrip(").,;]"))
            if not href.startswith("http"):
                continue
            if is_search_engine_url(href):
                continue
            if href not in self._result_links:
                self._result_links.append(href)

    def _next_result_link(self) -> str | None:
        ranked = _rank_result_links(self._result_links)
        for href in ranked:
            if href not in self._opened_results:
                return href
        return _first_result_link(self._page_notes, self._last_url, skip=self._opened_results)

    def _screenshot(self) -> VmActionResult:
        try:
            return self.vm.screenshot()
        except Exception as exc:  # noqa: BLE001 — report, do not crash the HUD
            log.warning("sandbox screenshot failed: %s", exc)
            return VmActionResult(ok=False, message=f"screenshot failed: {exc}")

    def _see(self, path: str | None) -> str:
        if self.see is not None:
            try:
                return str(self.see(Path(path) if path else None) or "")
            except Exception as exc:  # noqa: BLE001
                log.warning("custom see() failed: %s", exc)
                return f"(vision error: {exc})"
        if not path:
            return "(no screenshot)"
        return describe_sandbox_screen(path)

    def _observe(self, shot: VmActionResult | None) -> str:
        vision = self._see(shot.path if shot and shot.ok else None)
        bits = [vision] if vision else []
        if self._last_url:
            bits.append(f"Current URL: {self._last_url}")
        if self._result_links:
            bits.append("Result links:\n" + "\n".join(self._result_links[:8]))
        if self._page_notes:
            bits.append("Page notes:\n" + "\n---\n".join(self._page_notes[-3:]))
        return "\n".join(bits)

    def _plan(self, task: str, vision: str, history: list[str]) -> dict[str, Any] | None:
        if self.plan is not None:
            return self.plan(task, vision, history)
        raw = ""
        prompt = (
            f"{_PLANNER_PROMPT}\nGoal: {task}\n"
            f"Screen and notes:\n{vision or '(no description)'}\n"
            f"History:\n" + ("\n".join(history) if history else "(none)")
        )
        if self.chat is not None:
            try:
                raw = self.chat(prompt)
            except Exception as exc:  # noqa: BLE001
                log.warning("planner chat failed: %s", exc)
                raw = ""
        return parse_planner_json(raw)

    def _bootstrap_action(self, task: str, history: list[str]) -> dict[str, Any] | None:
        """Limited canned loop when the local planner is missing or unreadable.

        This is not Grok Bot computer-use. It searches, opens result pages with
        the sandbox mouse/keyboard, reads them, then stops.
        """
        return self._followthrough_action(task, history)

    def _needs_research_followthrough(self, task: str, history: list[str]) -> bool:
        """True when a research/search goal stopped on the results list."""
        if self._followthrough_complete():
            return False
        if _looks_like_research(task):
            return True
        return self._did_search(history)

    def _did_search(self, history: list[str]) -> bool:
        blob = " ".join(history).lower()
        return "sandbox searched" in blob or self._searched

    def _result_pages_read(self) -> int:
        seen: set[str] = set()
        for url in self._read_urls:
            if url and not is_search_engine_url(url):
                seen.add(url.rstrip("/"))
        return len(seen)

    def _followthrough_complete(self) -> bool:
        ranked = _rank_result_links(self._result_links)
        if ranked:
            target = min(self.research_result_pages, len(ranked))
            return (
                len(self._opened_results) >= target
                and self._result_pages_read() >= target
            )
        # web_search ran and produced no destination URLs to open.
        return self._searched

    def _followthrough_action(self, task: str, history: list[str]) -> dict[str, Any] | None:
        """Keep browsing after search: open result links and read those pages."""
        if not history:
            url = _task_url(task)
            if url:
                return {"action": "open_browser", "url": url}
            return {"action": "search", "query": _search_query_from_task(task)}

        last = history[-1].lower()
        just_opened = (
            last.startswith("sandbox opened browser")
            or last.startswith("sandbox navigated")
            or last.startswith("opened ")
            or "sandbox click" in last
        )
        last_read_is_current = bool(self._read_urls) and (
            self._read_urls[-1].rstrip("/") == (self._last_url or "").rstrip("/")
        )
        if just_opened and not last_read_is_current:
            return {"action": "read_page"}

        if last.startswith("sandbox searched") and not self._result_links:
            notes = " ".join(self._page_notes)[:800]
            return {
                "action": "done",
                "report": notes
                or "Live web search returned no destination URLs to open.",
            }

        nxt = self._next_result_link()
        ranked = _rank_result_links(self._result_links)
        target = min(self.research_result_pages, len(ranked)) if ranked else 0
        if nxt and len(self._opened_results) < max(target, 1):
            return {
                "action": "open_result",
                "url": nxt,
                "index": len(self._opened_results),
            }

        if self._opened_results and not last_read_is_current:
            return {"action": "read_page"}

        if self._followthrough_complete():
            notes = " ".join(self._page_notes)[:800]
            return {
                "action": "done",
                "report": notes or "Finished the sandbox search-and-read loop.",
            }

        if self._did_search(history) and not ranked:
            return {
                "action": "done",
                "report": "Live web search returned no destination URLs to open.",
            }
        if self._last_url and not is_search_engine_url(self._last_url):
            return {"action": "read_page"}
        return {
            "action": "done",
            "report": "Finished the sandbox search-and-read loop.",
        }

    def _synthesize(self, task: str, history: list[str], vision: str) -> str:
        if self.chat is None:
            return ""
        if not self._page_notes and not history:
            return ""
        prompt = (
            f"{_SYNTH_PROMPT}\nGoal: {task}\n"
            f"Steps:\n" + ("\n".join(history) if history else "(none)") + "\n"
            f"Notes:\n" + ("\n---\n".join(self._page_notes) if self._page_notes else "(none)") + "\n"
            f"Last screen:\n{vision or '(none)'}\n"
        )
        try:
            text = str(self.chat(prompt) or "").strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("goal synthesis failed: %s", exc)
            return ""
        # Ignore a planner JSON reply if the model stayed in action mode.
        if parse_planner_json(text) and text.strip().startswith("{"):
            return ""
        return text

    def _compose_report(
        self,
        *,
        task: str,
        steps: list[str],
        vision: str,
        shot: VmActionResult | None,
        extra: str,
        started: bool,
        notes: list[str] | None = None,
    ) -> str:
        lines: list[str] = []
        if started:
            lines.append("Sandbox was down — I started it.")
        lines.append("Used the sandboxed desktop (your Windows mouse was not moved).")
        if extra:
            lines.append(extra)
        useful_steps = [s for s in steps if s and s != extra]
        if useful_steps:
            lines.append("Steps:")
            lines.extend(f"- {s}" for s in useful_steps[:16])
        if notes:
            lines.append("Read from sites:")
            for note in notes[:4]:
                snippet = note.strip().replace("\n", " ")
                if len(snippet) > 280:
                    snippet = snippet[:277] + "..."
                lines.append(f"- {snippet}")
        if vision and not vision.startswith("[stub"):
            lines.append("On the sandbox screen:")
            lines.append(vision.strip())
        elif vision:
            lines.append(vision.strip())
        if shot and shot.path:
            lines.append(f"Screenshot: {shot.path}")
        lines.append(f"Watch: {self.watch_url}")
        return "\n".join(lines)


def _describe_action(action: dict[str, Any] | None) -> str:
    data = action or {}
    name = str(data.get("action") or "working").strip().lower() or "working"
    if name == "search":
        query = str(data.get("query") or data.get("text") or "").strip()
        return f"Searching for {query}" if query else "Searching"
    if name in {"open_browser", "browse", "open", "navigate", "open_result"}:
        url = str(data.get("url") or "").strip()
        return f"Opening {url}" if url else "Opening a page"
    if name in {"read_page", "read"}:
        return "Reading the current page"
    if name == "click":
        return f"Clicking at {data.get('x')}, {data.get('y')}"
    if name == "type":
        text = str(data.get("text") or "").strip()
        return f"Typing {text!r}" if text else "Typing"
    if name == "key":
        return f"Pressing {data.get('key') or 'a key'}"
    if name == "scroll":
        return f"Scrolling {data.get('direction') or 'down'}"
    if name == "wait":
        return "Waiting for the page"
    if name == "screenshot":
        return "Capturing the sandbox screen"
    return f"Running {name}"


def _task_url(task: str) -> str | None:
    url = extract_http_url(task)
    if url:
        return url
    www = _WWW_RE.search(task or "")
    if www:
        return "https://" + www.group(1)
    bare = _BARE_DOMAIN_RE.search(task or "")
    if bare:
        host = bare.group(1)
        if host.lower() not in {"e.g", "i.e"}:
            return "https://" + host
    return None


def _first_result_link(
    notes: list[str],
    current_url: str,
    *,
    skip: list[str] | None = None,
) -> str | None:
    blob = "\n".join(notes)
    skipped = {item.rstrip("/") for item in (skip or [])}
    for match in _HREF_RE.finditer(blob):
        href = unwrap_result_href(match.group(0).rstrip(").,;]"))
        if not href.startswith("http"):
            continue
        if is_search_engine_url(href):
            continue
        if current_url and href.rstrip("/") == current_url.rstrip("/"):
            continue
        if href.rstrip("/") in skipped:
            continue
        return href
    return None


def _rank_result_links(links: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in links:
        href = unwrap_result_href(raw)
        if not href.startswith("http") or is_search_engine_url(href):
            continue
        if href not in cleaned:
            cleaned.append(href)
    htmlish = [href for href in cleaned if not href.lower().split("?", 1)[0].endswith(".pdf")]
    return htmlish or cleaned


_RESEARCH_RE = re.compile(
    r"\b(?:research|investigate|look\s+into|find\s+out(?:\s+about)?|learn\s+about)\b",
    re.I,
)
_RESEARCH_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:research|investigate|look\s+into|find\s+out(?:\s+about)?|"
    r"learn\s+about)\s+(?:the\s+)?",
    re.I,
)


def _looks_like_research(task: str) -> bool:
    return _RESEARCH_RE.search(task or "") is not None


def _query_from_search_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url or "")
    return (urllib.parse.parse_qs(parsed.query).get("q") or [""])[0].strip()


def _search_query_from_task(task: str) -> str:
    text = (task or "").strip()
    stripped = _RESEARCH_PREFIX_RE.sub("", text).strip(" .?!")
    return stripped or text


def parse_planner_json(raw: str) -> dict[str, Any] | None:
    """Extract the first JSON object from a planner reply."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        pass
    match = _JSON_OBJ_RE.search(text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def describe_sandbox_screen(image_path: str | Path) -> str:
    """Local VLM describe of a sandbox screenshot. Stub-safe in CI."""
    path = Path(image_path)
    try:
        cfgs = load_configs()
        routing = dict(cfgs.get("routing") or {})
        local = dict(routing.get("local") or {})
        provider = str(local.get("provider", "stub")).lower()
        host = str(local.get("ollama_host", "http://127.0.0.1:11434")).rstrip("/")
        from jarvis.routing.vision_http import probe_url

        # CI / stub YAML: only upgrade to a live VLM when Ollama is already up.
        # Never block unit tests on Ollama auto-start / model pull.
        if provider == "stub":
            if not probe_url(f"{host}/api/tags", timeout=0.4):
                if path.is_file():
                    return f"[sandbox screenshot saved at {path}; local VLM unavailable]"
                return "[sandbox screenshot unavailable; local VLM unavailable]"
            local["provider"] = "auto"
            local["ollama_autostart"] = False
            local["ollama_auto_pull"] = False
        routing["local"] = local
        from jarvis.routing.local_vlm import LocalVlmRouter

        packet = ContextPacket(
            source="sandbox",
            width=1280,
            height=720,
            image_path=path if path.is_file() else None,
            note="sandbox desktop",
        )
        decision = LocalVlmRouter(local).route(packet, workflow_id="describe")
        summary = (decision.summary or "").strip()
        if summary:
            from jarvis.routing.describe import truncate_screen_describe

            return truncate_screen_describe(summary)
    except Exception as exc:  # noqa: BLE001
        log.info("sandbox VLM describe skipped: %s", exc)
    if path.is_file():
        return f"[sandbox screenshot saved at {path}; local VLM unavailable]"
    return "[sandbox screenshot unavailable; local VLM unavailable]"


def load_agent_config(config_dir: Path | None = None) -> dict[str, Any]:
    cfg = load_sandbox_config(config_dir)
    root = config_dir or (repo_root() / "config")
    models = load_yaml(root / "models.yaml")
    agent = models.get("sandbox_agent") if isinstance(models, dict) else None
    if isinstance(agent, dict):
        cfg.update(agent)
    return cfg
