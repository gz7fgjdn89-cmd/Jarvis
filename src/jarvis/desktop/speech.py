from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


def _tts_cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    cfg = cfg or {}
    return cfg.get("tts") or cfg


def _stt_cfg(cfg: dict[str, Any] | None) -> dict[str, Any]:
    cfg = cfg or {}
    return cfg.get("stt") or {}


class SpeechIO:
    """
    Windows-friendly speech helpers.

    TTS (preferred → fallback):
      1. edge-tts neural British male (en-GB-OliverNeural) — needs network
      2. pyttsx3 SAPI5 — prefer UK/British voice names if installed
      3. stub log

    STT:
      SpeechRecognition + sounddevice (or PyAudio mic) → recognize_google;
      stub when extras / mic missing (CI-safe).
    """

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self._engine: Any = None
        self._sapi_ready = False
        tts = _tts_cfg(self.cfg)
        self._tts_provider = str(tts.get("provider", "edge")).lower()
        # Oliver is the current edge-tts en-GB male neural; Ryan/Thomas were retired.
        self._edge_voice = str(tts.get("edge_voice", "en-GB-OliverNeural"))
        self._edge_rate = str(tts.get("edge_rate", "-8%"))
        self._edge_pitch = str(tts.get("edge_pitch", "-2Hz"))
        self._sapi_prefer = list(
            tts.get(
                "sapi_voice_prefer",
                [
                    "en-GB",
                    "British",
                    "United Kingdom",
                    "Oliver",
                    "George",
                    "Hazel",
                    "Ryan",
                ],
            )
        )
        self._rate = int(tts.get("rate", 165))
        # Do NOT call pyttsx3.init() here. Under pythonw + hidden .vbs launch,
        # eager SAPI/COM init has hung or crashed the HUD before the window paints.
        self._probe_edge_only()

    def _probe_edge_only(self) -> None:
        if self._tts_provider == "stub":
            log.info("TTS stub forced by config")
            return
        if self._tts_provider in {"edge", "auto"}:
            try:
                import edge_tts  # noqa: F401

                log.info("TTS preferred: edge-tts voice=%s", self._edge_voice)
            except ImportError:
                log.info("edge-tts not installed; will try SAPI/pyttsx3 on first speak")
                if self._tts_provider == "edge":
                    self._tts_provider = "sapi"

    def _ensure_sapi(self) -> None:
        if self._sapi_ready or self._tts_provider == "stub":
            return
        self._sapi_ready = True
        try:
            import pyttsx3

            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", self._rate)
            self._pick_sapi_voice()
            log.info("TTS SAPI/pyttsx3 ready (fallback or primary)")
        except Exception as exc:
            log.info("SAPI/pyttsx3 unavailable (%s)", exc)
            self._engine = None

    def _pick_sapi_voice(self) -> None:
        if self._engine is None:
            return
        try:
            voices = self._engine.getProperty("voices") or []
        except Exception:
            return
        for prefer in self._sapi_prefer:
            needle = prefer.lower()
            for voice in voices:
                name = f"{getattr(voice, 'name', '')} {getattr(voice, 'id', '')}".lower()
                if needle in name:
                    self._engine.setProperty("voice", voice.id)
                    log.info("Selected SAPI voice: %s", getattr(voice, "name", voice.id))
                    return

    def speak(self, text: str) -> dict[str, Any]:
        if not text.strip():
            return {"ok": False, "message": "empty text"}

        provider = self._tts_provider
        if provider in {"edge", "auto"}:
            result = self._speak_edge(text)
            if result.get("ok") and not result.get("stub"):
                return result
            log.info("edge-tts failed or missing; falling back (%s)", result.get("message"))

        self._ensure_sapi()
        if self._engine is not None:
            try:
                self._engine.say(text)
                self._engine.runAndWait()
                return {
                    "ok": True,
                    "stub": False,
                    "provider": "sapi",
                    "message": "spoken",
                }
            except Exception as exc:
                log.warning("SAPI TTS failed: %s", exc)
                return {"ok": False, "message": str(exc), "provider": "sapi"}

        log.info("[TTS stub] would speak: %s", text)
        return {
            "ok": True,
            "stub": True,
            "provider": "stub",
            "message": f"TTS stub: {text[:120]}",
            "platform": sys.platform,
        }

    def _speak_edge(self, text: str) -> dict[str, Any]:
        try:
            import edge_tts
        except ImportError:
            return {"ok": False, "stub": True, "message": "edge-tts not installed"}

        async def _synthesize(path: Path) -> None:
            communicate = edge_tts.Communicate(
                text,
                self._edge_voice,
                rate=self._edge_rate,
                pitch=self._edge_pitch,
            )
            await communicate.save(str(path))

        def _run_async(coro: Any) -> None:
            # Avoid asyncio.run() when a loop already exists (pywebview threads).
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop and loop.is_running():
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(asyncio.run, coro).result(timeout=120)
            else:
                asyncio.run(coro)

        path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                path = Path(tmp.name)
            _run_async(_synthesize(path))
            self._play_mp3(path)
            return {
                "ok": True,
                "stub": False,
                "provider": "edge",
                "voice": self._edge_voice,
                "rate": self._edge_rate,
                "pitch": self._edge_pitch,
                "message": "spoken",
            }
        except Exception as exc:
            log.warning("edge-tts speak failed: %s", exc)
            return {"ok": False, "message": str(exc), "provider": "edge"}
        finally:
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except Exception:
                    pass

    def _play_mp3(self, path: Path) -> None:
        """Play mp3 without extra deps on Windows; pygame optional elsewhere."""
        if sys.platform == "win32":
            # System.Windows.Media.MediaPlayer (PresentationCore)
            uri = path.resolve().as_uri()
            ps = (
                "Add-Type -AssemblyName PresentationCore; "
                f"$m = New-Object System.Windows.Media.MediaPlayer; "
                f"$m.Open([Uri]'{uri}'); $m.Play(); "
                "while ($m.NaturalDuration.HasTimeSpan -eq $false) { Start-Sleep -Milliseconds 50 }; "
                "$sec = [Math]::Max(0.2, $m.NaturalDuration.TimeSpan.TotalSeconds + 0.15); "
                "Start-Sleep -Seconds $sec; $m.Stop(); $m.Close()"
            )
            import subprocess

            from jarvis.win_subprocess import hidden_subprocess_kwargs

            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                check=False,
                capture_output=True,
                text=True,
                **hidden_subprocess_kwargs(),
            )
            return

        try:
            import pygame

            pygame.mixer.init()
            pygame.mixer.music.load(str(path))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
            pygame.mixer.music.unload()
        except Exception as exc:
            raise RuntimeError(
                f"Cannot play mp3 on {sys.platform}: {exc}. "
                "On Windows this uses PowerShell MediaPlayer; elsewhere install pygame."
            ) from exc

    def listen_once(self, timeout_s: float | None = None) -> dict[str, Any]:
        stt = _stt_cfg(self.cfg)
        if str(stt.get("provider", "auto")).lower() == "stub":
            return self._stt_stub("STT stub forced by config")

        timeout = float(timeout_s if timeout_s is not None else stt.get("timeout_s", 4.0))
        phrase_limit = float(stt.get("phrase_time_limit_s", 8.0))

        try:
            import speech_recognition as sr
        except ImportError as exc:
            return self._stt_stub(
                "SpeechRecognition missing — run: pip install -e \".[windows]\" "
                f"(or .[speech]), then restart the HUD. ({exc})"
            )

        audio, err = self._record_audio(sr, timeout=timeout, phrase_limit=phrase_limit)
        if audio is None:
            return self._stt_stub(err or self._mic_missing_message())

        try:
            text = sr.Recognizer().recognize_google(audio)
            return {"ok": True, "stub": False, "text": text, "provider": "google"}
        except Exception as exc:
            log.info("STT recognition failed: %s", exc)
            return {
                "ok": False,
                "stub": False,
                "text": "",
                "message": f"Could not recognize speech: {exc}",
            }

    @staticmethod
    def _mic_missing_message() -> str:
        return (
            "No mic backend — sounddevice is not installed. "
            'From the Jarvis folder run: pip install -e ".[windows]" '
            "then restart the HUD (Desktop icon or jarvis ui). Or type instead."
        )

    def _record_audio(
        self, sr: Any, *, timeout: float, phrase_limit: float
    ) -> tuple[Any | None, str | None]:
        """
        Prefer sounddevice (reliable wheels on Windows); fall back to PyAudio mic.
        Returns (audio, error_message). error_message is set when audio is None.
        """
        sd_import_error: Exception | None = None
        sd_runtime_error: Exception | None = None

        try:
            import io
            import wave

            import sounddevice as sd
        except ImportError as exc:
            sd_import_error = exc
            log.info("sounddevice not installed (%s); trying PyAudio mic", exc)
        else:
            try:
                sample_rate = 16_000
                # Fixed-length capture (no VAD yet); keep short for HUD mic button UX.
                seconds = max(1.0, min(float(phrase_limit), float(timeout) + 2.0))
                log.info("STT recording via sounddevice (%.1fs)", seconds)
                frames = int(sample_rate * seconds)
                recording = sd.rec(
                    frames, samplerate=sample_rate, channels=1, dtype="int16"
                )
                sd.wait()
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sample_rate)
                    wf.writeframes(recording.tobytes())
                buf.seek(0)
                with sr.AudioFile(buf) as source:
                    return sr.Recognizer().record(source), None
            except Exception as exc:
                sd_runtime_error = exc
                log.info(
                    "sounddevice record failed (%s); trying PyAudio mic", exc
                )

        try:
            recognizer = sr.Recognizer()
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.3)
                return (
                    recognizer.listen(
                        source, timeout=timeout, phrase_time_limit=phrase_limit
                    ),
                    None,
                )
        except Exception as exc:
            log.info("PyAudio mic STT unavailable (%s)", exc)

        if sd_import_error is not None:
            return None, self._mic_missing_message()
        if sd_runtime_error is not None:
            return (
                None,
                "Mic open failed — check Windows microphone permission for Python, "
                f"then try again. ({sd_runtime_error})",
            )
        return (
            None,
            "No mic backend — install sounddevice via pip install -e \".[windows]\" "
            "or PyAudio, grant mic permission, then restart the HUD. Or type instead.",
        )

    @staticmethod
    def _stt_stub(message: str) -> dict[str, Any]:
        log.info("STT stub: %s", message)
        return {
            "ok": True,
            "stub": True,
            "text": "",
            "message": message,
            "provider": "stub",
        }
