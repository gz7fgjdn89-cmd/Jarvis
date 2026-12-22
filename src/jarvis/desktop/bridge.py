from __future__ import annotations

import json
import logging
import queue
import threading
import time
from typing import TYPE_CHECKING, Any

from jarvis.capture.screen import build_capture_provider, target_from_config
from jarvis.config import load_configs
from jarvis.core.task_progress import (
    TaskSnapshot,
    get_task_store,
    looks_like_task_status_ask,
)
from jarvis.desktop.action_queue import ActionQueue
from jarvis.desktop.automation import DesktopAutomation
from jarvis.desktop.intent import (
    DesktopIntent,
    is_cancel_utterance,
    is_confirm_utterance,
    parse_desktop_intent,
)
from jarvis.desktop.speech import SpeechIO
from jarvis.desktop.spoken import (
    DEFAULT_MAX_SPOKEN_CHARS,
    attach_spoken,
    spoken_status_cue,
)
from jarvis.desktop.status import StatusBus
from jarvis.desktop.updater import apply_updates, check_updates, schedule_ui_restart
from jarvis.routing.describe import truncate_screen_describe
from jarvis.routing.policy import RoutingOrchestrator
from jarvis.tools.desktop_agent import DesktopAgent
from jarvis.tools.sandbox_route import (
    SandboxRouteDecision,
    decide_sandbox_route,
    wants_host_desktop,
)
from jarvis.tools.vm_controller import (
    VmController,
    parse_sandbox_command,
    wants_sandbox,
)

if TYPE_CHECKING:
    from jarvis.core.orchestrator import BrainOrchestrator, ChatTurn

log = logging.getLogger(__name__)

CHIP_W, CHIP_H = 220, 44
FULL_W, FULL_H = 380, 560

# After boot overlay dismisses, wait this long before git fetch so WebView2
# is past focus/ping churn (PR #19's fixed 2.0s-from-paint was still mid-boot).
# Extra settle also clears pywebview's own return-value evaluate_js threads that
# race our status→JS worker (still concurrent COM even when our side is serialized).
_LAUNCH_UPDATE_SETTLE_SEC = 2.5
_LAUNCH_UPDATE_READY_TIMEOUT_SEC = 20.0
# Delay between JS notify_boot_ready and unlocking status→JS pushes — lets the
# js_api return-value evaluate_js finish before we Issue another ExecuteScript.
_BOOT_JS_UNLOCK_DELAY_SEC = 0.6

# Host-desktop search (type into Chrome) is legacy; HUD prefers Phase 2 web_search.
_HOST_DESKTOP_ACTIONS = frozenset({"focus_window", "type_text", "click"})

_SCREEN_ASK_HINTS = (
    "what's on screen",
    "whats on screen",
    "what is on screen",
    "on my screen",
    "on the screen",
    "describe",
    "look at",
    "watch desktop",
    "watch screen",
    "see my screen",
    "screenshot",
    "what do you see",
    "what's on my",
    "whats on my",
)


def _watching_label(target_mode: str, title: str | None) -> str:
    if target_mode == "window":
        label = (title or "window").strip() or "window"
        if len(label) > 28:
            label = label[:27] + "…"
        return f"Watching «{label}»…"
    return "Watching…"


def is_screen_ask(user_text: str) -> bool:
    lowered = (user_text or "").strip().lower()
    if not lowered:
        # Empty send still runs a capture+describe turn from the HUD.
        return True
    return any(h in lowered for h in _SCREEN_ASK_HINTS)


class JarvisBridge:
    """pywebview js_api — Phase 1–3 brain chat + sandbox / legacy screen helpers."""

    def __init__(
        self,
        window: Any | None = None,
        *,
        brain: Any | None = None,
        vm: VmController | None = None,
    ) -> None:
        # Underscore: pywebview js_api discovery skips _attrs. A public
        # ``self.window`` makes it walk Window.native → AccessibilityObject
        # recursion spam (Bounds.Empty… / modifierKeys) on WebView2.
        self._window = window
        self.status = StatusBus()
        self.collapsed = False
        self._cfgs = load_configs()
        self.speech = SpeechIO(self._cfgs.get("speech"))
        self._spoken_max = self._max_spoken_chars()
        self._speak_status_cues = self._status_cues_enabled()
        self._updating = False
        self._update_lock = threading.Lock()
        self._actions = ActionQueue()
        self._pending_desktop: DesktopIntent | None = None
        # Lazy: do not construct BrainOrchestrator (or import Ollama helpers) at HUD open.
        self._brain = brain
        self._vm = vm
        self._desktop_agent: DesktopAgent | None = None
        self._launch_update_started = False
        # Gate JS pushes until the boot overlay dismisses — concurrent evaluate_js
        # during early WebView2 boot can native-crash Edge and tear the window down.
        self._ui_ready = threading.Event()
        self._boot_notified = threading.Event()
        self._js_eval_q: queue.Queue[str | None] = queue.Queue()
        self._js_eval_worker = threading.Thread(
            target=self._js_eval_loop,
            daemon=True,
            name="jarvis-js-eval",
        )
        self._js_eval_worker.start()
        self.status.on_change(self._push_status)
        self.status.set("Idle")
        get_task_store().on_change(self._on_task_progress)

    def _vm_controller(self) -> VmController:
        if self._vm is None:
            self._vm = VmController()
        return self._vm

    def _agent(self) -> DesktopAgent:
        if self._desktop_agent is None:
            orch = self._orchestrator()

            def _chat(prompt: str) -> str:
                chat_local = getattr(orch, "_chat_local", None)
                if not callable(chat_local):
                    return ""
                turn = chat_local(prompt, intent="desktop")
                return turn.text if getattr(turn, "ok", False) else ""

            self._desktop_agent = DesktopAgent(vm=self._vm_controller(), chat=_chat)
        return self._desktop_agent

    def _reason_sandbox(self, user_text: str) -> SandboxRouteDecision:
        """Local model decides sandbox use. Fake HUD brains may omit this."""
        orch = self._orchestrator()
        reason = getattr(orch, "reason_sandbox", None)
        if callable(reason):
            decision = reason(user_text)
            if isinstance(decision, SandboxRouteDecision):
                return decision
        return decide_sandbox_route(user_text, ask_model=None)

    def _orchestrator(self) -> Any:
        """Create the brain on first chat turn only — never during window open."""
        if self._brain is None:
            from jarvis.core.orchestrator import BrainOrchestrator

            self._brain = BrainOrchestrator()
        return self._brain

    def _desktop_automation(self) -> DesktopAutomation:
        return DesktopAutomation(self._cfgs.get("safety"))

    def _reload_safety_cfg(self) -> None:
        """Pick up configs/safety.yaml edits (e.g. dry_run flip) without HUD restart."""
        try:
            fresh = load_configs()
            self._cfgs["safety"] = fresh.get("safety") or {}
        except Exception as exc:
            log.warning("reload safety.yaml failed: %s", exc)

    def _tts_cfg(self) -> dict[str, Any]:
        speech = self._cfgs.get("speech") or {}
        return speech.get("tts") or speech

    def _max_spoken_chars(self) -> int:
        try:
            return max(24, int(self._tts_cfg().get("max_spoken_chars", DEFAULT_MAX_SPOKEN_CHARS)))
        except (TypeError, ValueError):
            return DEFAULT_MAX_SPOKEN_CHARS

    def _status_cues_enabled(self) -> bool:
        return bool(self._tts_cfg().get("speak_status_cues", True))

    def _with_spoken(self, result: dict[str, Any]) -> dict[str, Any]:
        return attach_spoken(result, max_chars=self._spoken_max)

    def speech_prefs(self) -> dict[str, Any]:
        """HUD reads TTS brevity / cue flags (async-safe, no COM)."""
        tts = self._tts_cfg()
        return {
            "speak_status_cues": self._speak_status_cues,
            "max_spoken_chars": self._spoken_max,
            "edge_voice": str(tts.get("edge_voice", "en-GB-OliverNeural")),
            "edge_rate": str(tts.get("edge_rate", "-8%")),
            "edge_pitch": str(tts.get("edge_pitch", "-2Hz")),
        }

    def spoken_cue_for_status(self, status: str) -> str:
        """Optional one-line confirmation for a chip status (empty when disabled)."""
        if not self._speak_status_cues:
            return ""
        return spoken_status_cue(status)

    def bind_window(self, window: Any) -> None:
        self._window = window

    def _desktop_cfg(self) -> dict[str, Any]:
        cfg = self._cfgs.get("desktop") or {}
        return cfg if isinstance(cfg, dict) else {}

    def _push_status(self, text: str) -> None:
        if self._window is None:
            return
        # Drop status→JS until boot overlay unlocks. Early concurrent evaluate_js
        # races WebView2 COM (silent native exit ~2–3s after open; no Python traceback).
        if not self._ui_ready.is_set():
            return
        payload = json.dumps(text)
        # Never call evaluate_js on the ActionQueue / js_api thread: WebView2 can
        # deadlock when JS is mid-await on a bridge method (HUD opens then freezes).
        self._eval_js(f"window.jarvisOnStatus && window.jarvisOnStatus({payload})")

    def notify_boot_ready(
        self, source: str = "js", *, settle_sec: float | None = None
    ) -> dict[str, Any]:
        """
        JS (or Python failsafe) calls this when the boot overlay dismisses.

        Unlocks JS pushes + launch update after a short delay so pywebview's
        js_api return-value evaluate_js is not concurrent with our first push.
        """
        if self._boot_notified.is_set():
            return {
                "ok": True,
                "deduped": True,
                "status": self.status.text,
                "collapsed": self.collapsed,
            }
        self._boot_notified.set()
        delay = (
            _BOOT_JS_UNLOCK_DELAY_SEC
            if settle_sec is None
            else max(0.0, float(settle_sec))
        )
        log.info(
            "HUD boot notified (source=%s) — unlocking after %.2fs settle",
            source,
            delay,
        )

        def _unlock() -> None:
            if delay:
                try:
                    time.sleep(delay)
                except Exception:
                    pass
            if not self._ui_ready.is_set():
                self._ui_ready.set()
                log.info("HUD boot ready — JS eval / launch update unlocked")

        if delay <= 0:
            _unlock()
        else:
            try:
                threading.Thread(
                    target=_unlock, daemon=True, name="jarvis-boot-unlock"
                ).start()
            except Exception:
                self._ui_ready.set()
                log.info("HUD boot ready — JS eval / launch update unlocked (inline)")
        return {"ok": True, "status": self.status.text, "collapsed": self.collapsed}

    def get_status(self) -> str:
        return self.status.text

    def get_task_progress(self) -> dict[str, Any]:
        """Live sandbox/goal task snapshot for the HUD panel and status asks."""
        snap = get_task_store().snapshot()
        return snap.as_dict()

    def _on_task_progress(self, snap: TaskSnapshot) -> None:
        if snap.is_active:
            self.status.set(snap.status_line())
        self._push_js("jarvisOnTaskProgress", snap.as_dict())

    def set_status(self, text: str) -> str:
        self.status.set(text)
        return text

    def collapse(self) -> dict[str, Any]:
        self.collapsed = True
        if self._window is not None:
            try:
                self._window.resize(CHIP_W, CHIP_H)
            except Exception as exc:
                log.debug("resize chip: %s", exc)
        return {"ok": True, "collapsed": True, "status": self.status.text}

    def expand(self) -> dict[str, Any]:
        self.collapsed = False
        if self._window is not None:
            try:
                self._window.resize(FULL_W, FULL_H)
            except Exception as exc:
                log.debug("resize full: %s", exc)
        return {"ok": True, "collapsed": False, "status": self.status.text}

    def toggle_collapse(self) -> dict[str, Any]:
        return self.expand() if self.collapsed else self.collapse()

    def speak(self, text: str) -> dict[str, Any]:
        self.status.set("Speaking…")
        result = self.speech.speak(text)
        self.status.set("Idle")
        return result

    def listen(self) -> dict[str, Any]:
        self.status.set("Listening…")
        result = self.speech.listen_once()
        self.status.set("Idle")
        return result

    def is_updating(self) -> bool:
        return bool(self._updating) or self._actions.busy("update", "update-check")

    def _claim_update(self) -> bool:
        """Atomically claim the update slot (safe vs concurrent async apply)."""
        with self._update_lock:
            if self._updating:
                return False
            self._updating = True
            return True

    def _release_update(self) -> None:
        with self._update_lock:
            self._updating = False

    def check_for_updates(self) -> dict[str, Any]:
        """Fetch origin/main and report behind/dirty — chip: Checking updates…"""
        desk = self._desktop_cfg()
        self.status.set("Checking updates…")
        try:
            result = check_updates(
                remote=str(desk.get("update_remote") or "origin"),
                branch=str(desk.get("update_branch") or "main"),
            )
        except Exception as exc:
            self.status.set("Idle")
            return {
                "ok": False,
                "behind": False,
                "dirty": False,
                "needs_confirm": False,
                "message": str(exc),
                "status": "Idle",
            }
        if result.get("behind"):
            self.status.set("Update available")
        else:
            self.status.set("Up to date")
        out = {**result, "status": self.status.text}
        # Clear chip shortly after a quiet "up to date" so it does not stick.
        if result.get("ok") and not result.get("behind"):
            threading.Timer(2.0, lambda: self.status.set("Idle")).start()
        return out

    def apply_updates(self, confirm_dirty: bool = False) -> dict[str, Any]:
        """
        Pull if behind, reinstall .[windows], restart UI.
        Never force over dirty local changes unless confirm_dirty is true.
        """
        if not self._claim_update():
            return {
                "ok": False,
                "updated": False,
                "needs_confirm": False,
                "message": "Update already in progress",
                "status": self.status.text,
            }
        desk = self._desktop_cfg()
        self.status.set("Updating…")
        try:
            result = apply_updates(
                remote=str(desk.get("update_remote") or "origin"),
                branch=str(desk.get("update_branch") or "main"),
                extras=str(desk.get("update_extras") or "windows"),
                confirm_dirty=bool(confirm_dirty),
            )
        except Exception as exc:
            self._release_update()
            self.status.set("Idle")
            return {
                "ok": False,
                "updated": False,
                "needs_confirm": False,
                "message": str(exc),
                "status": "Idle",
            }

        if result.get("needs_confirm") and not confirm_dirty:
            self._release_update()
            self.status.set("Confirm update")
            return {**result, "status": self.status.text, "restarting": False}

        if not result.get("ok"):
            self._release_update()
            self.status.set("Update failed")
            threading.Timer(3.0, lambda: self.status.set("Idle")).start()
            return {**result, "status": self.status.text, "restarting": False}

        if result.get("updated"):
            # Keep _updating True until process exits on restart.
            self.status.set("Restarting…")
            schedule_ui_restart()
            return {**result, "status": self.status.text, "restarting": True}

        self._release_update()
        self.status.set("Up to date")
        threading.Timer(2.0, lambda: self.status.set("Idle")).start()
        return {**result, "status": self.status.text, "restarting": False}

    def on_launch_update_check(self) -> dict[str, Any]:
        """Optional launch hook: check (and maybe auto-apply) per configs/desktop.yaml."""
        desk = self._desktop_cfg()
        if not desk.get("check_updates_on_launch", True):
            return {
                "ok": True,
                "skipped": True,
                "message": "Launch update check disabled",
                "status": self.status.text,
            }
        checked = self.check_for_updates()
        if (
            desk.get("auto_apply_on_launch")
            and checked.get("ok")
            and checked.get("behind")
            and not checked.get("dirty")
        ):
            return self.apply_updates(confirm_dirty=False)
        return {**checked, "skipped": False}

    def _capture_cfg_for_turn(self, screen_ask: bool) -> dict[str, Any]:
        """Prefer live mss/auto capture for screen asks even if YAML still says stub."""
        cfg = dict(self._cfgs.get("capture") or {})
        provider = str(cfg.get("provider", "stub")).lower()
        if screen_ask and provider == "stub":
            live = {**cfg, "provider": "auto"}
            log.info("screen ask: upgrading capture stub → auto for this turn")
            return live
        return cfg

    def _routing_cfg_for_turn(self, screen_ask: bool) -> dict[str, Any]:
        """Prefer local VLM auto-detect for screen asks when YAML still says stub."""
        cfg = dict(self._cfgs.get("routing") or {})
        local = dict(cfg.get("local") or {})
        if screen_ask and str(local.get("provider", "stub")).lower() == "stub":
            local["provider"] = "auto"
            cfg["local"] = local
            log.info("screen ask: upgrading local VLM stub → auto for this turn")
        return cfg

    def ping(self) -> dict[str, Any]:
        """Cheap bridge health check for the HUD (proves js_api is live)."""
        return {"ok": True, "status": self.status.text, "collapsed": self.collapsed}

    def _memory_store(self) -> Any:
        """Use the brain's store when present; otherwise the default on-disk store."""
        brain = self._brain
        store = getattr(brain, "memory", None) if brain is not None else None
        if store is not None:
            return store
        from jarvis.core.memory import build_memory_store

        return build_memory_store()

    def list_memories(self) -> dict[str, Any]:
        """HUD helper: lasting facts currently stored on this PC."""
        store = self._memory_store()
        records = store.list_memories()
        return {
            "ok": True,
            "count": len(records),
            "memories": [r.as_dict() for r in records],
            "text": store.format_list(records),
        }

    def forget_memory(self, query: str) -> dict[str, Any]:
        """HUD helper: drop one lasting memory by id or matching words."""
        result = self._memory_store().forget(query or "")
        return {
            "ok": result.ok,
            "message": result.message,
            "memories": [r.as_dict() for r in result.records],
        }

    def _js_eval_loop(self) -> None:
        """Single worker: serialize evaluate_js (unbounded threads → WebView2 COM crash)."""
        while True:
            expression = self._js_eval_q.get()
            if expression is None:
                return
            window = self._window
            if window is None:
                continue
            try:
                window.evaluate_js(expression)
            except Exception as exc:
                # INFO: silent WebView2 COM failures are otherwise invisible.
                log.info("evaluate_js failed: %s", exc)

    def _eval_js(self, expression: str) -> None:
        """Enqueue JS without blocking ActionQueue / js_api (serialized on one worker)."""
        if self._window is None:
            return
        try:
            self._js_eval_q.put_nowait(expression)
        except Exception as exc:
            log.debug("js eval enqueue failed: %s", exc)

    def run_smoke_turn(self, user_text: str = "") -> dict[str, Any]:
        """
        One chat turn via BrainOrchestrator (local Qwen / web_search / Grok).

        Legacy paths kept when clearly asked:
        - screen describe (VLM) for *my screen* / empty SEND glance
        - host type/click/focus only when the user names the Windows host
          (dry-run + confirm). Computer-use otherwise goes to the sandbox.

        Chip: Thinking… / Searching… / Talking to Grok… / Analyzing… /
        On sandbox… / Starting sandbox… / Confirm action.
        """
        try:
            return self._with_spoken(self._run_smoke_turn_inner(user_text))
        except Exception as exc:
            log.exception("run_smoke_turn crashed: %s", exc)
            self.status.set("Idle")
            return self._with_spoken(
                {
                    "ok": False,
                    "reply": f"Jarvis turn failed: {exc}",
                    "status": "Idle",
                    "lane": None,
                    "intent": None,
                    "capture": None,
                    "target_mode": None,
                    "screen_ask": is_screen_ask(user_text or ""),
                    "desktop_action": False,
                    "brain": False,
                }
            )

    def _run_desktop_turn(
        self, intent: DesktopIntent, *, confirmed: bool = False
    ) -> dict[str, Any]:
        """Focus / type / click / search — respects safety dry_run + confirm."""
        self.status.set("Typing…" if intent.action in ("type_text", "search") else "Acting…")
        auto = self._desktop_automation()
        result = auto.execute(intent, confirmed=confirmed)
        if result.needs_confirm:
            self._pending_desktop = intent
            self.status.set("Confirm action")
            return {
                "ok": True,
                "reply": (
                    f"{result.message}\n"
                    "Tap Confirm or type confirm/yes/approve to send live "
                    "keyboard/mouse input (never elevates privileges). "
                    "Cancel / type cancel to abort."
                ),
                "status": self.status.text,
                "lane": "desktop",
                "capture": None,
                "target_mode": None,
                "screen_ask": False,
                "desktop_action": True,
                "needs_confirm": True,
                "dry_run": result.dry_run,
                "action_summary": intent.summary(),
            }

        # Hold dry-run success so chat confirm can promote to live (or ask
        # to flip dry_run). Do not clear pending and fall through to describe.
        if result.ok and result.dry_run:
            self._pending_desktop = intent
            self.status.set("Confirm action")
            note = (
                "\n(dry-run — set configs/safety.yaml desktop.dry_run: false, "
                "then type confirm/yes/approve or tap Confirm for live input)"
            )
            return {
                "ok": True,
                "reply": f"{result.message}{note}",
                "status": self.status.text,
                "lane": "desktop",
                "capture": None,
                "target_mode": None,
                "screen_ask": False,
                "desktop_action": True,
                "needs_confirm": True,
                "dry_run": True,
                "detail": result.detail,
                "action_summary": intent.summary(),
            }

        self._pending_desktop = None
        self.status.set("Idle")
        return {
            "ok": result.ok,
            "reply": result.message,
            "status": self.status.text,
            "lane": "desktop",
            "capture": None,
            "target_mode": None,
            "screen_ask": False,
            "desktop_action": True,
            "needs_confirm": False,
            "dry_run": result.dry_run,
            "detail": result.detail,
            "action_summary": intent.summary(),
        }

    def confirm_desktop_action(self, confirm: bool = False) -> dict[str, Any]:
        """HUD Confirm/Cancel or chat confirm/yes/approve for a pending action."""
        pending = self._pending_desktop
        if pending is None:
            self.status.set("Idle")
            return self._with_spoken(
                {
                    "ok": False,
                    "reply": "No desktop action waiting for confirmation.",
                    "status": "Idle",
                    "lane": "desktop",
                    "capture": None,
                    "target_mode": None,
                    "screen_ask": False,
                    "needs_confirm": False,
                    "desktop_action": True,
                }
            )
        if not confirm:
            self._pending_desktop = None
            self.status.set("Idle")
            return self._with_spoken(
                {
                    "ok": True,
                    "reply": f"Cancelled: {pending.summary()}",
                    "status": "Idle",
                    "lane": "desktop",
                    "capture": None,
                    "target_mode": None,
                    "screen_ask": False,
                    "needs_confirm": False,
                    "desktop_action": True,
                    "cancelled": True,
                }
            )
        # Reload safety so a mid-session dry_run: false edit is honored.
        self._reload_safety_cfg()
        auto = self._desktop_automation()
        if auto.dry_run:
            self.status.set("Confirm action")
            return self._with_spoken(
                {
                    "ok": True,
                    "reply": (
                        f"Still dry-run — set configs/safety.yaml "
                        f"desktop.dry_run: false, then confirm again for: "
                        f"{pending.summary()}"
                    ),
                    "status": self.status.text,
                    "lane": "desktop",
                    "capture": None,
                    "target_mode": None,
                    "screen_ask": False,
                    "desktop_action": True,
                    "needs_confirm": True,
                    "dry_run": True,
                    "action_summary": pending.summary(),
                }
            )
        return self._with_spoken(self._run_desktop_turn(pending, confirmed=True))

    def confirm_desktop_action_async(self, confirm: bool = False) -> dict[str, Any]:
        do_confirm = bool(confirm)

        def job() -> dict[str, Any]:
            return self.confirm_desktop_action(confirm=do_confirm)

        accepted = self._actions.submit(
            "desktop",
            job,
            on_done=lambda result: self._push_js("jarvisOnDesktopConfirm", result),
            coalesce_key="desktop-confirm",
            reject_if_kinds=("update",),
        )
        if not accepted.get("accepted"):
            return {**accepted, "status": self.status.text}
        return {
            "ok": True,
            "accepted": True,
            "status": self.status.text,
        }

    def _status_for_intent(self, intent: str) -> str:
        if intent == "web_search":
            return "Searching…"
        if intent in ("complex_code", "deep_reasoning"):
            return "Talking to Grok…"
        if intent == "memory":
            return "Memory…"
        if intent == "desktop":
            return "On sandbox…"
        if intent == "task_status":
            snap = get_task_store().snapshot()
            return snap.status_line() if snap.has_task else "Idle"
        return "Thinking…"

    def _run_brain_turn(self, user_text: str) -> dict[str, Any]:
        """Day-to-day HUD chat → BrainOrchestrator (Phase 1–2).

        Must only run on the ActionQueue worker (via run_smoke_turn_async), never
        on the WebView2 js_api thread — local Ollama/LM Studio can block for minutes.
        """
        orch = self._orchestrator()
        from jarvis.core.memory import looks_like_memory_command

        if looks_like_memory_command(user_text):
            intent = "memory"
        else:
            intent = orch.classify_intent(user_text)
        self.status.set(self._status_for_intent(intent))
        turn = orch.chat(user_text)
        if turn.lane == "grok" and intent not in ("complex_code", "deep_reasoning"):
            # Local failure fallback may escalate mid-turn.
            self.status.set("Talking to Grok…")
        self.status.set("Idle")
        return {
            "ok": turn.ok,
            "reply": turn.text,
            "status": self.status.text,
            "lane": turn.lane,
            "intent": turn.intent,
            "engine": turn.engine,
            "model": turn.model,
            "reason": turn.reason,
            "capture": None,
            "target_mode": None,
            "screen_ask": False,
            "desktop_action": False,
            "brain": True,
            "search_provider": turn.search_provider or None,
            "search_hits": list(turn.search_hits) if turn.search_hits else [],
        }

    def _run_smoke_turn_inner(self, user_text: str = "") -> dict[str, Any]:
        user_text = (user_text or "").strip()

        # confirm/yes/approve must never fall through to brain/VLM.
        if is_confirm_utterance(user_text):
            return self.confirm_desktop_action(confirm=True)
        if is_cancel_utterance(user_text):
            return self.confirm_desktop_action(confirm=False)

        from jarvis.core.memory import looks_like_memory_command

        if looks_like_memory_command(user_text):
            return self._run_brain_turn(user_text)

        if looks_like_task_status_ask(user_text):
            return self._run_task_status_turn(user_text)

        snap = get_task_store().snapshot()
        if snap.is_active:
            # Keep the in-flight goal; do not start over or forget it.
            if snap.goal and user_text.strip().lower() == snap.goal.strip().lower():
                return self._busy_task_reply(snap)
            if wants_sandbox(user_text) or parse_sandbox_command(user_text):
                control = parse_sandbox_command(user_text)
                if control not in {"start", "stop", "status"}:
                    return self._busy_task_reply(snap)
            else:
                decision = self._reason_sandbox(user_text)
                if decision.use_sandbox:
                    return self._busy_task_reply(snap)

        # Phase 3: sandbox operator commands, or local-model task routing.
        # Never the host mouse. Keyword lists are not the sandbox router.
        if wants_sandbox(user_text) or parse_sandbox_command(user_text):
            return self._run_sandbox_turn(user_text, goal=False)

        sandbox_decision = self._reason_sandbox(user_text)
        if sandbox_decision.use_sandbox:
            return self._run_sandbox_turn(user_text, goal=sandbox_decision.goal)

        # Explicit *my screen* vision (or empty SEND glance) — legacy VLM describe.
        if is_screen_ask(user_text):
            return self._run_screen_describe_turn(user_text)

        desktop_intent = parse_desktop_intent(user_text)
        if desktop_intent is not None:
            # Prefer Phase 2 web_search over host-browser search hijack.
            if desktop_intent.action == "search":
                return self._run_brain_turn(user_text)
            if desktop_intent.action in _HOST_DESKTOP_ACTIONS and wants_host_desktop(
                user_text
            ):
                # Host path stays dry-run + confirm (gated).
                return self._run_desktop_turn(desktop_intent, confirmed=False)

        return self._run_brain_turn(user_text)

    def _run_task_status_turn(self, user_text: str) -> dict[str, Any]:
        snap = get_task_store().snapshot()
        reply = snap.format_reply()
        status = snap.status_line() if snap.is_active else "Idle"
        if not snap.is_active:
            self.status.set("Idle")
        return {
            "ok": True,
            "reply": reply,
            "status": status if snap.is_active else "Idle",
            "lane": "task",
            "intent": "task_status",
            "capture": None,
            "target_mode": None,
            "screen_ask": False,
            "desktop_action": False,
            "sandbox_action": False,
            "brain": False,
            "task_status": True,
            "task": snap.as_dict(),
            "novnc_url": snap.novnc_url or None,
            "hijack_host_desktop": False,
        }

    def _busy_task_reply(self, snap: TaskSnapshot) -> dict[str, Any]:
        return {
            "ok": True,
            "reply": snap.format_busy_reply(),
            "status": snap.status_line(),
            "lane": "sandbox",
            "intent": "task_busy",
            "capture": None,
            "target_mode": None,
            "screen_ask": False,
            "desktop_action": False,
            "sandbox_action": True,
            "brain": False,
            "task_status": True,
            "task": snap.as_dict(),
            "novnc_url": snap.novnc_url or None,
            "hijack_host_desktop": False,
        }

    def _run_sandbox_turn(self, user_text: str, *, goal: bool | None = None) -> dict[str, Any]:
        """Start/status/screenshot/click/type inside sandbox_vm (no host hijack)."""
        vm = self._vm_controller()
        control = parse_sandbox_command(user_text)
        intent_label = control or "agent"
        status_now = None
        try:
            status_now = vm.status()
        except Exception:
            status_now = None
        running = bool(status_now and status_now.meta.get("running"))
        if control == "start" or (not running and control not in {"stop", "status"}):
            self.status.set("Starting sandbox…")
        else:
            self.status.set("On sandbox…")

        if control == "start":
            result = vm.start()
            reply = result.message
            novnc = result.meta.get("novnc_url") if result.meta else None
            if result.path:
                reply = f"{reply}\n{result.path}"
            if novnc and "http" in str(novnc):
                reply = f"{reply}\nWatch: {novnc}"
            self.status.set("Idle")
            return {
                "ok": result.ok,
                "reply": reply,
                "status": self.status.text,
                "lane": "sandbox",
                "intent": "sandbox_start",
                "capture": result.path,
                "target_mode": None,
                "screen_ask": False,
                "desktop_action": False,
                "sandbox_action": True,
                "brain": False,
                "novnc_url": novnc,
                "hijack_host_desktop": False,
            }
        if control == "stop":
            result = vm.stop()
            self.status.set("Idle")
            return {
                "ok": result.ok,
                "reply": result.message,
                "status": self.status.text,
                "lane": "sandbox",
                "intent": "sandbox_stop",
                "capture": None,
                "target_mode": None,
                "screen_ask": False,
                "desktop_action": False,
                "sandbox_action": True,
                "brain": False,
                "hijack_host_desktop": False,
            }
        if control == "status" or user_text.strip().lower() in {"sandbox", "vm"}:
            result = vm.status()
            reply = result.message
            novnc = result.meta.get("novnc_url") if result.meta else None
            if novnc and "http" in str(novnc):
                reply = f"{reply}\nWatch: {novnc}"
            self.status.set("Idle")
            return {
                "ok": result.ok,
                "reply": reply,
                "status": self.status.text,
                "lane": "sandbox",
                "intent": "sandbox_status",
                "capture": None,
                "target_mode": None,
                "screen_ask": False,
                "desktop_action": False,
                "sandbox_action": True,
                "brain": False,
                "novnc_url": novnc,
                "hijack_host_desktop": False,
            }

        agent_result = self._agent().run(user_text, goal=goal)
        self.status.set("Idle")
        return {
            "ok": agent_result.ok,
            "reply": agent_result.text,
            "status": self.status.text,
            "lane": "sandbox",
            "intent": f"sandbox_{intent_label}",
            "capture": agent_result.screenshot_path or None,
            "target_mode": None,
            "screen_ask": False,
            "desktop_action": False,
            "sandbox_action": True,
            "brain": False,
            "novnc_url": agent_result.novnc_url,
            "hijack_host_desktop": False,
        }

    def _run_screen_describe_turn(self, user_text: str) -> dict[str, Any]:
        """Legacy capture → local VLM describe for explicit screen asks."""
        screen_ask = True
        capture_cfg = self._capture_cfg_for_turn(screen_ask)
        target = target_from_config(capture_cfg)
        watch_title = target.title_contains
        self.status.set(_watching_label(target.mode, watch_title))

        capture = build_capture_provider(capture_cfg)
        try:
            packet = capture.capture(target)
        except Exception as exc:
            self.status.set("Idle")
            return {
                "ok": False,
                "reply": (
                    f"Capture failed: {exc}\n"
                    "Set configs/capture.yaml provider to mss or auto "
                    "(stub is CI-only), then tap ↻ or restart the HUD."
                ),
                "status": "Idle",
                "lane": None,
                "intent": None,
                "capture": None,
                "target_mode": target.mode,
                "screen_ask": screen_ask,
                "desktop_action": False,
                "brain": False,
            }

        title_meta = None
        if isinstance(packet.meta, dict):
            title_meta = packet.meta.get("title") or packet.meta.get("title_contains")
        if title_meta:
            self.status.set(_watching_label(target.mode, str(title_meta)))

        self.status.set("Analyzing…")
        router = RoutingOrchestrator(
            self._routing_cfg_for_turn(screen_ask),
            on_status=self.status.set,
        )
        decision = router.decide(packet, workflow_id="describe")

        reply_bits: list[str] = []
        description = (decision.summary or decision.reason or "").strip()
        if description:
            description = truncate_screen_describe(description)
            reply_bits.append(description)
        reply_bits.append(f"Lane: {decision.lane} · {decision.workflow_id}")
        if packet.source == "stub":
            reply_bits.append(
                "Note: still on stub capture — install mss (`pip install -e \".[windows]\"`) "
                "and set capture.provider to mss/auto for a real desktop grab."
            )

        lowered = user_text.lower()
        if any(k in lowered for k in ("grok", "3d", "hard", "outsource")):
            self.status.set("Talking to Grok…")
            out = router.decide(packet, workflow_id="image_to_3d")
            out_summary = (out.summary or "").strip()
            if out_summary:
                out_summary = truncate_screen_describe(out_summary)
            reply_bits.append(f"Outsource ({out.lane}): {out_summary}")

        reply = "\n".join(reply_bits)
        self.status.set("Idle")
        return {
            "ok": True,
            "reply": reply,
            "status": self.status.text,
            "lane": decision.lane,
            "intent": "screen_describe",
            "capture": str(packet.image_path) if packet.image_path else None,
            "target_mode": target.mode,
            "screen_ask": screen_ask,
            "desktop_action": False,
            "brain": False,
        }

    def _push_js(self, callback: str, result: Any) -> None:
        payload = json.dumps(result)
        self._eval_js(f"window.{callback} && window.{callback}({payload})")

    def run_smoke_turn_async(self, user_text: str = "") -> dict[str, Any]:
        """
        Non-blocking turn for the HUD. Returns immediately; result via jarvisOnTurn.
        Serialized on ActionQueue (coalesce rapid SEND taps to latest text).
        """
        text = user_text or ""

        # Status asks must not wait behind a long sandbox/goal job, and must
        # not start a new turn that forgets the active task.
        if looks_like_task_status_ask(text) and (
            self._actions.busy("turn") or get_task_store().is_running()
        ):
            def status_job() -> None:
                try:
                    result = self._run_task_status_turn(text)
                    result = self._with_spoken(result)
                    result["overlay"] = True
                    self._push_js("jarvisOnTurn", result)
                except Exception as exc:
                    log.warning("task status overlay failed: %s", exc)

            threading.Thread(
                target=status_job, daemon=True, name="jarvis-task-status"
            ).start()
            return {
                "ok": True,
                "accepted": True,
                "queued": False,
                "overlay": True,
                "status": self.status.text,
            }

        def job() -> dict[str, Any]:
            return self.run_smoke_turn(text)

        accepted = self._actions.submit(
            "turn",
            job,
            on_done=lambda result: self._push_js("jarvisOnTurn", result),
            coalesce_key="turn",
            # Never start capture/VLM on top of an in-flight Update.
            reject_if_kinds=("update",),
        )
        if not accepted.get("accepted"):
            return {
                **accepted,
                "status": self.status.text,
            }
        return {
            "ok": True,
            "accepted": True,
            "queued": True,
            "status": self.status.text,
        }

    def speak_async(self, text: str) -> dict[str, Any]:
        """Speak off the WebView2 bridge thread (edge-tts / SAPI can block)."""

        def worker() -> None:
            try:
                self.speak(text)
            except Exception as exc:
                log.warning("speak_async failed: %s", exc)
                self.status.set("Idle")

        # Speak may overlap a finished turn's TTS; keep off the action queue so
        # it cannot deadlock behind an update. Still never on the js_api thread.
        threading.Thread(target=worker, daemon=True, name="jarvis-speak").start()
        return {"ok": True, "accepted": True, "status": "Speaking…"}

    def listen_async(self) -> dict[str, Any]:
        """Non-blocking mic capture; result via jarvisOnListen."""

        def job() -> dict[str, Any]:
            return self.listen()

        accepted = self._actions.submit(
            "listen",
            job,
            on_done=lambda result: self._push_js("jarvisOnListen", result),
            coalesce_key="listen",
        )
        if not accepted.get("accepted"):
            return {**accepted, "status": self.status.text}
        self.status.set("Listening…")
        return {"ok": True, "accepted": True, "status": "Listening…"}

    def on_launch_update_check_async(self) -> dict[str, Any]:
        """Non-blocking launch update check (git fetch must not freeze open)."""
        if self._launch_update_started:
            return {
                "ok": True,
                "accepted": True,
                "deduped": True,
                "status": self.status.text,
            }
        self._launch_update_started = True

        def job() -> dict[str, Any]:
            try:
                # Quiet status during launch check: chip text is enough via final push.
                return self.on_launch_update_check()
            except Exception as exc:
                log.warning("launch update check failed: %s", exc)
                try:
                    self.status.set("Idle")
                except Exception:
                    pass
                return {
                    "ok": False,
                    "skipped": False,
                    "message": str(exc),
                    "status": "Idle",
                }

        try:
            self._actions.submit(
                "update-check",
                job,
                on_done=lambda result: self._push_js("jarvisOnLaunchUpdate", result),
                coalesce_key="update-check",
            )
        except Exception as exc:
            log.warning("launch update submit failed: %s", exc)
            self._launch_update_started = False
            return {"ok": False, "accepted": False, "message": str(exc), "status": self.status.text}
        return {"ok": True, "accepted": True, "status": self.status.text}

    def schedule_launch_update_check(self, delay_sec: float | None = None) -> None:
        """Start launch update after boot ready + settle — never mid-boot / never on js_api."""

        settle = (
            _LAUNCH_UPDATE_SETTLE_SEC
            if delay_sec is None
            else max(0.0, float(delay_sec))
        )

        def _start() -> None:
            try:
                ready = self._ui_ready.wait(timeout=_LAUNCH_UPDATE_READY_TIMEOUT_SEC)
                if not ready:
                    log.info(
                        "launch update: boot ready timed out after %.0fs — continuing anyway",
                        _LAUNCH_UPDATE_READY_TIMEOUT_SEC,
                    )
                    self.notify_boot_ready(source="launch-update-timeout", settle_sec=0)
                if settle:
                    time.sleep(settle)
                self.on_launch_update_check_async()
            except Exception as exc:
                log.warning("schedule_launch_update_check: %s", exc)

        try:
            threading.Thread(
                target=_start, daemon=True, name="jarvis-launch-update"
            ).start()
        except Exception as exc:
            log.debug("schedule_launch_update_check thread: %s", exc)

    def check_for_updates_async(self) -> dict[str, Any]:
        if self.is_updating():
            return {
                "ok": False,
                "accepted": False,
                "busy": True,
                "message": "Update already in progress",
                "status": self.status.text,
            }

        def job() -> dict[str, Any]:
            try:
                return self.check_for_updates()
            except Exception as exc:
                return {
                    "ok": False,
                    "behind": False,
                    "dirty": False,
                    "needs_confirm": False,
                    "message": str(exc),
                    "status": "Idle",
                }

        self._actions.submit(
            "update-check",
            job,
            on_done=lambda result: self._push_js("jarvisOnUpdateCheck", result),
            coalesce_key="update-check",
        )
        self.status.set("Checking updates…")
        return {"ok": True, "accepted": True, "status": "Checking updates…"}

    def apply_updates_async(self, confirm_dirty: bool = False) -> dict[str, Any]:
        if self.is_updating() and self._updating:
            return {
                "ok": False,
                "accepted": False,
                "busy": True,
                "updated": False,
                "needs_confirm": False,
                "message": "Update already in progress",
                "status": self.status.text,
            }
        confirm = bool(confirm_dirty)

        def job() -> dict[str, Any]:
            try:
                return self.apply_updates(confirm_dirty=confirm)
            except Exception as exc:
                self._release_update()
                return {
                    "ok": False,
                    "updated": False,
                    "needs_confirm": False,
                    "message": str(exc),
                    "status": "Idle",
                    "restarting": False,
                }

        self._actions.submit(
            "update",
            job,
            on_done=lambda result: self._push_js("jarvisOnUpdateApply", result),
            coalesce_key="update",
        )
        self.status.set("Updating…")
        return {"ok": True, "accepted": True, "status": "Updating…"}
