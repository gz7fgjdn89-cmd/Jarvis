"""Lasting local memory — durable facts on this PC, never chat transcripts.

Store lives under the OS user data dir (Windows: ``%LOCALAPPDATA%\\Jarvis``),
not inside the git repo. Only preferences, names, decisions, and standing
instructions are kept. Secrets are refused. Each chat turn injects a small
relevant subset into the model prompt.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

log = logging.getLogger(__name__)

MemoryKind = Literal["preference", "name", "decision", "instruction", "fact"]
MemoryAction = Literal["remember", "list", "forget"]

STORE_VERSION = 1
STORE_FILENAME = "memory.json"
DEFAULT_MAX_INJECT = 8
DEFAULT_MAX_MEMORIES = 200
DEFAULT_MAX_TEXT = 400

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "to",
        "of",
        "in",
        "on",
        "for",
        "is",
        "am",
        "are",
        "was",
        "were",
        "be",
        "been",
        "i",
        "me",
        "my",
        "you",
        "your",
        "we",
        "our",
        "it",
        "this",
        "that",
        "with",
        "from",
        "as",
        "at",
        "by",
        "do",
        "does",
        "did",
        "please",
        "jarvis",
        "remember",
        "forget",
        "memory",
        "memories",
    }
)

# Refuse anything that looks like a credential, key, or secret dump.
_SECRET_RE = re.compile(
    r"(?:"
    r"\bpassword\b|\bpasswd\b|\bpassphrase\b|"
    r"\bapi[\s_-]?keys?\b|\bapikey\b|"
    r"\bsecret(?:[\s_-]?key)?\b|"
    r"\baccess[\s_-]?token\b|\bauth[\s_-]?token\b|"
    r"\bprivate[\s_-]?key\b|\bssh-rsa\b|"
    r"\bbearer\s+[A-Za-z0-9._\-+/=]{8,}|"
    r"\bxai-[A-Za-z0-9]{8,}|"
    r"\bsk-[A-Za-z0-9]{8,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"\baws_secret\b|\bclient_secret\b|"
    r"\bcredentials?\b|"
    r"\bxai_api_key\b|\bopenai_api_key\b"
    r")",
    re.I,
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9._-]{10,}")
_LONG_HEX_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")

_REMEMBER_RE = re.compile(
    r"^(?:please\s+)?(?:remember|note|keep\s+in\s+mind)"
    r"(?:\s+that|\s+this)?[:\s]+(.+)$",
    re.I | re.S,
)
_LIST_RE = re.compile(
    r"^(?:"
    r"list(?:\s+my)?\s+memor(?:y|ies)|"
    r"show(?:\s+my)?\s+memor(?:y|ies)|"
    r"what\s+do\s+you\s+remember|"
    r"what\s+have\s+you\s+remembered|"
    r"show\s+what\s+you\s+remember|"
    r"recall\s+memor(?:y|ies)"
    r")\s*[.?!]?$",
    re.I,
)
_FORGET_RE = re.compile(
    r"^(?:please\s+)?(?:forget|delete|drop|remove)"
    r"(?:\s+memory|\s+the\s+memory)?"
    r"(?:\s+that|\s+about)?[:\s]+(.+)$",
    re.I | re.S,
)
# Bare "forget it" / "forget that" is a cancel, not a memory wipe.
_FORGET_BARE_RE = re.compile(
    r"^(?:please\s+)?(?:forget|delete)\s+(?:it|that|this)\s*[.!]??$",
    re.I,
)

_NAME_RE = re.compile(
    r"^(?:my name is|call me)\s+([A-Za-z][\w'-]*(?:\s+[A-Za-z][\w'-]*){0,2})\s*[.!]??$",
    re.I,
)
_PREFER_RE = re.compile(
    r"^(?:i prefer|i'd prefer|i would prefer|my preference is)\s+(.+)$",
    re.I | re.S,
)
_ALWAYS_RE = re.compile(
    r"^(?:always|never|from now on[,:]?)\s+(.+)$",
    re.I | re.S,
)
_INSTRUCTION_RE = re.compile(
    r"^(?:standing instruction|remember this instruction)[:\s]+(.+)$",
    re.I | re.S,
)
_DECIDED_RE = re.compile(
    r"^(?:i decided|we decided|the decision is|decision:)\s+(.+)$",
    re.I | re.S,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def jarvis_data_dir() -> Path:
    """OS user data dir for Jarvis runtime files (not the git checkout).

    Windows: ``%LOCALAPPDATA%\\Jarvis`` (e.g. ``C:\\Users\\<you>\\AppData\\Local\\Jarvis``).
    Override with ``JARVIS_DATA_DIR`` (tests / unusual installs).
    """
    override = (os.environ.get("JARVIS_DATA_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        local = (os.environ.get("LOCALAPPDATA") or "").strip()
        if local:
            return Path(local) / "Jarvis"
        return Path.home() / "AppData" / "Local" / "Jarvis"
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return Path(xdg) / "jarvis"
    return Path.home() / ".local" / "share" / "jarvis"


def memory_store_path(data_dir: Path | None = None) -> Path:
    return (data_dir or jarvis_data_dir()) / STORE_FILENAME


def looks_like_secret(text: str) -> bool:
    raw = text or ""
    if _SECRET_RE.search(raw):
        return True
    if _JWT_RE.search(raw):
        return True
    if _LONG_HEX_RE.search(raw) and re.search(r"key|token|secret|password", raw, re.I):
        return True
    return False


def tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9'-]{1,}", (text or "").lower())
    return {w for w in words if w not in _STOPWORDS and len(w) > 2}


def infer_kind(text: str) -> MemoryKind:
    lowered = (text or "").strip().lower()
    if _NAME_RE.match(text or "") or lowered.startswith("my name is") or lowered.startswith(
        "call me"
    ):
        return "name"
    if _PREFER_RE.match(text or "") or "prefer" in lowered:
        return "preference"
    if (
        _ALWAYS_RE.match(text or "")
        or _INSTRUCTION_RE.match(text or "")
        or lowered.startswith("always ")
        or lowered.startswith("never ")
        or lowered.startswith("from now on")
    ):
        return "instruction"
    if _DECIDED_RE.match(text or "") or "decid" in lowered:
        return "decision"
    return "fact"


def extract_implicit_fact(message: str) -> tuple[MemoryKind, str] | None:
    """Pull a durable fact from a normal user utterance (not a remember-command)."""
    text = (message or "").strip()
    if not text or "?" in text:
        return None
    m = _NAME_RE.match(text)
    if m:
        name = m.group(1).strip()
        return "name", f"User's name is {name}"
    m = _PREFER_RE.match(text)
    if m:
        return "preference", f"Prefers {m.group(1).strip().rstrip('.')}"
    m = _INSTRUCTION_RE.match(text)
    if m:
        return "instruction", m.group(1).strip().rstrip(".")
    m = _ALWAYS_RE.match(text)
    if m:
        body = text.rstrip(".")
        return "instruction", body[0].upper() + body[1:] if body else body
    m = _DECIDED_RE.match(text)
    if m:
        return "decision", m.group(1).strip().rstrip(".")
    return None


@dataclass(frozen=True)
class MemoryCommand:
    action: MemoryAction
    payload: str = ""


def parse_memory_command(message: str) -> MemoryCommand | None:
    """Detect explicit remember / list / forget utterances."""
    text = (message or "").strip()
    if not text:
        return None
    if _LIST_RE.match(text):
        return MemoryCommand("list")
    if _FORGET_BARE_RE.match(text):
        return None
    m = _FORGET_RE.match(text)
    if m:
        payload = m.group(1).strip().strip("\"'")
        if payload.lower() in {"it", "that", "this"}:
            return None
        return MemoryCommand("forget", payload)
    # "do you remember" is a question, not a store request.
    if re.match(r"^(?:do|did|can|could)\s+you\s+remember\b", text, re.I):
        return None
    m = _REMEMBER_RE.match(text)
    if m:
        return MemoryCommand("remember", m.group(1).strip().strip("\"'"))
    return None


def looks_like_memory_command(message: str) -> bool:
    return parse_memory_command(message) is not None


@dataclass
class MemoryRecord:
    id: str
    kind: MemoryKind
    text: str
    tags: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> MemoryRecord | None:
        text = str(raw.get("text") or "").strip()
        mid = str(raw.get("id") or "").strip()
        if not text or not mid:
            return None
        kind_raw = str(raw.get("kind") or "fact")
        kind: MemoryKind = (
            kind_raw  # type: ignore[assignment]
            if kind_raw in {"preference", "name", "decision", "instruction", "fact"}
            else "fact"
        )
        tags = [str(t) for t in (raw.get("tags") or []) if str(t).strip()]
        return cls(
            id=mid,
            kind=kind,
            text=text,
            tags=tags,
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )


@dataclass
class MemoryResult:
    ok: bool
    message: str
    records: list[MemoryRecord] = field(default_factory=list)
    refused_secret: bool = False


class MemoryStore:
    """JSON fact store with secret filtering and keyword retrieval."""

    def __init__(
        self,
        path: Path | None = None,
        *,
        max_inject: int = DEFAULT_MAX_INJECT,
        max_memories: int = DEFAULT_MAX_MEMORIES,
        max_text: int = DEFAULT_MAX_TEXT,
        enabled: bool = True,
    ) -> None:
        self.path = path or memory_store_path()
        self.max_inject = max(1, int(max_inject))
        self.max_memories = max(1, int(max_memories))
        self.max_text = max(32, int(max_text))
        self.enabled = bool(enabled)
        self._lock = threading.Lock()

    def list_memories(self) -> list[MemoryRecord]:
        with self._lock:
            return list(self._load_unlocked())

    def remember(
        self,
        text: str,
        *,
        kind: MemoryKind | None = None,
    ) -> MemoryResult:
        if not self.enabled:
            return MemoryResult(ok=False, message="Memory is disabled.")
        cleaned = re.sub(r"\s+", " ", (text or "").strip())
        if not cleaned:
            return MemoryResult(ok=False, message="Nothing to remember.")
        if len(cleaned) > self.max_text:
            cleaned = cleaned[: self.max_text].rstrip()
        if looks_like_secret(cleaned):
            return MemoryResult(
                ok=False,
                message="I will not store secrets, keys, passwords, or tokens in memory.",
                refused_secret=True,
            )
        record_kind = kind or infer_kind(cleaned)
        tags = sorted(tokenize(cleaned))
        now = _now_iso()
        with self._lock:
            records = self._load_unlocked()
            key = cleaned.lower()
            for existing in records:
                if existing.text.lower() == key:
                    existing.updated_at = now
                    existing.kind = record_kind
                    existing.tags = tags
                    self._save_unlocked(records)
                    return MemoryResult(
                        ok=True,
                        message=f"Already remembered ({existing.id}): {existing.text}",
                        records=[existing],
                    )
            if len(records) >= self.max_memories:
                return MemoryResult(
                    ok=False,
                    message=f"Memory is full ({self.max_memories} facts). Forget one first.",
                )
            rec = MemoryRecord(
                id="m_" + uuid.uuid4().hex[:8],
                kind=record_kind,
                text=cleaned,
                tags=tags,
                created_at=now,
                updated_at=now,
            )
            records.append(rec)
            self._save_unlocked(records)
        return MemoryResult(
            ok=True,
            message=f"Remembered ({rec.id}): {rec.text}",
            records=[rec],
        )

    def forget(self, query: str) -> MemoryResult:
        needle = (query or "").strip()
        if not needle:
            return MemoryResult(ok=False, message="Say which memory to forget (id or words).")
        with self._lock:
            records = self._load_unlocked()
            matches = self._match_unlocked(records, needle)
            if not matches:
                return MemoryResult(ok=False, message=f"No memory matched {needle!r}.")
            if len(matches) > 1:
                lines = [f"Several memories match {needle!r}. Forget by id:"]
                lines.extend(self._format_records(matches))
                return MemoryResult(ok=False, message="\n".join(lines), records=matches)
            victim = matches[0]
            kept = [r for r in records if r.id != victim.id]
            self._save_unlocked(kept)
        return MemoryResult(
            ok=True,
            message=f"Forgot ({victim.id}): {victim.text}",
            records=[victim],
        )

    def relevant(self, query: str, *, limit: int | None = None) -> list[MemoryRecord]:
        cap = self.max_inject if limit is None else max(0, int(limit))
        if cap <= 0:
            return []
        records = self.list_memories()
        if not records:
            return []
        q_tokens = tokenize(query)
        scored: list[tuple[int, MemoryRecord]] = []
        for rec in records:
            score = self._score(rec, q_tokens, query)
            if score > 0:
                scored.append((score, rec))
        scored.sort(key=lambda item: (-item[0], item[1].updated_at), reverse=False)
        return [rec for _, rec in scored[:cap]]

    def format_context(self, query: str) -> str:
        hits = self.relevant(query)
        if not hits:
            return ""
        lines = [
            "Relevant lasting memories (use only if they help; do not invent others):"
        ]
        for rec in hits:
            lines.append(f"- [{rec.kind}] {rec.text}")
        return "\n".join(lines)

    def format_list(self, records: list[MemoryRecord] | None = None) -> str:
        rows = self.list_memories() if records is None else records
        if not rows:
            return "No lasting memories stored."
        lines = [f"{len(rows)} lasting memor{'y' if len(rows) == 1 else 'ies'}:"]
        lines.extend(self._format_records(rows))
        lines.append("Say forget <id> to drop one. Secrets are never stored.")
        return "\n".join(lines)

    def ingest_user_message(self, message: str) -> MemoryResult | None:
        """Store implicit durable facts from a normal chat turn. Skip questions."""
        extracted = extract_implicit_fact(message)
        if extracted is None:
            return None
        kind, text = extracted
        return self.remember(text, kind=kind)

    def handle_command(self, message: str) -> MemoryResult | None:
        cmd = parse_memory_command(message)
        if cmd is None:
            return None
        if cmd.action == "list":
            records = self.list_memories()
            return MemoryResult(ok=True, message=self.format_list(records), records=records)
        if cmd.action == "forget":
            if cmd.payload.lower() in {"all", "everything", "all memories"}:
                return self._forget_all()
            return self.forget(cmd.payload)
        return self.remember(cmd.payload)

    def _forget_all(self) -> MemoryResult:
        with self._lock:
            records = self._load_unlocked()
            self._save_unlocked([])
        n = len(records)
        return MemoryResult(
            ok=True,
            message=f"Forgot all {n} lasting memor{'y' if n == 1 else 'ies'}.",
            records=records,
        )

    def _score(self, rec: MemoryRecord, q_tokens: set[str], query: str) -> int:
        hay = tokenize(rec.text) | set(rec.tags)
        overlap = len(q_tokens & hay)
        # Standing instructions and the user's name apply across ordinary turns.
        if rec.kind in {"name", "instruction"}:
            return overlap + 2
        if overlap:
            return overlap + (1 if rec.kind in {"preference", "decision"} else 0)
        # Short greetings should not dump unrelated preferences.
        if not q_tokens and rec.kind in {"preference", "decision"}:
            return 0
        lowered = (query or "").lower()
        if rec.kind == "preference" and any(
            w in lowered for w in ("prefer", "preference", "like", "want")
        ):
            return 1
        return 0

    @staticmethod
    def _format_records(records: list[MemoryRecord]) -> list[str]:
        return [f"- {rec.id} [{rec.kind}] {rec.text}" for rec in records]

    @staticmethod
    def _match_unlocked(records: list[MemoryRecord], needle: str) -> list[MemoryRecord]:
        key = needle.strip().lower()
        by_id = [r for r in records if r.id.lower() == key]
        if by_id:
            return by_id
        return [r for r in records if key in r.text.lower() or key in r.id.lower()]

    def _load_unlocked(self) -> list[MemoryRecord]:
        path = self.path
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("memory store unreadable (%s): %s", path, exc)
            return []
        rows = raw.get("memories") if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            return []
        out: list[MemoryRecord] = []
        for item in rows:
            if isinstance(item, dict):
                rec = MemoryRecord.from_dict(item)
                if rec is not None and not looks_like_secret(rec.text):
                    out.append(rec)
        return out

    def _save_unlocked(self, records: list[MemoryRecord]) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": STORE_VERSION,
            "memories": [r.as_dict() for r in records],
        }
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)


def load_memory_config(config_dir: Path | None = None) -> dict[str, Any]:
    from jarvis.config import load_yaml, repo_root

    root = config_dir or (repo_root() / "config")
    data = load_yaml(root / "memory.yaml")
    return data if isinstance(data, dict) else {}


def build_memory_store(
    *,
    path: Path | None = None,
    config_dir: Path | None = None,
    config: dict[str, Any] | None = None,
) -> MemoryStore:
    cfg = config if config is not None else load_memory_config(config_dir)
    return MemoryStore(
        path=path,
        max_inject=int(cfg.get("max_inject") or DEFAULT_MAX_INJECT),
        max_memories=int(cfg.get("max_memories") or DEFAULT_MAX_MEMORIES),
        max_text=int(cfg.get("max_text") or DEFAULT_MAX_TEXT),
        enabled=bool(cfg.get("enabled", True)),
    )
