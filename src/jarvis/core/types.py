from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class SkillName(str, Enum):
    MOVE_TO = "move_to"
    GRAB = "grab"
    RELEASE = "release"
    HOLD_POSITION = "hold_position"


@dataclass
class ContextPacket:
    """Captured screen/camera context for routing."""

    source: str
    width: int
    height: int
    image_path: Path | None = None
    note: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class RouteDecision:
    """Router output: which lane handles this packet."""

    lane: str  # local | grok | specialist:<name>
    workflow_id: str
    reason: str
    confidence: float = 1.0
    summary: str = ""


@dataclass
class SkillCommand:
    """High-level arm skill — never raw joint angles from a model."""

    name: SkillName
    x: float | None = None
    y: float | None = None
    z: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class SkillResult:
    ok: bool
    message: str
    dry_run: bool
    detail: dict[str, Any] = field(default_factory=dict)
