from __future__ import annotations

from typing import Protocol

from jarvis.core.types import SkillCommand, SkillResult


class ArmController(Protocol):
    """
    Abstracted arm surface for Phase 1 stubs and Phase 2 hardware.

    Models may propose SkillCommands only. Joint angles stay inside kinematics.
    """

    name: str

    def execute(self, command: SkillCommand) -> SkillResult:
        ...

    def get_pose(self) -> tuple[float, float, float]:
        ...
