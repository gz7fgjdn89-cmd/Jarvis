"""Live sandbox/goal task progress — persist until the task finishes.

The HUD chip and detail panel, CLI printers, and status questions
(``how's it going`` / ``what are you working on``) all read this store.
Runtime file lives under the OS Jarvis data dir, next to lasting memory.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from jarvis.core.memory import jarvis_data_dir

log = logging.getLogger(__name__)

STORE_VERSION = 1
STORE_FILENAME = "task.json"
MAX_RECENT_ACTIONS = 12

TaskStatus = Literal["idle", "running", "done", "failed", "interrupted"]
Listener = Callable[["TaskSnapshot"], None]

# Status questions must not be routed as a new sandbox/goal turn.
_STATUS_ASK_RE = re.compile(
    r"^(?:please\s+)?(?:"
    r"how(?:'s|s| is| are)\s+(?:it|that|this|things)\s+going|"
    r"how(?:'s|s| is)\s+(?:the\s+)?(?:task|research|work|progress)\s+going|"
    r"how(?:'s|s| is)\s+progress|"
    r"what(?:'re| are)\s+you\s+(?:working\s+on|doing)|"
    r"what(?:'s| is)\s+(?:the\s+)?(?:current\s+)?(?:task|status|progress)|"
    r"what(?:'s| is)\s+going\s+on|"
    r"current\s+(?:task|progress|status)|"
    r"task\s+(?:status|progress)|"
    r"show\s+(?:me\s+)?(?:the\s+)?(?:task\s+)?progress|"
    r"are\s+you\s+still\s+(?:working|busy|on\s+it)|"
    r"where\s+are\s+(?:you|we)\s+(?:at|up\s+to)|"
    r"progress(?:\s+report)?|"
    r"status"
    r")\s*[.?!]*$",
    re.I,
)

_SANDBOX_STATUS_RE = re.compile(
    r"\b(?:sandbox|vm|docker|container)\b",
    re.I,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def task_store_path(data_dir: Path | None = None) -> Path:
    return (data_dir or jarvis_data_dir()) / STORE_FILENAME


def looks_like_task_status_ask(message: str) -> bool:
    """True for how's-it-going / what-are-you-working-on style asks."""
    text = (message or "").strip()
    if not text:
        return False
    lowered = text.lower()
    if _SANDBOX_STATUS_RE.search(lowered) and "status" in lowered:
        return False
    if lowered in {"sandbox", "vm"}:
        return False
    return _STATUS_ASK_RE.match(text) is not None


def pid_alive(pid: int) -> bool:
    """True if ``pid`` still looks like a live process on this machine."""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    except Exception:
        return False
    return True


@dataclass
class TaskSnapshot:
    task_id: str = ""
    goal: str = ""
    status: TaskStatus = "idle"
    current_step: str = ""
    doing: str = ""
    recent_actions: list[str] = field(default_factory=list)
    step_index: int = 0
    step_budget: int = 0
    started_at: str = ""
    updated_at: str = ""
    finished_at: str = ""
    result_preview: str = ""
    novnc_url: str = ""
    lane: str = ""
    pid: int = 0
    ok: bool = True

    @property
    def is_active(self) -> bool:
        return self.status == "running"

    @property
    def has_task(self) -> bool:
        return bool(self.task_id or self.goal)

    def chip_text(self) -> str:
        if self.status == "running":
            if self.step_budget > 0 and self.step_index > 0:
                return f"Working {self.step_index}/{self.step_budget}…"
            doing = (self.doing or self.current_step or "Working").strip()
            if len(doing) > 22:
                doing = doing[:21] + "…"
            if doing.lower().startswith("working"):
                return doing if doing.endswith("…") else f"{doing}…"
            return f"Working…"
        if self.status == "done":
            return "Task done"
        if self.status in {"failed", "interrupted"}:
            return "Task stopped"
        return "Idle"

    def status_line(self) -> str:
        if self.status == "running":
            doing = (self.doing or self.current_step or "Working").strip()
            if self.step_budget > 0 and self.step_index > 0:
                return f"Working {self.step_index}/{self.step_budget}: {doing}"
            return f"Working: {doing}"
        if self.status == "done":
            return "Task finished"
        if self.status == "interrupted":
            return "Task interrupted"
        if self.status == "failed":
            return "Task failed"
        return "Idle"

    def format_reply(self) -> str:
        """Answer a status question from persisted task state."""
        if not self.has_task:
            return (
                "I'm idle. No sandbox or goal task is in progress. "
                "Ask me to research something or use the sandboxed desktop."
            )
        lines: list[str] = []
        goal = self.goal or "the current task"
        if self.status == "running":
            lines.append(f"Still working on: {goal}")
        elif self.status == "done":
            lines.append(f"Finished: {goal}")
        elif self.status == "interrupted":
            lines.append(f"The last task was interrupted: {goal}")
        elif self.status == "failed":
            lines.append(f"The last task failed: {goal}")
        else:
            lines.append(f"Last task: {goal}")
        if self.current_step:
            step = self.current_step
            if self.step_budget > 0 and self.step_index > 0:
                step = f"{self.step_index}/{self.step_budget} — {step}"
            lines.append(f"Current step: {step}")
        if self.doing:
            lines.append(f"Doing: {self.doing}")
        if self.recent_actions:
            lines.append("Recent actions:")
            for action in self.recent_actions[-8:]:
                lines.append(f"- {action}")
        if self.result_preview and self.status != "running":
            preview = self.result_preview.strip()
            if len(preview) > 400:
                preview = preview[:397] + "..."
            lines.append(preview)
        if self.novnc_url and self.status == "running":
            lines.append(f"Watch: {self.novnc_url}")
        lines.append("Your Windows mouse was not moved.")
        return "\n".join(lines)

    def format_busy_reply(self) -> str:
        goal = self.goal or "a sandbox task"
        doing = self.doing or self.current_step or "working"
        return (
            f"Still working on: {goal}\n"
            f"Doing: {doing}\n"
            "Ask \"how's it going\" for the current step and recent actions. "
            "I will not start a new sandbox task until this one finishes."
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "status": self.status,
            "current_step": self.current_step,
            "doing": self.doing,
            "recent_actions": list(self.recent_actions),
            "step_index": self.step_index,
            "step_budget": self.step_budget,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "finished_at": self.finished_at,
            "result_preview": self.result_preview,
            "novnc_url": self.novnc_url,
            "lane": self.lane,
            "pid": self.pid,
            "ok": self.ok,
            "active": self.is_active,
            "chip": self.chip_text(),
            "status_line": self.status_line(),
            "reply": self.format_reply(),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> TaskSnapshot:
        data = raw if isinstance(raw, dict) else {}
        status = str(data.get("status") or "idle")
        if status not in {"idle", "running", "done", "failed", "interrupted"}:
            status = "idle"
        actions = data.get("recent_actions") or []
        if not isinstance(actions, list):
            actions = []
        try:
            step_index = int(data.get("step_index") or 0)
        except (TypeError, ValueError):
            step_index = 0
        try:
            step_budget = int(data.get("step_budget") or 0)
        except (TypeError, ValueError):
            step_budget = 0
        try:
            pid = int(data.get("pid") or 0)
        except (TypeError, ValueError):
            pid = 0
        return cls(
            task_id=str(data.get("task_id") or ""),
            goal=str(data.get("goal") or ""),
            status=status,  # type: ignore[arg-type]
            current_step=str(data.get("current_step") or ""),
            doing=str(data.get("doing") or ""),
            recent_actions=[str(a) for a in actions if str(a).strip()],
            step_index=step_index,
            step_budget=step_budget,
            started_at=str(data.get("started_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            finished_at=str(data.get("finished_at") or ""),
            result_preview=str(data.get("result_preview") or ""),
            novnc_url=str(data.get("novnc_url") or ""),
            lane=str(data.get("lane") or ""),
            pid=pid,
            ok=bool(data.get("ok", True)),
        )


class TaskStore:
    """Process-safe JSON store for the current (or last) sandbox/goal task."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or task_store_path()
        self._lock = threading.RLock()
        self._listeners: list[Listener] = []

    def on_change(self, fn: Listener) -> None:
        with self._lock:
            if fn not in self._listeners:
                self._listeners.append(fn)

    def snapshot(self) -> TaskSnapshot:
        with self._lock:
            snap = self._load_unlocked()
            snap = self._reconcile_unlocked(snap)
            return snap

    def is_running(self) -> bool:
        return self.snapshot().is_active

    def start(
        self,
        goal: str,
        *,
        lane: str = "sandbox",
        novnc_url: str = "",
        step_budget: int = 0,
        doing: str = "Starting the task",
        current_step: str = "Starting",
    ) -> TaskSnapshot:
        now = _now_iso()
        snap = TaskSnapshot(
            task_id="t_" + uuid.uuid4().hex[:10],
            goal=(goal or "").strip(),
            status="running",
            current_step=current_step,
            doing=doing,
            recent_actions=[],
            step_index=0,
            step_budget=max(0, int(step_budget or 0)),
            started_at=now,
            updated_at=now,
            finished_at="",
            result_preview="",
            novnc_url=novnc_url,
            lane=lane,
            pid=os.getpid(),
            ok=True,
        )
        return self._commit(snap)

    def update(
        self,
        *,
        current_step: str | None = None,
        doing: str | None = None,
        action: str | None = None,
        step_index: int | None = None,
        step_budget: int | None = None,
        novnc_url: str | None = None,
    ) -> TaskSnapshot:
        with self._lock:
            snap = self._reconcile_unlocked(self._load_unlocked())
            if snap.status != "running":
                return snap
            if current_step is not None:
                snap.current_step = str(current_step)
            if doing is not None:
                snap.doing = str(doing)
            if step_index is not None:
                snap.step_index = int(step_index)
            if step_budget is not None:
                snap.step_budget = int(step_budget)
            if novnc_url is not None:
                snap.novnc_url = str(novnc_url)
            if action:
                text = str(action).strip()
                if text:
                    snap.recent_actions.append(text)
                    snap.recent_actions = snap.recent_actions[-MAX_RECENT_ACTIONS:]
                    if not snap.current_step:
                        snap.current_step = text
            snap.updated_at = _now_iso()
            snap.pid = os.getpid()
            self._save_unlocked(snap)
            listeners = list(self._listeners)
        self._notify(listeners, snap)
        return snap

    def finish(
        self,
        *,
        ok: bool,
        result_preview: str = "",
        doing: str = "",
        current_step: str = "",
    ) -> TaskSnapshot:
        with self._lock:
            snap = self._load_unlocked()
            if not snap.has_task:
                return snap
            snap.status = "done" if ok else "failed"
            snap.ok = bool(ok)
            snap.doing = doing or ("Finished" if ok else "Stopped")
            snap.current_step = current_step or snap.doing
            if result_preview:
                snap.result_preview = str(result_preview).strip()[:1200]
            now = _now_iso()
            snap.updated_at = now
            snap.finished_at = now
            snap.pid = os.getpid()
            self._save_unlocked(snap)
            listeners = list(self._listeners)
        self._notify(listeners, snap)
        return snap

    def answer_status_ask(self) -> str:
        return self.snapshot().format_reply()

    def _commit(self, snap: TaskSnapshot) -> TaskSnapshot:
        with self._lock:
            self._save_unlocked(snap)
            listeners = list(self._listeners)
        self._notify(listeners, snap)
        return snap

    def _notify(self, listeners: list[Listener], snap: TaskSnapshot) -> None:
        for fn in listeners:
            try:
                fn(snap)
            except Exception as exc:  # noqa: BLE001
                log.debug("task progress listener failed: %s", exc)

    def _reconcile_unlocked(self, snap: TaskSnapshot) -> TaskSnapshot:
        if snap.status != "running":
            return snap
        if pid_alive(snap.pid):
            return snap
        snap.status = "interrupted"
        snap.ok = False
        snap.doing = "Interrupted — the process that was running this task is gone"
        snap.current_step = snap.current_step or "Interrupted"
        now = _now_iso()
        snap.updated_at = now
        snap.finished_at = now
        self._save_unlocked(snap)
        return snap

    def _load_unlocked(self) -> TaskSnapshot:
        path = self.path
        if not path.exists():
            return TaskSnapshot()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("task store unreadable (%s): %s", path, exc)
            return TaskSnapshot()
        if isinstance(raw, dict) and isinstance(raw.get("task"), dict):
            return TaskSnapshot.from_dict(raw["task"])
        if isinstance(raw, dict):
            return TaskSnapshot.from_dict(raw)
        return TaskSnapshot()

    def _save_unlocked(self, snap: TaskSnapshot) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": STORE_VERSION, "task": snap.as_dict()}
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)


_STORE_LOCK = threading.Lock()
_STORE: TaskStore | None = None


def get_task_store() -> TaskStore:
    """Shared store for this process. Recreates if JARVIS_DATA_DIR changed."""
    global _STORE
    path = task_store_path()
    with _STORE_LOCK:
        if _STORE is None or _STORE.path != path:
            _STORE = TaskStore(path)
        return _STORE


def reset_task_store_for_tests() -> None:
    """Drop the process singleton (tests isolate JARVIS_DATA_DIR)."""
    global _STORE
    with _STORE_LOCK:
        _STORE = None


def answer_task_status_ask() -> str:
    return get_task_store().answer_status_ask()


def attach_cli_progress_printer() -> None:
    """Print live step lines while a CLI sandbox/goal task runs."""
    store = get_task_store()
    last = {"line": "", "action": ""}

    def _print(snap: TaskSnapshot) -> None:
        if snap.status != "running":
            return
        line = snap.status_line()
        if line != last["line"]:
            last["line"] = line
            print(f"[task] {line}", flush=True)
        if snap.recent_actions:
            action = snap.recent_actions[-1]
            if action != last["action"]:
                last["action"] = action
                print(f"[task]   {action}", flush=True)

    store.on_change(_print)


def running_task_blocks_new_sandbox() -> TaskSnapshot | None:
    snap = get_task_store().snapshot()
    if snap.is_active:
        return snap
    return None
