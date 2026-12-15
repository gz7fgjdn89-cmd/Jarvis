from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


class EventBus:
    """Minimal in-process pub/sub for Phase 1."""

    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[Any], None]]] = defaultdict(list)

    def on(self, event: str, handler: Callable[[Any], None]) -> None:
        self._subs[event].append(handler)

    def emit(self, event: str, payload: Any = None) -> None:
        log.debug("event %s: %s", event, payload)
        for handler in self._subs.get(event, []):
            handler(payload)
