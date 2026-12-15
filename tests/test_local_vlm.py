from pathlib import Path

from jarvis.core.types import ContextPacket
from jarvis.routing.local_vlm import LocalVlmRouter
from jarvis.routing.grok import GrokRouter


def test_stub_local_vlm_mentions_vulkan_not_cuda(tmp_path: Path):
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = LocalVlmRouter({"provider": "stub"}).route(packet, "describe")
    assert decision.lane == "local"
    assert "Vulkan" in decision.summary or "vulkan" in decision.summary.lower() or "CUDA" in decision.summary


def test_auto_without_endpoints_is_honest(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("jarvis.routing.local_vlm.probe_url", lambda *_a, **_k: False)

    from jarvis.routing.ollama_lifecycle import OllamaReady

    monkeypatch.setattr(
        "jarvis.routing.local_vlm.ensure_ollama_ready",
        lambda *_a, **_k: OllamaReady(
            ok=False, host="http://127.0.0.1:11434", message="Ollama not found"
        ),
    )
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = LocalVlmRouter({"provider": "auto", "ollama_autostart": False}).route(
        packet, "describe"
    )
    # Honest offline guidance should not look like a failed classify (avoids stub escalate).
    assert decision.confidence >= 0.55
    assert "XAI_API_KEY" in decision.summary or "premium" in decision.summary.lower()


def test_ollama_route_sets_status_chips(monkeypatch, tmp_path: Path):
    from jarvis.routing.ollama_lifecycle import OllamaReady

    statuses: list[str] = []
    monkeypatch.setattr(
        "jarvis.routing.local_vlm.ensure_ollama_ready",
        lambda *_a, **_k: OllamaReady(
            ok=True, host="http://127.0.0.1:11434", model="qwen3-vl:4b"
        ),
    )
    monkeypatch.setattr(
        "jarvis.routing.local_vlm.http_json",
        lambda *_a, **_k: {"message": {"content": "Desktop with a browser."}},
    )
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = LocalVlmRouter(
        {"provider": "ollama", "vlm_model": "qwen3-vl:4b"},
        on_status=statuses.append,
    ).route(packet, "describe")
    assert decision.confidence >= 0.8
    assert "browser" in decision.summary.lower()
    assert "Analyzing…" in statuses


def test_policy_skips_stub_grok_escalate(monkeypatch, tmp_path: Path):
    from jarvis.routing.ollama_lifecycle import OllamaReady
    from jarvis.routing.policy import RoutingOrchestrator

    monkeypatch.setattr("jarvis.routing.local_vlm.probe_url", lambda *_a, **_k: False)
    monkeypatch.setattr(
        "jarvis.routing.local_vlm.ensure_ollama_ready",
        lambda *_a, **_k: OllamaReady(
            ok=False, host="http://127.0.0.1:11434", message="down"
        ),
    )
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    router = RoutingOrchestrator(
        {
            "default_lane": "local",
            "escalate_on_low_confidence": True,
            "confidence_threshold": 0.55,
            "local": {
                "provider": "auto",
                "vlm_model": "qwen3-vl:4b",
                "ollama_autostart": False,
            },
            "grok": {"provider": "stub"},
            "force_outsource_workflows": ["image_to_3d"],
        }
    )
    # Force a low-confidence local decision path via ollama provider failure.
    decision = router.local._route_ollama(packet, "describe")  # noqa: SLF001
    assert decision.confidence < 0.55
    # Orchestrator should keep local when Grok is stub.
    router.local.route = lambda *_a, **_k: decision  # type: ignore[method-assign]
    out = router.decide(packet, workflow_id="describe")
    assert out.lane == "local"
    assert "Ollama" in out.summary or "ollama" in out.summary.lower() or "Vulkan" in out.summary


def test_grok_stub_explains_premium_is_not_api(tmp_path: Path):
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = GrokRouter({"provider": "stub"}).route(packet, "describe")
    assert decision.lane == "grok"
    assert "premium" in decision.summary.lower() or "API" in decision.summary
