from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger(__name__)

JobFn = Callable[[], Any]
DoneFn = Callable[[Any], None]


@dataclass
class _Job:
    kind: str
    fn: JobFn
    on_done: DoneFn | None
    coalesce_key: str | None = None


class ActionQueue:
    """
    Single-worker queue for HUD bridge work (turns, updates, listen).

    - Never runs two heavy jobs in parallel (safe re-entrancy).
    - Coalesce keys: a newer job with the same key replaces a pending one
      (debounce for rapid SEND / Update taps).
    - submit() always returns immediately — does not block the WebView2 js_api thread.
    """

    def __init__(self, name: str = "jarvis-actions") -> None:
        self._q: queue.Queue[_Job | None] = queue.Queue()
        self._lock = threading.Lock()
        self._pending: dict[str, _Job] = {}
        self._running_kind: str | None = None
        self._closed = False
        self._worker = threading.Thread(target=self._run, daemon=True, name=name)
        self._worker.start()

    @property
    def running_kind(self) -> str | None:
        with self._lock:
            return self._running_kind

    def busy(self, *kinds: str) -> bool:
        with self._lock:
            if self._running_kind is None:
                return False
            if not kinds:
                return True
            return self._running_kind in kinds

    def submit(
        self,
        kind: str,
        fn: JobFn,
        *,
        on_done: DoneFn | None = None,
        coalesce_key: str | None = None,
        reject_if_kinds: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """
        Enqueue work. If coalesce_key is set and a pending job has that key,
        replace it. If reject_if_kinds matches the running job, refuse.
        """
        with self._lock:
            if self._closed:
                return {"ok": False, "accepted": False, "message": "Action queue closed"}
            if reject_if_kinds and self._running_kind in reject_if_kinds:
                return {
                    "ok": False,
                    "accepted": False,
                    "busy": True,
                    "running": self._running_kind,
                    "message": f"Busy with {self._running_kind} — try again shortly",
                }
            job = _Job(kind=kind, fn=fn, on_done=on_done, coalesce_key=coalesce_key)
            if coalesce_key:
                # Drop any not-yet-started job with the same key (debounce).
                self._pending[coalesce_key] = job
                self._q.put(job)
                return {
                    "ok": True,
                    "accepted": True,
                    "coalesced": True,
                    "kind": kind,
                }
            self._q.put(job)
            return {"ok": True, "accepted": True, "kind": kind}

    def _run(self) -> None:
        while True:
            job = self._q.get()
            if job is None:
                return
            with self._lock:
                if job.coalesce_key:
                    pending = self._pending.get(job.coalesce_key)
                    if pending is not job:
                        # Superseded by a newer coalesce — skip.
                        continue
                    self._pending.pop(job.coalesce_key, None)
                self._running_kind = job.kind
            result: Any = None
            try:
                result = job.fn()
            except Exception as exc:
                log.exception("ActionQueue job %s failed: %s", job.kind, exc)
                result = {
                    "ok": False,
                    "message": str(exc),
                    "status": "Idle",
                }
            finally:
                with self._lock:
                    self._running_kind = None
            if job.on_done is not None:
                try:
                    job.on_done(result)
                except Exception as exc:
                    log.warning("ActionQueue on_done failed for %s: %s", job.kind, exc)

    def close(self) -> None:
        with self._lock:
            self._closed = True
        self._q.put(None)
