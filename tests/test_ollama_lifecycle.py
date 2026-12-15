from jarvis.routing.ollama_lifecycle import (
    OllamaReady,
    ensure_ollama_ready,
    resolve_installed_model,
)


def test_resolve_prefers_primary_then_fallback():
    available = ["qwen2.5vl:3b", "llama3:latest"]
    assert resolve_installed_model(available, "qwen3-vl:4b", ["qwen2.5vl:3b"]) == "qwen2.5vl:3b"
    assert resolve_installed_model(["qwen3-vl:4b"], "qwen3-vl:4b", ["qwen2.5vl:3b"]) == "qwen3-vl:4b"


def test_ensure_skips_start_when_up_and_model_present(monkeypatch):
    statuses: list[str] = []
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.ollama_is_up",
        lambda *_a, **_k: True,
    )
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.list_local_models",
        lambda *_a, **_k: ["qwen3-vl:4b"],
    )

    def boom_start():
        raise AssertionError("should not start")

    monkeypatch.setattr("jarvis.routing.ollama_lifecycle.start_ollama_process", boom_start)
    ready = ensure_ollama_ready(
        "http://127.0.0.1:11434",
        model="qwen3-vl:4b",
        fallbacks=["qwen2.5vl:3b"],
        on_status=statuses.append,
    )
    assert ready.ok is True
    assert ready.model == "qwen3-vl:4b"
    assert ready.started is False
    assert ready.pulled is False
    assert statuses == []


def test_ensure_starts_and_pulls_with_status_chips(monkeypatch):
    statuses: list[str] = []
    up = {"value": False}
    models: list[str] = []

    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.ollama_is_up",
        lambda *_a, **_k: up["value"],
    )
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.start_ollama_process",
        lambda: (True, "started mock serve"),
    )

    def fake_wait(host, timeout_sec, poll_sec=0.5):
        up["value"] = True
        return True

    monkeypatch.setattr("jarvis.routing.ollama_lifecycle.wait_until_up", fake_wait)
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.list_local_models",
        lambda *_a, **_k: list(models),
    )

    def fake_pull(host, model, timeout_sec):
        models.append(model)

    monkeypatch.setattr("jarvis.routing.ollama_lifecycle.pull_model", fake_pull)

    ready = ensure_ollama_ready(
        "http://127.0.0.1:11434",
        model="qwen3-vl:4b",
        fallbacks=["qwen2.5vl:3b"],
        on_status=statuses.append,
    )
    assert isinstance(ready, OllamaReady)
    assert ready.ok is True
    assert ready.started is True
    assert ready.pulled is True
    assert ready.model == "qwen3-vl:4b"
    assert statuses == ["Starting Ollama…", "Pulling model…"]


def test_ensure_autostart_disabled_when_down(monkeypatch):
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.ollama_is_up",
        lambda *_a, **_k: False,
    )
    ready = ensure_ollama_ready(
        "http://127.0.0.1:11434",
        autostart=False,
        auto_pull=False,
    )
    assert ready.ok is False
    assert "autostart disabled" in ready.message


def test_ensure_reports_missing_install(monkeypatch):
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.ollama_is_up",
        lambda *_a, **_k: False,
    )
    monkeypatch.setattr(
        "jarvis.routing.ollama_lifecycle.start_ollama_process",
        lambda: (False, "Ollama not found on PATH"),
    )
    ready = ensure_ollama_ready("http://127.0.0.1:11434")
    assert ready.ok is False
    assert "Ollama not found" in ready.message
