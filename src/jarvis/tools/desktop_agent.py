"""Sandboxed desktop agent — see, click, type, browse, report.

Uses ``VmController`` only (Docker Xvfb + xdotool). The Windows host mouse is
never moved. Vision uses the local VLM when available; otherwise the agent
still acts from the task text and reports a screenshot path + noVNC URL.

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
from jarvis.core.types import ContextPacket
from jarvis.desktop.intent import parse_desktop_intent
from jarvis.tools.sandbox_route import extract_http_url, sandbox_unavailable_prompt
from jarvis.tools.vm_controller import (
    VmActionResult,
    VmController,
    load_sandbox_config,
    parse_sandbox_command,
    strip_sandbox_hint,
)

log = logging.getLogger(__name__)

SeeFn = Callable[[Path | None], str]
PlanFn = Callable[[str, str, list[str]], dict[str, Any] | None]
ChatFn = Callable[[str], str]

_JSON_OBJ_RE = re.compile(r"\{.*\}", re.S)
_WWW_RE = re.compile(r"\b((?:www\.)[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s]*)?)", re.I)
_BARE_DOMAIN_RE = re.compile(
    r"\b(?:go to|open|visit|browse(?:\s+to)?)\s+"
    r"((?:[a-z0-9-]+\.)+[a-z]{2,})(?:/\S*)?",
    re.I,
)

_PLANNER_PROMPT = """You operate a 1280x720 Linux desktop (Chromium + XFCE).
Reply with ONE JSON object and nothing else. Allowed actions:
{"action":"click","x":640,"y":360}
{"action":"type","text":"..."}
{"action":"key","key":"Return"}
{"action":"open_browser","url":"https://example.com"}
{"action":"scroll","direction":"down"}
{"action":"wait"}
{"action":"done","report":"short summary of what you found or did"}
Use the screenshot description. Do not invent coordinates you cannot justify.
If the task is finished, use action done.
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
    ) -> None:
        self.cfg = dict(config) if config is not None else load_sandbox_config()
        self.vm = vm or VmController(self.cfg)
        self.see = see
        self.plan = plan
        self.chat = chat
        self.max_steps = int(
            max_steps
            if max_steps is not None
            else self.cfg.get("agent_max_steps") or 8
        )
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

    def run(self, task: str) -> DesktopAgentResult:
        """Execute ``task`` on the sandboxed desktop and report back."""
        text = (task or "").strip()
        if not text:
            return DesktopAgentResult(
                ok=False,
                text="No desktop task given.",
                reason="empty task",
                novnc_url=self.watch_url,
            )

        control = parse_sandbox_command(text)
        if control in {"start", "stop", "status"}:
            return self._run_control(control)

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

        direct = self._try_direct(text)
        if direct is not None:
            steps.append(direct.message)
            shot = (
                direct
                if direct.path
                else self._screenshot()
            )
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
            )

        # Multi-step computer-use loop.
        last_shot = self._screenshot()
        vision = self._see(last_shot.path if last_shot.ok else None)
        history: list[str] = []
        acted = False
        for i in range(max(1, self.max_steps)):
            action = self._plan(text, vision, history)
            if not action:
                break
            name = str(action.get("action") or "").strip().lower()
            if name in {"", "done", "stop", "report"}:
                report_txt = str(action.get("report") or "").strip()
                if report_txt:
                    history.append(report_txt)
                break
            result = self._execute(action)
            history.append(result.message)
            steps.append(result.message)
            acted = acted or result.ok
            if name == "open_browser":
                time.sleep(min(1.5, float(self.cfg.get("browse_settle_sec") or 1.0)))
            last_shot = self._screenshot()
            vision = self._see(last_shot.path if last_shot.ok else None)
            if not result.ok:
                break
            # Heuristic stop: one successful browse/open is enough when the
            # planner is unavailable and we already opened the target.
            if self.plan is None and self.chat is None and name == "open_browser":
                break

        if not acted and not history:
            # Could not plan — still show what is on screen.
            extra = (
                "I opened the sandboxed desktop and captured the screen. "
                "Local planning was limited, so watch noVNC if you need to steer."
            )
        else:
            extra = history[-1] if history else ""

        report = self._compose_report(
            task=text,
            steps=steps,
            vision=vision,
            shot=last_shot,
            extra=extra,
            started=started,
        )
        return DesktopAgentResult(
            ok=True,
            text=report,
            reason="sandbox desktop agent",
            screenshot_path=(last_shot.path or "") if last_shot else "",
            novnc_url=self.watch_url,
            steps=steps,
            started=started,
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
                url = "https://duckduckgo.com/?q=" + urllib.parse.quote(intent.text)
                return self.vm.open_browser(url)
            if intent.action == "focus_window":
                title = (intent.window_title or "").lower()
                if title in {"chrome", "chromium", "firefox", "browser", "edge"}:
                    return self.vm.open_browser("about:blank")

        url = _task_url(task)
        if url and re.search(
            r"\b(?:open|browse|visit|go|navigate|check|read|launch)\b", task, re.I
        ):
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
        if name in {"open_browser", "browse", "open"}:
            url = str(action.get("url") or "about:blank")
            return self.vm.open_browser(url)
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

    def _plan(self, task: str, vision: str, history: list[str]) -> dict[str, Any] | None:
        if self.plan is not None:
            return self.plan(task, vision, history)
        # Heuristic first step when the user named a URL / browser and we
        # have not acted yet.
        if not history:
            url = _task_url(task)
            if url:
                return {"action": "open_browser", "url": url}
            if re.search(r"\b(?:browse|open (?:the )?browser|use (?:your|the) computer)\b", task, re.I):
                return {"action": "open_browser", "url": "about:blank"}
        raw = ""
        prompt = (
            f"{_PLANNER_PROMPT}\nTask: {task}\n"
            f"Screen:\n{vision or '(no description)'}\n"
            f"History:\n" + ("\n".join(history) if history else "(none)")
        )
        if self.chat is not None:
            try:
                raw = self.chat(prompt)
            except Exception as exc:  # noqa: BLE001
                log.warning("planner chat failed: %s", exc)
                raw = ""
        return parse_planner_json(raw)

    def _compose_report(
        self,
        *,
        task: str,
        steps: list[str],
        vision: str,
        shot: VmActionResult | None,
        extra: str,
        started: bool,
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
            lines.extend(f"- {s}" for s in useful_steps[:8])
        if vision and not vision.startswith("[stub"):
            lines.append("On the sandbox screen:")
            lines.append(vision.strip())
        elif vision:
            lines.append(vision.strip())
        if shot and shot.path:
            lines.append(f"Screenshot: {shot.path}")
        lines.append(f"Watch: {self.watch_url}")
        return "\n".join(lines)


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
