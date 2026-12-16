from jarvis.desktop.speech import SpeechIO


def test_tts_stub_provider_logs_without_engine():
    speech = SpeechIO({"tts": {"provider": "stub"}, "stt": {"provider": "stub"}})
    result = speech.speak("Hello sir")
    assert result["ok"] is True
    assert result["stub"] is True
    assert "Hello" in result["message"]


def test_edge_voice_defaults_to_oliver_british():
    speech = SpeechIO({"tts": {"provider": "stub"}})
    assert speech._edge_voice == "en-GB-OliverNeural"
    assert speech._edge_rate == "-8%"
    assert speech._edge_pitch == "-2Hz"


def test_stt_stub_forced():
    speech = SpeechIO({"tts": {"provider": "stub"}, "stt": {"provider": "stub"}})
    result = speech.listen_once()
    assert result["stub"] is True
    assert result["text"] == ""


def test_speak_rejects_empty():
    speech = SpeechIO({"tts": {"provider": "stub"}})
    assert speech.speak("   ")["ok"] is False


def test_mic_missing_message_mentions_windows_extra():
    msg = SpeechIO._mic_missing_message()
    assert "sounddevice" in msg
    assert '.[windows]' in msg or ".[windows]" in msg
    assert "type" in msg.lower()


def test_stt_clear_error_when_backends_missing(monkeypatch):
    speech = SpeechIO({"tts": {"provider": "stub"}, "stt": {"provider": "auto"}})

    class FakeSR:
        class Recognizer:
            def recognize_google(self, audio):
                return "hi"

        class Microphone:
            def __enter__(self):
                raise RuntimeError("no pyaudio")

            def __exit__(self, *args):
                return False

        class AudioFile:
            pass

    def fake_record(sr, *, timeout, phrase_limit):
        return None, SpeechIO._mic_missing_message()

    monkeypatch.setitem(__import__("sys").modules, "speech_recognition", FakeSR)
    monkeypatch.setattr(speech, "_record_audio", fake_record)
    result = speech.listen_once()
    assert result["stub"] is True
    assert "sounddevice" in result["message"]
    assert "windows" in result["message"]
