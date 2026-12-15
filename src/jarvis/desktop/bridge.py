from __future__ import annotations

import json
import logging
import threading
from typing import Any

from jarvis.capture.screen import build_capture_provider, target_from_config
from jarvis.config import load_configs
from jarvis.desktop.speech import SpeechIO
from jarvis.desktop.status import StatusBus
from jarvis.routing.policy import RoutingOrchestrator

log = logging.getLogger(__name__)

CHIP_W, CHIP_H = 220, 44
FULL_W, FULL_H = 380, 560


def _watching_label(target_mode: str, title: str | None) -> str:
    if target_mode == "window":
        label = (title or "window").strip() or "window"
        if len(label) > 28:
            label = label[:27] + "…"
        return f"Watching «{label}»…"
    return "Watching desktop…"


class JarvisBridge:
    """pywebview js_api — drives capture/routing + window chrome."""

    def __init__(self, window: Any | None = None) -> None:
        self.window = window
        self.status = StatusBus()
        self.collapsed = False
        self._cfgs = load_configs()
        self.speech = SpeechIO(self._cfgs.get("speech"))
        self.status.on_change(self._push_status)
        self.status.set("Idle")

    def bind_window(self, window: Any) -> None:
        self.window = window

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

    def run_smoke_turn(self, user_text: str = "") -> dict[str, Any]:
        """
        One chat turn: capture → local-first route (and optional outsource note).
        Updates status for the chip: Watching… / Thinking… / Talking to Grok… / Idle.
        """
        user_text = (user_text or "").strip()
        target = target_from_config(self._cfgs["capture"])
        watch_title = target.title_contains
        self.status.set(_watching_label(target.mode, watch_title))

        capture = build_capture_provider(self._cfgs["capture"])
        try:
            packet = capture.capture(target)
        except Exception as exc:
            self.status.set("Idle")
            return {
                "ok": False,
                "reply": f"Capture failed: {exc}",
                "status": "Idle",
                "lane": None,
                "capture": None,
                "target_mode": target.mode,
            }

        title_meta = None
        if isinstance(packet.meta, dict):
            title_meta = packet.meta.get("title") or packet.meta.get("title_contains")
        if title_meta:
            self.status.set(_watching_label(target.mode, str(title_meta)))

        self.status.set("Thinking locally…")
        router = RoutingOrchestrator(self._cfgs["routing"])
        decision = router.decide(packet, workflow_id="describe")

        reply_bits = [
            f"Lane: {decision.lane}",
            f"Workflow: {decision.workflow_id}",
            decision.summary or decision.reason,
        ]
        if packet.image_path:
            reply_bits.append(f"Capture: {packet.image_path.name} ({packet.source})")
        if user_text:
            reply_bits.insert(0, f"You said: {user_text}")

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
            "capture": str(packet.image_path),
            "target_mode": target.mode,
        }

    def run_smoke_turn_async(self, user_text: str = "") -> None:
        """Fire-and-forget for UI; result delivered via evaluate_js callback pattern."""

        def worker() -> None:
            result = self.run_smoke_turn(user_text)
            if self.window is not None:
                payload = json.dumps(result)
                try:
                    self.window.evaluate_js(
                        f"window.jarvisOnTurn && window.jarvisOnTurn({payload})"
                    )
                except Exception as exc:
                    log.debug("evaluate_js: %s", exc)

        threading.Thread(target=worker, daemon=True).start()
