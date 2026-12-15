from __future__ import annotations

import logging
from typing import Any, Callable

from jarvis.core.types import ContextPacket, RouteDecision
from jarvis.routing.grok import GrokRouter
from jarvis.routing.local_vlm import LocalVlmRouter
from jarvis.specialists.image_to_3d import ImageTo3DSpecialist

log = logging.getLogger(__name__)

StatusFn = Callable[[str], None]


class RoutingOrchestrator:
    """Applies local-first policy, then dispatches to lane implementations."""

    def __init__(
        self,
        routing_cfg: dict[str, Any] | None = None,
        *,
        on_status: StatusFn | None = None,
    ) -> None:
        self.cfg = routing_cfg or {}
        self.local = LocalVlmRouter(self.cfg.get("local"), on_status=on_status)
        self.grok = GrokRouter(self.cfg.get("grok"))
        self.image_to_3d = ImageTo3DSpecialist(
            (self.cfg.get("specialists") or {}).get("image_to_3d")
        )
        self.force = set(self.cfg.get("force_outsource_workflows") or [])
        self.threshold = float(self.cfg.get("confidence_threshold", 0.55))
        self.escalate = bool(self.cfg.get("escalate_on_low_confidence", True))

    def decide(self, packet: ContextPacket, workflow_id: str = "describe") -> RouteDecision:
        if workflow_id in self.force or workflow_id.startswith("specialist:"):
            return self._outsource(packet, workflow_id, reason="forced outsource workflow")

        local_decision = self.local.route(packet, workflow_id)
        if (
            self.escalate
            and local_decision.confidence < self.threshold
            and self.cfg.get("default_lane", "local") == "local"
        ):
            grok_provider = str((self.cfg.get("grok") or {}).get("provider", "stub")).lower()
            # Escalating to a stub Grok lane only replaces a useful local message
            # with a placeholder — keep the local answer (common after PR #7 auto-VLM).
            if grok_provider == "stub" and workflow_id not in self.force:
                log.info(
                    "local confidence %.2f < %.2f — skip stub Grok escalate",
                    local_decision.confidence,
                    self.threshold,
                )
                return local_decision
            log.info(
                "local confidence %.2f < %.2f — escalating",
                local_decision.confidence,
                self.threshold,
            )
            return self._outsource(
                packet,
                workflow_id,
                reason=f"low local confidence ({local_decision.confidence:.2f})",
            )
        return local_decision

    def _outsource(
        self, packet: ContextPacket, workflow_id: str, reason: str
    ) -> RouteDecision:
        if workflow_id in {"image_to_3d", "specialist:image_to_3d"}:
            result = self.image_to_3d.run(packet)
            return RouteDecision(
                lane="specialist:image_to_3d",
                workflow_id="image_to_3d",
                reason=reason,
                confidence=0.85,
                summary=result,
            )
        decision = self.grok.route(packet, workflow_id)
        decision.reason = f"{reason}; {decision.reason}"
        return decision
