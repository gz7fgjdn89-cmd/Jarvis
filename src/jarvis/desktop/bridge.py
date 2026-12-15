from __future__ import annotations

import json
import logging
import threading
from typing import Any

from jarvis.capture.screen import build_capture_provider, target_from_config
from jarvis.config import load_configs
from jarvis.desktop.speech import SpeechIO
from jarvis.desktop.status import StatusBus
from jarvis.desktop.updater import apply_updates, check_updates, schedule_ui_restart
from jarvis.routing.policy import RoutingOrchestrator

log = logging.getLogger(__name__)

CHIP_W, CHIP_H = 220, 44
FULL_W, FULL_H = 380, 560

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
    """pywebview js_api — drives capture/routing + window chrome."""

    def __init__(self, window: Any | None = None) -> None:
        self.window = window
        self.status = StatusBus()
        self.collapsed = False
        self._cfgs = load_configs()
        self.speech = SpeechIO(self._cfgs.get("speech"))
        self._updating = False
        self.status.on_change(self._push_status)
        self.status.set("Idle")

    def bind_window(self, window: Any) -> None:
        self.window = window

    def _desktop_cfg(self) -> dict[str, Any]:
        cfg = self._cfgs.get("desktop") or {}
        return cfg if isinstance(cfg, dict) else {}

    def _push_status(self, text: str) -> None:
        if self.window is None:
            return
        payload = json.dumps(text)
        try:
            self.window.evaluate_js(
                f"window.jarvisOnStatus && window.jarvisOnStatus({payload})"
            )
        except Exception as exc:
            log.debug("evaluate_js status: %s", exc)

    def get_status(self) -> str:
        return self.status.text

    def set_status(self, text: str) -> str:
        self.status.set(text)
        return text

    def collapse(self) -> dict[str, Any]:
        self.collapsed = True
        if self.window is not None:
            try:
                self.window.resize(CHIP_W, CHIP_H)
            except Exception as exc:
                log.debug("resize chip: %s", exc)
        return {"ok": True, "collapsed": True, "status": self.status.text}

    def expand(self) -> dict[str, Any]:
        self.collapsed = False
        if self.window is not None:
            try:
                self.window.resize(FULL_W, FULL_H)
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
        if self._updating:
            return {
                "ok": False,
                "updated": False,
                "needs_confirm": False,
                "message": "Update already in progress",
                "status": self.status.text,
            }
        desk = self._desktop_cfg()
        self._updating = True
        self.status.set("Updating…")
        try:
            result = apply_updates(
                remote=str(desk.get("update_remote") or "origin"),
                branch=str(desk.get("update_branch") or "main"),
                extras=str(desk.get("update_extras") or "windows"),
                confirm_dirty=bool(confirm_dirty),
            )
        except Exception as exc:
            self._updating = False
            self.status.set("Idle")
            return {
                "ok": False,
                "updated": False,
                "needs_confirm": False,
                "message": str(exc),
                "status": "Idle",
            }

        if result.get("needs_confirm") and not confirm_dirty:
            self._updating = False
            self.status.set("Confirm update")
            return {**result, "status": self.status.text, "restarting": False}

        if not result.get("ok"):
            self._updating = False
            self.status.set("Update failed")
            threading.Timer(3.0, lambda: self.status.set("Idle")).start()
            return {**result, "status": self.status.text, "restarting": False}

        if result.get("updated"):
            self.status.set("Restarting…")
            schedule_ui_restart()
            return {**result, "status": self.status.text, "restarting": True}

        self._updating = False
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

    def _eval_js(self, expression: str) -> None:
        if self.window is None:
            return
        try:
            self.window.evaluate_js(expression)
        except Exception as exc:
            log.debug("evaluate_js failed: %s", exc)

    def run_smoke_turn(self, user_text: str = "") -> dict[str, Any]:
        """
        One chat turn: capture → local-first vision describe (and optional outsource).
        Chip: Watching… → Analyzing… → optional Talking to Grok… → Idle.
        """
        try:
            return self._run_smoke_turn_inner(user_text)
        except Exception as exc:
            log.exception("run_smoke_turn crashed: %s", exc)
            self.status.set("Idle")
            return {
                "ok": False,
                "reply": f"Describe failed: {exc}",
                "status": "Idle",
                "lane": None,
                "capture": None,
                "target_mode": None,
                "screen_ask": is_screen_ask(user_text or ""),
            }

    def _run_smoke_turn_inner(self, user_text: str = "") -> dict[str, Any]:
        user_text = (user_text or "").strip()
        screen_ask = is_screen_ask(user_text)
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
                "capture": None,
                "target_mode": target.mode,
                "screen_ask": screen_ask,
            }

        title_meta = None
        if isinstance(packet.meta, dict):
            title_meta = packet.meta.get("title") or packet.meta.get("title_contains")
        if title_meta:
            self.status.set(_watching_label(target.mode, str(title_meta)))

        self.status.set("Analyzing…")
        router = RoutingOrchestrator(self._routing_cfg_for_turn(screen_ask))
        decision = router.decide(packet, workflow_id="describe")

        reply_bits: list[str] = []
        if user_text:
            reply_bits.append(f"You said: {user_text}")
        # Prefer the model description first for screen asks; keep lane meta after.
        description = (decision.summary or decision.reason or "").strip()
        if description:
            reply_bits.append(description)
        reply_bits.append(f"Lane: {decision.lane} · {decision.workflow_id}")
        if packet.image_path:
            reply_bits.append(f"Capture: {packet.image_path.name} ({packet.source})")
        if packet.source == "stub" and screen_ask:
            reply_bits.append(
                "Note: still on stub capture — install mss (`pip install -e \".[windows]\"`) "
                "and set capture.provider to mss/auto for a real desktop grab."
            )

        lowered = user_text.lower()
        if any(k in lowered for k in ("grok", "3d", "hard", "outsource")):
            self.status.set("Talking to Grok…")
            out = router.decide(packet, workflow_id="image_to_3d")
            reply_bits.append(f"Outsource ({out.lane}): {out.summary}")

        reply = "\n".join(reply_bits)
        self.status.set("Idle")
        return {
            "ok": True,
            "reply": reply,
            "status": self.status.text,
            "lane": decision.lane,
            "capture": str(packet.image_path) if packet.image_path else None,
            "target_mode": target.mode,
            "screen_ask": screen_ask,
        }

    def run_smoke_turn_async(self, user_text: str = "") -> dict[str, Any]:
        """
        Non-blocking turn for the HUD. Returns immediately; result via jarvisOnTurn.
        Avoids WebView2 js_api freezes during mss capture / VLM / TTS.
        """

        def worker() -> None:
            result = self.run_smoke_turn(user_text)
            payload = json.dumps(result)
            self._eval_js(f"window.jarvisOnTurn && window.jarvisOnTurn({payload})")

        threading.Thread(target=worker, daemon=True, name="jarvis-turn").start()
        return {"ok": True, "accepted": True, "status": self.status.text}

    def speak_async(self, text: str) -> dict[str, Any]:
        """Speak off the WebView2 bridge thread (edge-tts / SAPI can block)."""

        def worker() -> None:
            try:
                self.speak(text)
            except Exception as exc:
                log.warning("speak_async failed: %s", exc)
                self.status.set("Idle")

        threading.Thread(target=worker, daemon=True, name="jarvis-speak").start()
        return {"ok": True, "accepted": True, "status": "Speaking…"}

    def on_launch_update_check_async(self) -> dict[str, Any]:
        """Non-blocking launch update check (git fetch must not freeze open)."""

        def worker() -> None:
            try:
                result = self.on_launch_update_check()
            except Exception as exc:
                result = {
                    "ok": False,
                    "skipped": False,
                    "message": str(exc),
                    "status": "Idle",
                }
            payload = json.dumps(result)
            self._eval_js(
                f"window.jarvisOnLaunchUpdate && window.jarvisOnLaunchUpdate({payload})"
            )

        threading.Thread(target=worker, daemon=True, name="jarvis-launch-update").start()
        return {"ok": True, "accepted": True, "status": self.status.text}

    def check_for_updates_async(self) -> dict[str, Any]:
        def worker() -> None:
            try:
                result = self.check_for_updates()
            except Exception as exc:
                result = {
                    "ok": False,
                    "behind": False,
                    "dirty": False,
                    "needs_confirm": False,
                    "message": str(exc),
                    "status": "Idle",
                }
            payload = json.dumps(result)
            self._eval_js(
                f"window.jarvisOnUpdateCheck && window.jarvisOnUpdateCheck({payload})"
            )

        threading.Thread(target=worker, daemon=True, name="jarvis-update-check").start()
        return {"ok": True, "accepted": True, "status": "Checking updates…"}

    def apply_updates_async(self, confirm_dirty: bool = False) -> dict[str, Any]:
        def worker() -> None:
            try:
                result = self.apply_updates(confirm_dirty=bool(confirm_dirty))
            except Exception as exc:
                result = {
                    "ok": False,
                    "updated": False,
                    "needs_confirm": False,
                    "message": str(exc),
                    "status": "Idle",
                    "restarting": False,
                }
            payload = json.dumps(result)
            self._eval_js(
                f"window.jarvisOnUpdateApply && window.jarvisOnUpdateApply({payload})"
            )

        threading.Thread(target=worker, daemon=True, name="jarvis-update-apply").start()
        return {"ok": True, "accepted": True, "status": "Updating…"}
