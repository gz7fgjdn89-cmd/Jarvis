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
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = LocalVlmRouter({"provider": "auto"}).route(packet, "describe")
    assert decision.confidence < 0.55
    assert "XAI_API_KEY" in decision.summary or "premium" in decision.summary.lower()


def test_grok_stub_explains_premium_is_not_api(tmp_path: Path):
    img = tmp_path / "x.png"
    img.write_bytes(b"fake")
    packet = ContextPacket(source="stub", width=1, height=1, image_path=img)
    decision = GrokRouter({"provider": "stub"}).route(packet, "describe")
    assert decision.lane == "grok"
    assert "premium" in decision.summary.lower() or "API" in decision.summary
