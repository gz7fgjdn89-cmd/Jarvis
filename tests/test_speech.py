from jarvis.desktop.speech import SpeechIO


def test_tts_stub_provider_logs_without_engine():
    speech = SpeechIO({"tts": {"provider": "stub"}, "stt": {"provider": "stub"}})
    result = speech.speak("Hello sir")
    assert result["ok"] is True
    assert result["stub"] is True
    assert "Hello" in result["message"]


def test_stt_stub_forced():
    speech = SpeechIO({"tts": {"provider": "stub"}, "stt": {"provider": "stub"}})
    result = speech.listen_once()
    assert result["stub"] is True
    assert result["text"] == ""


def test_speak_rejects_empty():
    speech = SpeechIO({"tts": {"provider": "stub"}})
    assert speech.speak("   ")["ok"] is False
