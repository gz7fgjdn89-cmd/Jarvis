"""Main chat loop & intent router — local Qwen2.5-7B, Grok 4.7, web search, sandbox desktop."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from jarvis.config import load_yaml, repo_root
from jarvis.core.memory import (
    MemoryStore,
    build_memory_store,
    looks_like_memory_command,
)
from jarvis.core.task_progress import (
    get_task_store,
    looks_like_task_status_ask,
)
from jarvis.routing.vision_http import http_get_json, http_json, probe_url
from jarvis.tools.sandbox_route import SandboxRouteDecision, decide_sandbox_route
from jarvis.tools.web_search import (
    WebSearchTool,
    extract_search_query,
    load_web_search_config,
)

log = logging.getLogger(__name__)

Intent = Literal[
    "simple_chat",
    "complex_code",
    "deep_reasoning",
    "web_search",
    "desktop",
    "memory",
    "task_status",
    "unknown",
]
Lane = Literal["local", "grok", "sandbox", "error", "memory", "task"]

# Strong web-search phrasing (HUD MIC/text + CLI). Keyword counting alone misses
# "search up … on the web" because hints listed "search for" / "search the web".
_WEB_SEARCH_PHRASE_RE = re.compile(
    r"(?:"
    r"\bon the web\b|"
    r"\bon the internet\b|"
    r"\bsearch\s+up\b|"
    r"\bsearch\s+the\s+web\b|"
    r"\bsearch\s+for\b|"
    r"\bweb\s*search\b|"
    r"\blook\s+up\b|"
    r"\blook\s+online\b|"
    r"\bfind\s+online\b|"
    r"\bfind\s+on\s+the\s+web\b|"
    r"\bgoogle\b|"
    r"\bbing\b|"
    r"\blatest\s+news\b|"
    r"\bcurrent\s+events\b|"
    r"\bnews\s+about\b|"
    r"\bwhat(?:'s|\s+is)\s+the\s+latest\b|"
    r"\bdefinition\s+of\b"
    r")",
    re.I,
)
# "search/look/find … online" without requiring "look up" as a contiguous phrase
_WEB_SEARCH_VERB_ONLINE_RE = re.compile(
    r"\b(?:search|look|find|google|bing)\b.{0,48}\b(?:online|on\s+the\s+web|on\s+the\s+internet)\b",
    re.I,
)


@dataclass(frozen=True)
class ChatTurn:
    intent: Intent
    lane: Lane
    engine: str
    model: str
    text: str
    ok: bool
    reason: str
    search_provider: str = ""
    search_hits: list[dict[str, Any]] = field(default_factory=list)
    screenshot_path: str = ""
    novnc_url: str = ""


def load_models_config(config_dir: Path | None = None) -> dict[str, Any]:
    root = config_dir or (repo_root() / "config")
    return load_yaml(root / "models.yaml")


def load_permissions_config(config_dir: Path | None = None) -> dict[str, Any]:
    root = config_dir or (repo_root() / "config")
    return load_yaml(root / "permissions.yaml")


class BrainOrchestrator:
    """Local-first chat brain per blueprint Phase 1–2.

    - Simple chat → Ollama (:11434) or LM Studio (:1234/v1) with Qwen2.5-7B Q4_K_M
    - web_search → local SearXNG/DDG, then synthesize with local dispatcher
    - desktop → sandboxed VM see/click/type/browse (host mouse never hijacked)
    - memory commands → local MemoryStore (no LLM)
    - complex_code / deep_reasoning → Grok 4.7 API (``XAI_API_KEY``)
    - Local failure → optional Grok fallback when configured
    """

    def __init__(
        self,
        models_cfg: dict[str, Any] | None = None,
        *,
        config_dir: Path | None = None,
        web_search: WebSearchTool | None = None,
        memory: MemoryStore | None = None,
        desktop_agent: Any | None = None,
        route_ask: Any | None = None,
    ) -> None:
        self.cfg = models_cfg if models_cfg is not None else load_models_config(config_dir)
        self.dispatcher = dict(self.cfg.get("dispatcher") or {})
        self.grok_cfg = dict(self.cfg.get("grok") or {})
        self.routing = dict(self.cfg.get("routing") or {})
        self.force_grok = {
            str(x) for x in (self.routing.get("force_grok_intents") or [])
        }
        search_cfg = dict(self.cfg.get("web_search") or {})
        # Merge permissions allow flag when loading from disk.
        if models_cfg is None:
            disk = load_web_search_config(config_dir)
            for key, value in disk.items():
                search_cfg.setdefault(key, value)
        self.web_search = web_search or WebSearchTool(search_cfg, config_dir=config_dir)
        self.memory = memory if memory is not None else build_memory_store(config_dir=config_dir)
        # Lazy: sandbox Docker is only touched when a desktop turn actually runs.
        self._desktop_agent = desktop_agent
        # Injected local-router ask (tests). Live path uses Qwen2.5-7B.
        self._route_ask = route_ask
        self._route_cache: tuple[str, SandboxRouteDecision] | None = None
        self._last_sandbox_route: SandboxRouteDecision | None = None

    @staticmethod
    def looks_like_web_search(message: str) -> bool:
        """True for 'search … on the web' / 'look up … online' style asks."""
        text = (message or "").lower().strip()
        if not text:
            return False
        if text.startswith("/search") or "web_search" in text:
            return True
        if _WEB_SEARCH_PHRASE_RE.search(text):
            return True
        return _WEB_SEARCH_VERB_ONLINE_RE.search(text) is not None

    def classify_intent(self, message: str) -> Intent:
        text = message.lower().strip()
        hints = self.routing.get("intent_hints") or {}
        scores: dict[str, int] = {
            "complex_code": 0,
            "deep_reasoning": 0,
            "simple_chat": 0,
            "web_search": 0,
            "desktop": 0,
        }
        for intent, keywords in hints.items():
            if intent not in scores:
                continue
            for kw in keywords or []:
                if str(kw).lower() in text:
                    scores[intent] += 1
        # Explicit tags win
        if "complex_code" in text or text.startswith("/code"):
            return "complex_code"
        if "deep_reasoning" in text or text.startswith("/reason"):
            return "deep_reasoning"
        if text.startswith("/search") or "web_search" in text:
            return "web_search"
        if text.startswith("/desktop") or "desktop_agent" in text:
            return "desktop"
        from jarvis.core.memory import looks_like_memory_command

        if looks_like_memory_command(message):
            return "memory"
        if looks_like_task_status_ask(message):
            return "task_status"

        # Local Qwen reasons about whether this task needs the sandboxed desktop.
        # Keyword/phrase lists are not the sandbox router.
        if self.reason_sandbox(message).use_sandbox:
            return "desktop"
        # Strong web cues beat keyword ties (e.g. simple_chat "what is" vs "on the web").
        if self.looks_like_web_search(text):
            return "web_search"
        best = max(scores, key=lambda k: scores[k])
        if scores[best] == 0:
            return "simple_chat"
        # Prefer web_search when tied with simple_chat.
        if (
            scores["web_search"] > 0
            and scores["web_search"] >= scores["simple_chat"]
            and scores["web_search"] >= scores["complex_code"]
            and scores["web_search"] >= scores["deep_reasoning"]
        ):
            return "web_search"
        if best == "complex_code":
            return "complex_code"
        if best == "deep_reasoning":
            return "deep_reasoning"
        if best == "web_search":
            return "web_search"
        if best == "desktop":
            return "desktop"
        return "simple_chat"

    def chat(self, message: str, *, force_intent: Intent | None = None) -> ChatTurn:
        memory_turn = self._maybe_memory_command(message)
        if memory_turn is not None:
            return memory_turn

        status_turn = self._maybe_task_status(message)
        if status_turn is not None:
            return status_turn

        intent = force_intent or self.classify_intent(message)
        if intent == "task_status":
            turn = self._maybe_task_status(message) or ChatTurn(
                intent="task_status",
                lane="task",
                engine="task_store",
                model="local-store",
                text=get_task_store().answer_status_ask(),
                ok=True,
                reason="task status",
            )
            return turn
        if intent == "desktop":
            busy = get_task_store().snapshot()
            if busy.is_active:
                return ChatTurn(
                    intent="desktop",
                    lane="sandbox",
                    engine="task_store",
                    model="local-store",
                    text=busy.format_busy_reply(),
                    ok=True,
                    reason="task already running",
                    novnc_url=busy.novnc_url,
                )
            turn = self._chat_desktop(message)
            self._ingest_durable_facts(message)
            return turn
        if intent == "web_search":
            turn = self._chat_with_web(message)
        elif intent in self.force_grok:
            turn = self._chat_grok(
                self._with_memory_context(message),
                intent=intent,
                reason=f"intent={intent}",
            )
        else:
            local = self._chat_local(self._with_memory_context(message), intent=intent)
            if local.ok:
                turn = local
            elif self.grok_cfg.get("fallback_on_local_failure", True):
                turn = self._chat_grok(
                    self._with_memory_context(message),
                    intent=intent,
                    reason=f"local failed: {local.reason}",
                )
            else:
                turn = local

        self._ingest_durable_facts(message)
        return turn

    def _maybe_memory_command(self, message: str) -> ChatTurn | None:
        if not looks_like_memory_command(message):
            return None
        result = self.memory.handle_command(message)
        if result is None:
            return None
        return ChatTurn(
            intent="memory",
            lane="memory",
            engine="memory",
            model="local-store",
            text=result.message,
            ok=result.ok,
            reason="memory command",
        )

    def _maybe_task_status(self, message: str) -> ChatTurn | None:
        if not looks_like_task_status_ask(message):
            return None
        snap = get_task_store().snapshot()
        return ChatTurn(
            intent="task_status",
            lane="task",
            engine="task_store",
            model="local-store",
            text=snap.format_reply(),
            ok=True,
            reason="active task status" if snap.is_active else "task status",
            novnc_url=snap.novnc_url,
        )

    def _with_memory_context(self, message: str) -> str:
        if not self.memory.enabled:
            return message
        try:
            block = self.memory.format_context(message)
        except Exception as exc:
            log.warning("memory retrieve failed: %s", exc)
            return message
        if not block:
            return message
        return f"{block}\n\nUser message:\n{message}"

    def _ingest_durable_facts(self, message: str) -> None:
        if not self.memory.enabled:
            return
        try:
            self.memory.ingest_user_message(message)
        except Exception as exc:
            log.warning("memory ingest failed: %s", exc)

    def _chat_with_web(self, message: str) -> ChatTurn:
        query = extract_search_query(message)
        if message.lower().strip().startswith("/search"):
            query = extract_search_query(message[len("/search") :].lstrip(" :"))
        result = self.web_search.search(query)
        if not result.ok:
            return ChatTurn(
                intent="web_search",
                lane="error",
                engine="web_search",
                model=self._preferred_model(),
                text=result.summary,
                ok=False,
                reason=result.summary,
                search_provider=result.provider,
                search_hits=list(result.hits),
            )

        augmented = (
            f"{result.summary}\n\n"
            f"User question: {message}\n\n"
            "Answer using the live search results above. Be concise."
        )
        local = self._chat_local(self._with_memory_context(augmented), intent="web_search")
        if local.ok:
            return ChatTurn(
                intent="web_search",
                lane=local.lane,
                engine=local.engine,
                model=local.model,
                text=local.text,
                ok=True,
                reason=f"web_search via {result.provider}; {local.reason}",
                search_provider=result.provider,
                search_hits=list(result.hits),
            )

        # Search succeeded but local LLM is down — still return the raw hits.
        return ChatTurn(
            intent="web_search",
            lane="local",
            engine="web_search",
            model=self._preferred_model(),
            text=result.summary
            + f"\n\n(Local synthesis unavailable: {local.reason})",
            ok=True,
            reason=f"web_search via {result.provider}; synthesis skipped",
            search_provider=result.provider,
            search_hits=list(result.hits),
        )

    def reason_sandbox(self, message: str) -> SandboxRouteDecision:
        """Local-model decision: does this request need the sandboxed desktop?"""
        text = (message or "").strip()
        if self._route_cache and self._route_cache[0] == text:
            return self._route_cache[1]
        decision = decide_sandbox_route(text, ask_model=self._ask_router_model)
        self._route_cache = (text, decision)
        self._last_sandbox_route = decision
        return decision

    def _ask_router_model(self, prompt: str) -> str:
        if self._route_ask is not None:
            return str(self._route_ask(prompt) or "")
        if not self._local_dispatcher_reachable():
            return ""
        turn = self._chat_local(prompt, intent="simple_chat")
        return turn.text if turn.ok else ""

    def _local_dispatcher_reachable(self) -> bool:
        ollama = dict(self.dispatcher.get("ollama") or {})
        ollama_host = str(ollama.get("host") or "http://127.0.0.1:11434").rstrip("/")
        tags = str(ollama.get("tags_path") or "/api/tags")
        if probe_url(f"{ollama_host}{tags}", timeout=0.4):
            return True
        lm = dict(self.dispatcher.get("lmstudio") or {})
        lm_host = str(lm.get("host") or "http://127.0.0.1:1234/v1").rstrip("/")
        models_path = str(lm.get("models_path") or "/models")
        return probe_url(f"{lm_host}{models_path}", timeout=0.4)

    def _desktop(self) -> Any:
        if self._desktop_agent is None:
            from jarvis.tools.desktop_agent import DesktopAgent

            def _chat(prompt: str) -> str:
                turn = self._chat_local(prompt, intent="desktop")
                return turn.text if turn.ok else ""

            self._desktop_agent = DesktopAgent(chat=_chat)
        return self._desktop_agent

    def _chat_desktop(self, message: str) -> ChatTurn:
        agent = self._desktop()
        decision = self._last_sandbox_route or self.reason_sandbox(message)
        run = getattr(agent, "run")
        try:
            result = run(message, goal=bool(decision.goal) if decision.use_sandbox else None)
        except TypeError:
            result = run(message)
        reason = result.reason
        if decision.reason:
            reason = f"{result.reason}; route={decision.source}: {decision.reason}"
        return ChatTurn(
            intent="desktop",
            lane="sandbox",
            engine="sandbox_vm",
            model="vm_controller",
            text=result.text,
            ok=result.ok,
            reason=reason,
            screenshot_path=result.screenshot_path,
            novnc_url=result.novnc_url,
        )

    # --- local engines -----------------------------------------------------

    def _preferred_model(self) -> str:
        return str(self.dispatcher.get("model") or "qwen2.5:7b")

    def _model_aliases(self) -> list[str]:
        aliases = self.dispatcher.get("model_aliases") or [self._preferred_model()]
        return [str(a) for a in aliases]

    def _resolve_installed_model(self, available: list[str]) -> str | None:
        aliases = self._model_aliases()
        lower_map = {name.lower(): name for name in available}
        for alias in aliases:
            key = alias.lower()
            if key in lower_map:
                return lower_map[key]
            # prefix match: qwen2.5:7b ↔ qwen2.5:7b-instruct-q4_K_M
            for name in available:
                n = name.lower()
                if n.startswith(key) or key.startswith(n.split(":")[0] + ":"):
                    if key.split(":")[0] in n and "7b" in n.replace("-", ""):
                        return name
        for name in available:
            n = name.lower().replace("-", "").replace("_", "")
            if "qwen2.5" in n.replace(".", "") or "qwen25" in n:
                if "7b" in n:
                    return name
        return None

    def _chat_local(self, message: str, *, intent: Intent) -> ChatTurn:
        preferred = str(self.dispatcher.get("preferred_engine") or "ollama").lower()
        engines = ["ollama", "lmstudio"] if preferred == "ollama" else ["lmstudio", "ollama"]
        errors: list[str] = []
        for engine in engines:
            try:
                if engine == "ollama":
                    return self._chat_ollama(message, intent=intent)
                return self._chat_lmstudio(message, intent=intent)
            except Exception as exc:
                log.warning("%s chat failed: %s", engine, exc)
                errors.append(f"{engine}: {exc}")
        return ChatTurn(
            intent=intent,
            lane="error",
            engine="none",
            model=self._preferred_model(),
            text=(
                "Local inference unavailable. "
                "Start Ollama (Vulkan) or LM Studio on this PC, then re-run. "
                + "; ".join(errors)
            ),
            ok=False,
            reason="; ".join(errors) or "no local engine",
        )

    def _chat_ollama(self, message: str, *, intent: Intent) -> ChatTurn:
        ollama = dict(self.dispatcher.get("ollama") or {})
        host = str(ollama.get("host") or "http://127.0.0.1:11434").rstrip("/")
        timeout = float(self.dispatcher.get("timeout_sec") or 120)
        tags = http_get_json(f"{host}{ollama.get('tags_path') or '/api/tags'}", timeout=min(timeout, 15))
        models = []
        for item in tags.get("models") or []:
            if isinstance(item, dict):
                name = str(item.get("name") or item.get("model") or "").strip()
                if name:
                    models.append(name)
        model = self._resolve_installed_model(models) or self._preferred_model()
        payload = {
            "model": model,
            "stream": False,
            "messages": [{"role": "user", "content": message}],
            "options": {"num_predict": int(self.dispatcher.get("max_tokens") or 1024)},
        }
        data = http_json(
            f"{host}{ollama.get('chat_path') or '/api/chat'}",
            payload,
            timeout=timeout,
        )
        msg = data.get("message") or {}
        text = str(msg.get("content") or "").strip()
        if not text:
            raise RuntimeError("Ollama returned empty content")
        return ChatTurn(
            intent=intent,
            lane="local",
            engine="ollama",
            model=model,
            text=text,
            ok=True,
            reason="local ollama",
        )

    def _chat_lmstudio(self, message: str, *, intent: Intent) -> ChatTurn:
        lm = dict(self.dispatcher.get("lmstudio") or {})
        host = str(lm.get("host") or "http://127.0.0.1:1234/v1").rstrip("/")
        timeout = float(self.dispatcher.get("timeout_sec") or 120)
        listed = http_get_json(f"{host}{lm.get('models_path') or '/models'}", timeout=min(timeout, 15))
        models: list[str] = []
        for item in listed.get("data") or []:
            if isinstance(item, dict):
                mid = str(item.get("id") or "").strip()
                if mid:
                    models.append(mid)
        model = self._resolve_installed_model(models) or (models[0] if models else self._preferred_model())
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": message}],
            "max_tokens": int(self.dispatcher.get("max_tokens") or 1024),
        }
        data = http_json(
            f"{host}{lm.get('chat_path') or '/chat/completions'}",
            payload,
            timeout=timeout,
        )
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("LM Studio returned no choices")
        message_obj = choices[0].get("message") or {}
        text = str(message_obj.get("content") or "").strip()
        if not text:
            raise RuntimeError("LM Studio returned empty content")
        return ChatTurn(
            intent=intent,
            lane="local",
            engine="lmstudio",
            model=model,
            text=text,
            ok=True,
            reason="local lmstudio",
        )

    # --- Grok outsource ----------------------------------------------------

    def _chat_grok(self, message: str, *, intent: Intent, reason: str) -> ChatTurn:
        model = str(self.grok_cfg.get("model") or "grok-4.7")
        key = os.environ.get("XAI_API_KEY") or ""
        if not key:
            return ChatTurn(
                intent=intent,
                lane="grok",
                engine="grok",
                model=model,
                text=(
                    "Grok 4.7 outsource selected "
                    f"(intent={intent}, reason={reason}) but XAI_API_KEY is not set. "
                    "Set the env var on this machine — do not paste keys into chat. "
                    "Premium Grok chat subscription is not an API key."
                ),
                ok=False,
                reason="missing XAI_API_KEY",
            )
        if not self.grok_cfg.get("enabled", True):
            return ChatTurn(
                intent=intent,
                lane="grok",
                engine="grok",
                model=model,
                text="Grok outsource is disabled in config/models.yaml",
                ok=False,
                reason="grok disabled",
            )
        api_base = str(self.grok_cfg.get("api_base") or "https://api.x.ai/v1").rstrip("/")
        path = str(self.grok_cfg.get("chat_path") or "/chat/completions")
        timeout = float(self.grok_cfg.get("timeout_sec") or 120)
        payload = {
            "model": model,
            "max_tokens": int(self.grok_cfg.get("max_tokens") or 2048),
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are Jarvis's heavy consultant (Grok). "
                        f"User intent classified as {intent}."
                    ),
                },
                {"role": "user", "content": message},
            ],
        }
        try:
            data = http_json(
                f"{api_base}{path}",
                payload,
                headers={"Authorization": f"Bearer {key}"},
                timeout=timeout,
            )
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("xAI returned no choices")
            text = str((choices[0].get("message") or {}).get("content") or "").strip()
            if not text:
                raise RuntimeError("xAI returned empty content")
            return ChatTurn(
                intent=intent,
                lane="grok",
                engine="grok",
                model=model,
                text=text,
                ok=True,
                reason=reason,
            )
        except Exception as exc:
            log.warning("Grok chat failed: %s", exc)
            return ChatTurn(
                intent=intent,
                lane="error",
                engine="grok",
                model=model,
                text=f"Grok 4.7 call failed: {exc}",
                ok=False,
                reason=str(exc),
            )
