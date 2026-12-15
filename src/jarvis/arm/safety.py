from __future__ import annotations

import logging
import time
from typing import Any

from jarvis.core.types import SkillCommand, SkillName, SkillResult

log = logging.getLogger(__name__)


class SafetyGate:
    """dry-run / soft limits / software e-stop — always in front of arm_controller."""

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = cfg or {}
        self.dry_run = bool(self.cfg.get("dry_run", True))
        self.software_estop = bool(self.cfg.get("software_estop", False))
        self.allow = set(self.cfg.get("allowlisted_skills") or [s.value for s in SkillName])
        self.limits = self.cfg.get("workspace_limits_m") or {
            "x": [-0.25, 0.25],
            "y": [-0.05, 0.35],
            "z": [0.02, 0.30],
        }
        self.max_hz = float(self.cfg.get("max_skill_rate_hz", 2.0))
        self._last_ts = 0.0

    def check(self, command: SkillCommand) -> SkillResult | None:
        """Return a rejection SkillResult, or None if allowed to proceed."""
        if self.software_estop:
            return SkillResult(
                ok=False,
                message="software e-stop engaged — clear before motion",
                dry_run=self.dry_run,
            )
        if command.name.value not in self.allow:
            return SkillResult(
                ok=False,
                message=f"skill {command.name.value} not allowlisted",
                dry_run=self.dry_run,
            )
        now = time.monotonic()
        if self.max_hz > 0 and (now - self._last_ts) < (1.0 / self.max_hz):
            return SkillResult(
                ok=False,
                message="skill rate limit exceeded",
                dry_run=self.dry_run,
            )
        if command.name is SkillName.MOVE_TO:
            for axis, value in (("x", command.x), ("y", command.y), ("z", command.z)):
                if value is None:
                    return SkillResult(
                        ok=False,
                        message=f"move_to missing {axis}",
                        dry_run=self.dry_run,
                    )
                lo, hi = self.limits[axis]
                if not (lo <= value <= hi):
                    return SkillResult(
                        ok=False,
                        message=f"{axis}={value} outside soft limits [{lo}, {hi}]",
                        dry_run=self.dry_run,
                        detail={"axis": axis, "value": value, "limits": [lo, hi]},
                    )
        self._last_ts = now
        return None
