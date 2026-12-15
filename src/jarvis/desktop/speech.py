from __future__ import annotations

import logging
import sys
from typing import Any

log = logging.getLogger(__name__)


class SpeechIO:
    """
    Windows-friendly speech helpers.

    TTS: prefers Windows SAPI via pyttsx3 (SAPI5) when available; otherwise logs.
    STT: stub by default — real mic STT needs OS permissions / optional engines.
    """

    def __init__(self) -> None:
        self._engine: Any = None
        self._init_tts()

    def _init_tts(self) -> None:
        try:
            import pyttsx3

            self._engine = pyttsx3.init()
            # Prefer a clearer rate for HUD replies
            self._engine.setProperty("rate", 175)
            log.info("TTS ready via pyttsx3 (SAPI5 on Windows)")
        except Exception as exc:
            log.info("TTS stub only (%s) — install pyttsx3 for speech out", exc)
            self._engine = None

    def speak(self, text: str) -> dict[str, Any]:
        if not text.strip():
            return {"ok": False, "message": "empty text"}
        if self._engine is None:
            log.info("[TTS stub] would speak: %s", text)
            return {
                "ok": True,
                "stub": True,
                "message": f"TTS stub: {text[:120]}",
                "platform": sys.platform,
            }
        try:
            self._engine.say(text)
            self._engine.runAndWait()
            return {"ok": True, "stub": False, "message": "spoken"}
        except Exception as exc:
            log.warning("TTS failed: %s", exc)
            return {"ok": False, "message": str(exc)}

    def listen_once(self, timeout_s: float = 4.0) -> dict[str, Any]:
        """
        Attempt one-shot STT. On Windows without mic/engine setup, returns a stub.
        Optional: speech_recognition + pyaudio later.
        """
        try:
            import speech_recognition as sr  # type: ignore

            recognizer = sr.Recognizer()
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.3)
                audio = recognizer.listen(source, timeout=timeout_s, phrase_time_limit=8)
            # Windows: try Google free endpoint only if network OK — keep optional
            try:
                text = recognizer.recognize_google(audio)
            except Exception:
                text = recognizer.recognize_sphinx(audio) if hasattr(recognizer, "recognize_sphinx") else ""
            return {"ok": True, "stub": False, "text": text}
        except Exception as exc:
            log.info("STT stub (%s) — click mic returns placeholder for smoke", exc)
            return {
                "ok": True,
                "stub": True,
                "text": "",
                "message": (
                    "STT stub: grant mic access and install SpeechRecognition "
                    "(+ PyAudio) for live dictation on Windows"
                ),
            }
