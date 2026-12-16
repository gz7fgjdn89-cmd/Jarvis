"""Git-sandboxed self-debug stub — real loop is Phase 5."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class EvolveResult:
    ok: bool
    message: str
    branch: str | None = None


class SelfEvolve:
    """Propose fixes on auto-fix/* branches only after health tests pass."""

    def __init__(self, permissions: dict[str, Any] | None = None) -> None:
        self.permissions = permissions or {}
        evolve = self.permissions.get("self_evolve") or {}
        self.branch_prefix = str(evolve.get("allowed_branch_prefix") or "auto-fix/")
        self.require_health = bool(evolve.get("require_health_tests", True))

    def propose_fix(self, error_summary: str) -> EvolveResult:
        log.info("self_evolve stub: %s", error_summary[:200])
        return EvolveResult(
            ok=False,
            message=(
                "self_evolve is a Phase 5 stub. "
                f"Would open {self.branch_prefix}<timestamp>, patch, "
                f"run tests/test_health.py (required={self.require_health}), "
                f"then escalate architecture rewrites to Grok. Error: {error_summary[:120]}"
            ),
            branch=None,
        )
