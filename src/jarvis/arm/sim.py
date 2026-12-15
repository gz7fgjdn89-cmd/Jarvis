from __future__ import annotations

import logging
from typing import Any

from jarvis.arm.kinematics import KinematicsAdapter
from jarvis.arm.safety import SafetyGate
from jarvis.core.types import SkillCommand, SkillName, SkillResult

log = logging.getLogger(__name__)


class SimulatedArm:
    """Stub/sim arm_controller — logs intended actions; respects SafetyGate."""

    name = "sim"

    def __init__(
        self,
        safety_cfg: dict[str, Any] | None = None,
        kinematics: KinematicsAdapter | None = None,
    ) -> None:
        self.gate = SafetyGate(safety_cfg)
        self.kin = kinematics or KinematicsAdapter()
        self._pose = (0.0, 0.15, 0.12)
        self._gripping = False

    def get_pose(self) -> tuple[float, float, float]:
        return self._pose

    def execute(self, command: SkillCommand) -> SkillResult:
        rejected = self.gate.check(command)
        if rejected is not None:
            log.warning("arm rejected: %s", rejected.message)
            return rejected

        dry = self.gate.dry_run
        if command.name is SkillName.MOVE_TO:
            assert command.x is not None and command.y is not None and command.z is not None
            joints = self.kin.xyz_to_joints(command.x, command.y, command.z)
            msg = (
                f"{'[DRY-RUN] ' if dry else ''}"
                f"move_to({command.x:.3f},{command.y:.3f},{command.z:.3f}) "
                f"via joints={joints}"
            )
            if not dry:
                self._pose = (command.x, command.y, command.z)
        elif command.name is SkillName.GRAB:
            msg = f"{'[DRY-RUN] ' if dry else ''}grab()"
            if not dry:
                self._gripping = True
        elif command.name is SkillName.RELEASE:
            msg = f"{'[DRY-RUN] ' if dry else ''}release()"
            if not dry:
                self._gripping = False
        elif command.name is SkillName.HOLD_POSITION:
            msg = (
                f"{'[DRY-RUN] ' if dry else ''}"
                f"hold_position at {self._pose} gripping={self._gripping}"
            )
        else:
            return SkillResult(ok=False, message=f"unknown skill {command.name}", dry_run=dry)

        log.info("arm: %s", msg)
        return SkillResult(
            ok=True,
            message=msg,
            dry_run=dry,
            detail={"pose": self._pose, "gripping": self._gripping},
        )
