"""Ensure local Ollama is up and a VL model is available for screen vision.

Day-to-day: Jarvis starts `ollama serve` (or the Ollama app on Windows) when
127.0.0.1:11434 is down, then pulls the preferred VL model if missing — so
Ferdinand does not open Ollama separately for describe / what's-on-screen.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from jarvis.routing.vision_http import http_get_json, http_json, probe_url
from jarvis.win_subprocess import hidden_subprocess_kwargs

log = logging.getLogger(__name__)

StatusFn = Callable[[str], None]

DEFAULT_MODEL = "qwen3-vl:4b"
DEFAULT_FALLBACKS = ("qwen2.5vl:3b", "qwen2.5-vl:3b", "qwen3-vl:2b")


@dataclass(frozen=True)
class OllamaReady:
    ok: bool
    host: str
    model: str | None = None
    started: bool = False
    pulled: bool = False
    message: str = ""


def _noop_status(_text: str) -> None:
    return None


def tags_url(host: str) -> str:
    return f"{host.rstrip('/')}/api/tags"


def ollama_is_up(host: str, timeout: float = 1.5) -> bool:
    return probe_url(tags_url(host), timeout=timeout)


def list_local_models(host: str, timeout: float = 10.0) -> list[str]:
    data = http_get_json(tags_url(host), timeout=timeout)
    models = data.get("models") or []
    names: list[str] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("model") or "").strip()
        if name:
            names.append(name)
    return names


def _model_matches(available: list[str], wanted: str) -> str | None:
    """Return the installed tag that satisfies wanted (exact or close Ollama tag)."""
    wanted = wanted.strip()
    if not wanted:
        return None
    for name in available:
        if name == wanted:
            return name
    # Config "foo" matches installed "foo:latest"
    if ":" not in wanted:
        for name in available:
            if name == f"{wanted}:latest" or name.startswith(f"{wanted}:"):
                return name
        return None
    # Tag family: qwen3-vl:4b matches qwen3-vl:4b-q4_K_M style variants
    for name in available:
        if name.startswith(f"{wanted}-") or name.startswith(f"{wanted}:"):
            return name
    return None


def resolve_installed_model(
    available: list[str], preferred: str, fallbacks: list[str] | tuple[str, ...]
) -> str | None:
    for candidate in (preferred, *fallbacks):
        hit = _model_matches(available, candidate)
        if hit:
            return hit
    return None


def find_ollama_binary() -> Path | None:
    which = shutil.which("ollama")
    if which:
        return Path(which)

    candidates: list[Path] = []
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        prog = os.environ.get("ProgramFiles", r"C:\Program Files")
        prog86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        home = Path.home()
        for base in (local, prog, prog86, str(home)):
            if not base:
                continue
            candidates.append(Path(base) / "Programs" / "Ollama" / "ollama.exe")
            candidates.append(Path(base) / "Ollama" / "ollama.exe")
        candidates.append(Path(prog) / "Ollama" / "ollama.exe")
        candidates.append(Path(local) / "Programs" / "Ollama" / "Ollama.exe")
    else:
        candidates.extend(
            [
                Path("/usr/local/bin/ollama"),
                Path("/usr/bin/ollama"),
                Path.home() / ".local" / "bin" / "ollama",
            ]
        )

    for path in candidates:
        if path.is_file():
            return path
    return None


def find_ollama_app() -> Path | None:
    """Windows GUI app (starts background serve)."""
    if sys.platform != "win32":
        return None
    local = os.environ.get("LOCALAPPDATA", "")
    prog = os.environ.get("ProgramFiles", r"C:\Program Files")
    for path in (
        Path(local) / "Programs" / "Ollama" / "Ollama.exe",
        Path(prog) / "Ollama" / "Ollama.exe",
    ):
        if path.is_file():
            return path
    return None


def _popen_detached(cmd: list[str]) -> subprocess.Popen[Any]:
    kwargs: dict[str, Any] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    if sys.platform == "win32":
        # CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        kwargs.update(hidden_subprocess_kwargs(detached=True))
        kwargs["close_fds"] = True
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def start_ollama_process() -> tuple[bool, str]:
    """Launch `ollama serve` or the Ollama app. Returns (started, detail)."""
    binary = find_ollama_binary()
    if binary is not None:
        try:
            _popen_detached([str(binary), "serve"])
            return True, f"started {binary} serve"
        except OSError as exc:
            log.warning("ollama serve failed via %s: %s", binary, exc)

    app = find_ollama_app()
    if app is not None:
        try:
            _popen_detached([str(app)])
            return True, f"started Ollama app {app}"
        except OSError as exc:
            log.warning("Ollama app launch failed: %s", exc)
            return False, f"Ollama app launch failed: {exc}"

    if binary is None:
        return (
            False,
            "Ollama not found on PATH or in common install folders. "
            "Install once from https://ollama.com/download (Windows) — see docs/ollama.md.",
        )
    return False, f"could not start ollama from {binary}"


def wait_until_up(host: str, timeout_sec: float, poll_sec: float = 0.5) -> bool:
    deadline = time.monotonic() + max(0.1, timeout_sec)
    while time.monotonic() < deadline:
        if ollama_is_up(host, timeout=min(1.5, poll_sec + 0.5)):
            return True
        time.sleep(poll_sec)
    return ollama_is_up(host)


def pull_model(host: str, model: str, timeout_sec: float) -> None:
    http_json(
        f"{host.rstrip('/')}/api/pull",
        {"name": model, "stream": False},
        timeout=timeout_sec,
    )


def ensure_ollama_ready(
    host: str,
    *,
    model: str = DEFAULT_MODEL,
    fallbacks: list[str] | tuple[str, ...] | None = None,
    autostart: bool = True,
    auto_pull: bool = True,
    start_timeout_sec: float = 60.0,
    pull_timeout_sec: float = 600.0,
    on_status: StatusFn | None = None,
) -> OllamaReady:
    """
    Detect Ollama at host; optionally start it and pull a VL model.

    Prefers ``model``, then ``fallbacks`` (default qwen2.5vl:3b family / 2b).
    """
    status = on_status or _noop_status
    host = host.rstrip("/")
    fallbacks = list(fallbacks) if fallbacks is not None else list(DEFAULT_FALLBACKS)
    started = False

    if not ollama_is_up(host):
        if not autostart:
            return OllamaReady(
                ok=False,
                host=host,
                message=f"Ollama not reachable at {host} (autostart disabled)",
            )
        status("Starting Ollama…")
        ok_start, detail = start_ollama_process()
        if not ok_start:
            return OllamaReady(ok=False, host=host, message=detail)
        started = True
        if not wait_until_up(host, start_timeout_sec):
            return OllamaReady(
                ok=False,
                host=host,
                started=True,
                message=(
                    f"Started Ollama ({detail}) but {host} did not become ready "
                    f"within {start_timeout_sec:.0f}s"
                ),
            )

    try:
        available = list_local_models(host)
    except Exception as exc:
        return OllamaReady(
            ok=False,
            host=host,
            started=started,
            message=f"Could not list Ollama models: {exc}",
        )

    resolved = resolve_installed_model(available, model, fallbacks)
    pulled = False
    if resolved is None:
        if not auto_pull:
            wanted = ", ".join([model, *fallbacks])
            return OllamaReady(
                ok=False,
                host=host,
                started=started,
                message=(
                    f"No VL model installed (want {wanted}). "
                    f"Run: ollama pull {model}"
                ),
            )
        # Try preferred first, then fallbacks.
        last_err: Exception | None = None
        for candidate in (model, *fallbacks):
            status("Pulling model…")
            try:
                pull_model(host, candidate, pull_timeout_sec)
                available = list_local_models(host)
                resolved = resolve_installed_model(available, candidate, ())
                if resolved is None:
                    # Pull may register under exact name even if list lags.
                    resolved = candidate
                pulled = True
                break
            except Exception as exc:
                last_err = exc
                log.warning("ollama pull %s failed: %s", candidate, exc)
        if resolved is None:
            return OllamaReady(
                ok=False,
                host=host,
                started=started,
                message=f"Ollama model pull failed ({last_err})",
            )

    return OllamaReady(
        ok=True,
        host=host,
        model=resolved,
        started=started,
        pulled=pulled,
        message="ready",
    )
