from __future__ import annotations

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


class JarvisBridge:
    """pywebview js_api — drives capture/routing stubs + window chrome."""

    def __init__(self, window: Any | None = None) -> None:
        self.window = window
        self.status = StatusBus()
        self.speech = SpeechIO()
        self.collapsed = False
        self._cfgs = load_configs()
        self.status.set("Idle")

    def bind_window(self, window: Any) -> None:
        self.window = window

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
        Updates status for the chip: Watching desktop… / Talking to Grok… / Idle.
        """
        user_text = (user_text or "").strip()
        self.status.set("Watching desktop…")

        capture = build_capture_provider(self._cfgs["capture"])
        target = target_from_config(self._cfgs["capture"])
        packet = capture.capture(target)

        self.status.set("Thinking locally…")
        router = RoutingOrchestrator(self._cfgs["routing"])
        decision = router.decide(packet, workflow_id="describe")

        reply_bits = [
            f"Lane: {decision.lane}",
            f"Workflow: {decision.workflow_id}",
            decision.summary or decision.reason,
        ]
        if user_text:
            reply_bits.insert(0, f"You said: {user_text}")

        # If user asks for 3D / hard path, demo outsource status
        lowered = user_text.lower()
        outsource_note = ""
        if any(k in lowered for k in ("grok", "3d", "hard", "outsource")):
            self.status.set("Talking to Grok…")
            out = router.decide(packet, workflow_id="image_to_3d")
            outsource_note = f"Outsource ({out.lane}): {out.summary}"
            reply_bits.append(outsource_note)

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
                import json

                payload = json.dumps(result)
                try:
                    self.window.evaluate_js(f"window.jarvisOnTurn && window.jarvisOnTurn({payload})")
                except Exception as exc:
                    log.debug("evaluate_js: %s", exc)

        threading.Thread(target=worker, daemon=True).start()
