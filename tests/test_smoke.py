from jarvis.arm.sim import SimulatedArm
from jarvis.capture.base import CaptureTarget
from jarvis.capture.screen import target_from_config
from jarvis.capture.stub import StubCaptureProvider
from jarvis.cli import cmd_smoke
from jarvis.core.types import SkillCommand, SkillName
from jarvis.routing.policy import RoutingOrchestrator


def test_stub_capture(tmp_path):
    packet = StubCaptureProvider(output_dir=tmp_path).capture()
    assert packet.image_path is not None
    assert packet.image_path.exists()
    assert packet.width == 640


def test_window_target_stub(tmp_path):
    target = CaptureTarget(
        mode="window",
        title_contains="Blender",
        allow_background=True,
    )
    packet = StubCaptureProvider(output_dir=tmp_path).capture(target)
    assert packet.meta["target_mode"] == "window"
    assert packet.meta["allow_background"] is True
    assert packet.meta["title_contains"] == "Blender"


def test_target_from_config():
    t = target_from_config(
        {
            "default_target": "window",
            "window": {
                "title_contains": "Notion",
                "allow_background": True,
                "hwnd": None,
            },
        }
    )
    assert t.mode == "window"
    assert t.title_contains == "Notion"
    assert t.allow_background is True


def test_routing_local_and_outsource():
    packet = StubCaptureProvider().capture()
    orch = RoutingOrchestrator(
        {
            "confidence_threshold": 0.55,
            "force_outsource_workflows": ["image_to_3d"],
            "local": {"provider": "stub", "vlm_model": "qwen3-vl:4b"},
            "grok": {"provider": "stub"},
            "specialists": {"image_to_3d": {"provider": "stub"}},
        }
    )
    local = orch.decide(packet, "describe")
    assert local.lane == "local"
    out = orch.decide(packet, "image_to_3d")
    assert out.lane == "specialist:image_to_3d"


def test_arm_dry_run_and_limits():
    arm = SimulatedArm({"dry_run": True, "workspace_limits_m": {
        "x": [-0.25, 0.25], "y": [-0.05, 0.35], "z": [0.02, 0.30],
    }})
    ok = arm.execute(SkillCommand(SkillName.MOVE_TO, x=0.05, y=0.2, z=0.1))
    assert ok.ok and ok.dry_run
    bad = arm.execute(SkillCommand(SkillName.MOVE_TO, x=5.0, y=0.0, z=0.1))
    assert not bad.ok


def test_cli_smoke(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    # minimal configs relative to cwd — load_configs uses repo configs via jarvis.config
    from argparse import Namespace

    assert cmd_smoke(Namespace()) == 0
    assert "smoke OK" in capsys.readouterr().out
