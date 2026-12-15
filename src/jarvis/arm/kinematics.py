from __future__ import annotations

import logging

log = logging.getLogger(__name__)


class KinematicsAdapter:
    """
    Lightweight coordinate / IK placeholder.

    Real DOF math lands when SKU is chosen. Models never call this directly.
    """

    def __init__(self, link_lengths_m: tuple[float, float] = (0.15, 0.12)) -> None:
        self.link_lengths_m = link_lengths_m

    def xyz_to_joints(self, x: float, y: float, z: float) -> tuple[float, ...]:
        # Stub: return a deterministic fake joint tuple for logging only.
        joints = (y, z, x, 0.0)
        log.debug("IK stub xyz=(%.3f,%.3f,%.3f) -> joints=%s", x, y, z, joints)
        return joints

    def joints_to_xyz(self, joints: tuple[float, ...]) -> tuple[float, float, float]:
        if len(joints) < 3:
            return (0.0, 0.0, 0.1)
        return (joints[2], joints[0], joints[1])
