"""Sandbox VM screen/mouse controller — Phase 3.

Talks to the Docker + Xvfb desktop in ``sandbox_vm/`` via ``docker`` /
``docker compose``. All click/type/screenshot actions target the *virtual*
display inside the container. The host Windows desktop is never hijacked.
"""

from __future__ import annotations

import html
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from jarvis.config import load_yaml, repo_root
from jarvis.win_subprocess import hidden_subprocess_kwargs

log = logging.getLogger(__name__)

_DEFAULT_CONTAINER = "jarvis-sandbox"
_DEFAULT_DISPLAY = ":99"
_DEFAULT_NOVNC = "http://127.0.0.1:6080"
_DEFAULT_COMPOSE_DIR = "sandbox_vm"
_DEFAULT_RESOLUTION = (1280, 720)

# urllib inside the sandbox must look like Chromium. A bot UA gets a DDG challenge
# or the JavaScript results shell, which has no outbound result hrefs.
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
_DDG_JS_HOSTS = frozenset({"duckduckgo.com", "www.duckduckgo.com"})
_SKIP_RESULT_HOST_PARTS = (
    "duckduckgo.com",
    "duck.com",
    "google.com",
    "gstatic.com",
)
# Hide Chrome's restore/crash bubble. Extra flags pass through the sandbox wrapper.
_CHROME_BROWSE_FLAGS = (
    "--disable-session-crashed-bubble "
    "--hide-crash-restore-bubble "
    "--no-first-run "
    "--no-default-browser-check"
)
_DISMISS_DIALOG_NAMES = (
    "Restore pages",
    "Restore Pages",
    "didn't shut down",
    "did not shut down",
    "Aw, Snap",
    "He's Dead",
    "session crashed",
    "Chrome crash",
)


@dataclass(frozen=True)
class VmActionResult:
    ok: bool
    message: str
    path: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": self.ok, "message": self.message}
        if self.path is not None:
            out["path"] = self.path
        if self.meta:
            out["meta"] = dict(self.meta)
        return out


def load_sandbox_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Merge ``config/permissions.yaml`` sandbox_vm block with defaults."""
    root = config_dir or (repo_root() / "config")
    perms = load_yaml(root / "permissions.yaml")
    raw = perms.get("sandbox_vm") if isinstance(perms, dict) else None
    cfg: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    cfg.setdefault("hijack_host_desktop", False)
    cfg.setdefault("novnc_url", _DEFAULT_NOVNC)
    cfg.setdefault("display", _DEFAULT_DISPLAY)
    cfg.setdefault("container_name", _DEFAULT_CONTAINER)
    cfg.setdefault("compose_dir", _DEFAULT_COMPOSE_DIR)
    cfg.setdefault("compose_file", "docker-compose.yml")
    cfg.setdefault("width", _DEFAULT_RESOLUTION[0])
    cfg.setdefault("height", _DEFAULT_RESOLUTION[1])
    cfg.setdefault("screenshot_dir", "out/sandbox")
    return cfg


RunFn = Callable[[Sequence[str], float | None], subprocess.CompletedProcess[str]]


def _default_run(
    argv: Sequence[str],
    timeout: float | None = 60.0,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        **hidden_subprocess_kwargs(),
    )


class VmController:
    """Connects to Docker/VM virtual display. Host desktop must stay untouched."""

    name = "vm_controller"

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        *,
        repo: Path | None = None,
        runner: RunFn | None = None,
        which: Callable[[str], str | None] | None = None,
        start_settle_sec: float = 1.0,
    ) -> None:
        self._cfg = dict(config) if config is not None else load_sandbox_config()
        if self._cfg.get("hijack_host_desktop") is True:
            raise ValueError(
                "sandbox_vm.hijack_host_desktop must stay false — "
                "GUI automation belongs in the VM only"
            )
        self._repo = (repo or repo_root()).resolve()
        self._run = runner or _default_run
        self._which = which or shutil.which
        self._start_settle_sec = max(0.0, float(start_settle_sec))
        self.container = str(self._cfg.get("container_name") or _DEFAULT_CONTAINER)
        self.display = str(self._cfg.get("display") or _DEFAULT_DISPLAY)
        self.novnc_url = str(self._cfg.get("novnc_url") or _DEFAULT_NOVNC).rstrip("/")
        compose_rel = str(self._cfg.get("compose_dir") or _DEFAULT_COMPOSE_DIR)
        compose_path = Path(compose_rel)
        self.compose_dir = (
            compose_path.resolve()
            if compose_path.is_absolute()
            else (self._repo / compose_path).resolve()
        )
        self.compose_file = str(self._cfg.get("compose_file") or "docker-compose.yml")
        self.width = int(self._cfg.get("width") or _DEFAULT_RESOLUTION[0])
        self.height = int(self._cfg.get("height") or _DEFAULT_RESOLUTION[1])
        shot_rel = str(self._cfg.get("screenshot_dir") or "out/sandbox")
        shot_path = Path(shot_rel)
        self.screenshot_dir = (
            shot_path.resolve()
            if shot_path.is_absolute()
            else (self._repo / shot_path).resolve()
        )

    # ------------------------------------------------------------------ docker

    def _docker_bin(self) -> str | None:
        return self._which("docker")

    def _compose_argv(self, *args: str) -> list[str] | None:
        docker = self._docker_bin()
        if not docker:
            return None
        compose_path = self.compose_dir / self.compose_file
        return [
            docker,
            "compose",
            "-f",
            str(compose_path),
            "--project-directory",
            str(self.compose_dir),
            *args,
        ]

    def _exec_argv(self, *inner: str) -> list[str] | None:
        docker = self._docker_bin()
        if not docker:
            return None
        return [docker, "exec", self.container, *inner]

    def _run_checked(
        self,
        argv: Sequence[str],
        *,
        timeout: float | None = 120.0,
        action: str,
    ) -> VmActionResult | subprocess.CompletedProcess[str]:
        try:
            proc = self._run(argv, timeout)
        except FileNotFoundError:
            return VmActionResult(
                ok=False,
                message=f"{action}: docker not found on PATH "
                "(install Docker Desktop + WSL2 on Windows)",
            )
        except subprocess.TimeoutExpired:
            return VmActionResult(ok=False, message=f"{action}: timed out")
        except OSError as exc:
            return VmActionResult(ok=False, message=f"{action}: {exc}")
        return proc

    # ------------------------------------------------------------------ public

    def start(self, *, build: bool = True) -> VmActionResult:
        """Start (and optionally build) the sandbox compose service."""
        if not self.compose_dir.is_dir():
            return VmActionResult(
                ok=False,
                message=f"sandbox compose dir missing: {self.compose_dir}",
            )
        args = ["up", "-d"]
        if build:
            args.append("--build")
        argv = self._compose_argv(*args)
        if argv is None:
            return VmActionResult(
                ok=False,
                message="docker not found on PATH — install Docker Desktop (WSL2)",
            )
        result = self._run_checked(argv, timeout=600.0, action="sandbox start")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox start failed (exit {result.returncode}): {err[:500]}",
            )
        # Brief settle so Xvfb/noVNC can come up before status probes.
        if self._start_settle_sec:
            time.sleep(self._start_settle_sec)
        status = self.status()
        url = f"{self.novnc_url}/vnc.html"
        if status.ok:
            return VmActionResult(
                ok=True,
                message=f"sandbox running — watch at {url}",
                meta={"novnc_url": url, **status.meta},
            )
        return VmActionResult(
            ok=True,
            message=(
                f"sandbox container started; display still warming up. "
                f"Open {url} in ~20s. Detail: {status.message}"
            ),
            meta={"novnc_url": url, "warming_up": True},
        )

    def stop(self) -> VmActionResult:
        argv = self._compose_argv("down")
        if argv is None:
            return VmActionResult(
                ok=False,
                message="docker not found on PATH — install Docker Desktop (WSL2)",
            )
        result = self._run_checked(argv, timeout=120.0, action="sandbox stop")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox stop failed (exit {result.returncode}): {err[:500]}",
            )
        return VmActionResult(ok=True, message="sandbox stopped")

    def status(self) -> VmActionResult:
        """Report whether the container (and ideally DISPLAY) is up."""
        docker = self._docker_bin()
        if not docker:
            return VmActionResult(
                ok=False,
                message="docker not found on PATH — install Docker Desktop (WSL2)",
                meta={"docker": False, "running": False},
            )
        inspect = self._run_checked(
            [
                docker,
                "inspect",
                "-f",
                "{{.State.Running}}",
                self.container,
            ],
            timeout=30.0,
            action="sandbox status",
        )
        if isinstance(inspect, VmActionResult):
            return inspect
        running = inspect.returncode == 0 and inspect.stdout.strip().lower() == "true"
        meta: dict[str, Any] = {
            "docker": True,
            "running": running,
            "container": self.container,
            "display": self.display,
            "novnc_url": f"{self.novnc_url}/vnc.html",
            "hijack_host_desktop": False,
        }
        if not running:
            detail = (inspect.stderr or inspect.stdout or "").strip()
            msg = "sandbox container is not running — try: jarvis sandbox start"
            if detail and "No such object" not in detail:
                msg = f"{msg} ({detail[:200]})"
            return VmActionResult(ok=False, message=msg, meta=meta)

        # Probe virtual display (best-effort).
        display_ok = False
        probe = self._run_checked(
            [
                docker,
                "exec",
                self.container,
                "xdpyinfo",
                "-display",
                self.display,
            ],
            timeout=15.0,
            action="sandbox display probe",
        )
        if isinstance(probe, subprocess.CompletedProcess):
            display_ok = probe.returncode == 0
        meta["display_up"] = display_ok
        if display_ok:
            return VmActionResult(
                ok=True,
                message=(
                    f"sandbox ready on {self.display} — "
                    f"watch {self.novnc_url}/vnc.html"
                ),
                meta=meta,
            )
        return VmActionResult(
            ok=True,
            message=(
                f"sandbox container running; display {self.display} not ready yet — "
                f"watch {self.novnc_url}/vnc.html"
            ),
            meta=meta,
        )

    def screenshot(self, dest: Path | str | None = None) -> VmActionResult:
        """Capture the virtual display and copy the PNG to the host."""
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(
                ok=False,
                message=status.message or "sandbox not running",
                meta=dict(status.meta),
            )
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        if dest is None:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            host_path = self.screenshot_dir / f"sandbox-{stamp}.png"
        else:
            host_path = Path(dest)
            if not host_path.is_absolute():
                host_path = self.screenshot_dir / host_path
            host_path.parent.mkdir(parents=True, exist_ok=True)

        remote = f"/tmp/jarvis-shot-{os.getpid()}.png"
        # Prefer scrot; fall back to ImageMagick import.
        shot_cmd = (
            f"DISPLAY={self.display} scrot -o {remote} "
            f"|| DISPLAY={self.display} import -window root {remote}"
        )
        argv = self._exec_argv("bash", "-lc", shot_cmd)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=60.0, action="sandbox screenshot")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox screenshot failed: {err[:500]}",
                meta=dict(status.meta),
            )

        docker = self._docker_bin()
        assert docker is not None
        cp = self._run_checked(
            [docker, "cp", f"{self.container}:{remote}", str(host_path)],
            timeout=60.0,
            action="sandbox screenshot copy",
        )
        # Best-effort cleanup inside the container.
        cleanup = self._exec_argv("rm", "-f", remote)
        if cleanup is not None:
            try:
                self._run(cleanup, 15.0)
            except Exception:  # noqa: BLE001 — cleanup must not mask success
                pass

        if isinstance(cp, VmActionResult):
            return cp
        if cp.returncode != 0:
            err = (cp.stderr or cp.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox screenshot copy failed: {err[:500]}",
            )
        return VmActionResult(
            ok=True,
            message=f"sandbox screenshot → {host_path}",
            path=str(host_path),
            meta={"display": self.display, "hijack_host_desktop": False},
        )

    def click(self, x: int, y: int, *, button: int = 1) -> VmActionResult:
        """Click inside the virtual display (xdotool). Never touches the host."""
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing click: hijack_host_desktop is enabled (must be false)",
            )
        try:
            xi, yi = int(x), int(y)
        except (TypeError, ValueError):
            return VmActionResult(ok=False, message=f"invalid click coords: {x!r}, {y!r}")
        if xi < 0 or yi < 0 or xi > self.width * 2 or yi > self.height * 2:
            return VmActionResult(
                ok=False,
                message=f"click ({xi}, {yi}) outside soft bounds "
                f"(0..{self.width * 2}, 0..{self.height * 2})",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)

        cmd = (
            f"DISPLAY={self.display} xdotool mousemove --sync {xi} {yi} "
            f"click {int(button)}"
        )
        argv = self._exec_argv("bash", "-lc", cmd)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox click")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox click failed: {err[:500]}",
            )
        return VmActionResult(
            ok=True,
            message=f"sandbox click ({xi}, {yi}) on {self.display}",
            meta={"x": xi, "y": yi, "hijack_host_desktop": False},
        )

    def type_text(self, text: str, *, delay_ms: int = 12) -> VmActionResult:
        """Type into the focused VM window via xdotool. Host keyboard untouched."""
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing type: hijack_host_desktop is enabled (must be false)",
            )
        raw = text if text is not None else ""
        if raw == "":
            return VmActionResult(ok=False, message="sandbox type_text: empty string")
        if len(raw) > 4000:
            return VmActionResult(
                ok=False,
                message="sandbox type_text: text too long (max 4000 chars)",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)

        # docker exec -e avoids shell-quoting the typed text on the host.
        docker = self._docker_bin()
        if not docker:
            return VmActionResult(ok=False, message="docker not found on PATH")
        exec_argv = [
            docker,
            "exec",
            "-e",
            f"JARVIS_TYPE_TEXT={raw}",
            self.container,
            "bash",
            "-lc",
            f'DISPLAY={self.display} xdotool type --delay {int(delay_ms)} -- "$JARVIS_TYPE_TEXT"',
        ]
        result = self._run_checked(exec_argv, timeout=120.0, action="sandbox type")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox type failed: {err[:500]}",
            )
        preview = raw if len(raw) <= 80 else raw[:77] + "..."
        return VmActionResult(
            ok=True,
            message=f"sandbox typed {preview!r} on {self.display}",
            meta={"chars": len(raw), "hijack_host_desktop": False},
        )

    def open_browser(self, url: str = "about:blank") -> VmActionResult:
        """Launch Chromium inside the VM (does not open a host browser)."""
        safe = (url or "about:blank").strip()
        if not re.match(r"^(https?://|about:)", safe, re.I):
            return VmActionResult(
                ok=False,
                message="open_browser: only http(s) or about: URLs allowed",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)
        self.dismiss_browser_dialogs()
        cmd = (
            f"DISPLAY={self.display} nohup chromium {_CHROME_BROWSE_FLAGS} "
            f"{shlex_quote(safe)} >/tmp/chrome.log 2>&1 &"
        )
        argv = self._exec_argv("bash", "-lc", cmd)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox open_browser")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(ok=False, message=f"open_browser failed: {err[:500]}")
        return VmActionResult(
            ok=True,
            message=f"sandbox opened browser → {safe}",
            meta={"url": safe, "hijack_host_desktop": False},
        )

    def dismiss_browser_dialogs(self) -> VmActionResult:
        """Close Chrome restore/crash dialogs on the virtual display.

        Uses xdotool inside the sandbox. Never restores the previous session
        (that would reopen a challenged search page) and never touches the
        Windows mouse.
        """
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing dismiss: hijack_host_desktop is enabled (must be false)",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)
        names = " ".join(shlex_quote(name) for name in _DISMISS_DIALOG_NAMES)
        script = (
            f"export DISPLAY={shlex_quote(self.display)}; "
            "dismiss_window() { "
            "  wid=\"$1\"; "
            "  [ -n \"$wid\" ] || return 0; "
            "  xdotool windowactivate --sync \"$wid\" >/dev/null 2>&1 || true; "
            "  xdotool key --window \"$wid\" Escape >/dev/null 2>&1 || true; "
            "  xdotool windowclose \"$wid\" >/dev/null 2>&1 || true; "
            "}; "
            f"for pat in {names}; do "
            "  xdotool search --onlyvisible --name \"$pat\" 2>/dev/null | "
            "  while read -r wid; do dismiss_window \"$wid\"; done; "
            "done; "
            "wid=$(xdotool search --onlyvisible --class 'Google-chrome' 2>/dev/null | tail -n 1); "
            "if [ -z \"$wid\" ]; then wid=$(xdotool search --onlyvisible --class 'Chromium' 2>/dev/null | tail -n 1); fi; "
            "if [ -n \"$wid\" ]; then "
            "  xdotool windowactivate --sync \"$wid\" >/dev/null 2>&1 || true; "
            "  xdotool key --window \"$wid\" Escape >/dev/null 2>&1 || true; "
            "fi; "
            "exit 0"
        )
        argv = self._exec_argv("bash", "-lc", script)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox dismiss_browser_dialogs")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            log.info("sandbox dismiss_browser_dialogs: %s", err[:300])
        return VmActionResult(
            ok=True,
            message="sandbox dismissed Chrome restore/crash dialogs",
            meta={"hijack_host_desktop": False},
        )

    def focus_browser(self) -> VmActionResult:
        """Raise the sandbox Chromium window. Host mouse is never used."""
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing focus: hijack_host_desktop is enabled (must be false)",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)
        script = (
            f"export DISPLAY={shlex_quote(self.display)}; "
            "wid=$(xdotool search --onlyvisible --class 'Google-chrome' 2>/dev/null | tail -n 1); "
            "if [ -z \"$wid\" ]; then wid=$(xdotool search --onlyvisible --class 'Chromium' 2>/dev/null | tail -n 1); fi; "
            "if [ -z \"$wid\" ]; then wid=$(xdotool search --onlyvisible --name 'Chrome' 2>/dev/null | tail -n 1); fi; "
            "if [ -z \"$wid\" ]; then echo 'no browser window' >&2; exit 2; fi; "
            "xdotool windowactivate --sync \"$wid\" windowfocus --sync \"$wid\""
        )
        argv = self._exec_argv("bash", "-lc", script)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox focus_browser")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox focus_browser failed: {err[:500]}",
            )
        return VmActionResult(
            ok=True,
            message=f"sandbox focused browser on {self.display}",
            meta={"hijack_host_desktop": False},
        )

    def navigate(self, url: str) -> VmActionResult:
        """Open ``url`` in the existing sandbox Chromium via keyboard.

        Uses xdotool Ctrl+L, type, Return on the virtual display. Does not
        spawn a second Chrome and never touches the Windows mouse.
        """
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing navigate: hijack_host_desktop is enabled (must be false)",
            )
        safe = unwrap_result_href(url or "")
        if not re.match(r"^https?://", safe, re.I):
            return VmActionResult(
                ok=False,
                message="navigate: only http(s) URLs allowed",
            )
        self.dismiss_browser_dialogs()
        focused = self.focus_browser()
        if not focused.ok:
            launched = self.open_browser(safe)
            if launched.ok:
                return VmActionResult(
                    ok=True,
                    message=f"sandbox opened browser → {safe}",
                    meta={"url": safe, "hijack_host_desktop": False, "via": "open_browser"},
                )
            return focused
        keyed = self.press_key("ctrl+l")
        if not keyed.ok:
            return keyed
        typed = self.type_text(safe)
        if not typed.ok:
            return typed
        entered = self.press_key("Return")
        if not entered.ok:
            return entered
        return VmActionResult(
            ok=True,
            message=f"sandbox navigated → {safe}",
            meta={"url": safe, "hijack_host_desktop": False, "via": "keyboard"},
        )

    def fetch_page_text(
        self,
        url: str,
        *,
        max_chars: int = 3500,
        max_links: int = 8,
    ) -> VmActionResult:
        """Read a page from *inside* the sandbox container (not the host browser).

        Used by the goal loop so a text-only 7B can still read sites when the
        local VLM cannot share the 8 GB GPU with Qwen2.5-7B.
        """
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message or "sandbox not running")
        safe = (url or "").strip()
        if not re.match(r"^https?://", safe, re.I):
            return VmActionResult(
                ok=False,
                message="fetch_page_text: only http(s) URLs allowed",
            )
        if is_search_engine_url(safe):
            return VmActionResult(
                ok=False,
                message=(
                    "skipped search-engine page; sandbox research uses "
                    "web_search hits instead of a challenged results URL"
                ),
                meta={"url": safe, "hijack_host_desktop": False, "skipped_search_page": True},
            )
        fetch_url = readable_fetch_url(safe)
        # Do not fall back onto a DuckDuckGo HTML/lite challenge page.
        fallback = ""
        limit = max(200, min(int(max_chars), 8000))
        link_n = max(0, min(int(max_links), 20))
        # Inline script: sandbox image already has python3. No host network fetch.
        argv = self._exec_argv(
            "python3",
            "-c",
            _FETCH_PAGE_SCRIPT,
            fetch_url,
            str(limit),
            str(link_n),
            fallback,
            _BROWSER_UA,
        )
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox fetch_page_text")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(
                ok=False,
                message=f"sandbox page read failed: {err[:500]}",
            )
        body = (result.stdout or "").strip()
        links: list[str] = []
        text = body
        if "TEXT:" in body:
            head, _, tail = body.partition("TEXT:")
            text = tail.strip()
            if "LINKS:" in head:
                for line in head.split("LINKS:", 1)[1].splitlines():
                    href = unwrap_result_href(line.strip())
                    if href.startswith("http") and href not in links:
                        links.append(href)
        preview = text if len(text) <= 80 else text[:77] + "..."
        return VmActionResult(
            ok=True,
            message=f"sandbox read {safe}: {preview!r}",
            meta={
                "url": safe,
                "fetch_url": fetch_url,
                "text": text[:limit],
                "links": links,
                "hijack_host_desktop": False,
            },
        )

    def press_key(self, key: str) -> VmActionResult:
        """Send one allowlisted key (or chord) via xdotool. Host keyboard untouched."""
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing key: hijack_host_desktop is enabled (must be false)",
            )
        mapped = _normalize_key(key)
        if mapped is None:
            return VmActionResult(
                ok=False,
                message=f"sandbox press_key: key not allowlisted: {key!r}",
            )
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)
        cmd = f"DISPLAY={self.display} xdotool key -- {shlex_quote(mapped)}"
        argv = self._exec_argv("bash", "-lc", cmd)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox press_key")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(ok=False, message=f"sandbox press_key failed: {err[:500]}")
        return VmActionResult(
            ok=True,
            message=f"sandbox key {mapped} on {self.display}",
            meta={"key": mapped, "hijack_host_desktop": False},
        )

    def scroll(self, direction: str = "down", *, clicks: int = 3) -> VmActionResult:
        """Scroll the virtual display (xdotool buttons 4/5). Host mouse untouched."""
        if self._cfg.get("hijack_host_desktop") is True:
            return VmActionResult(
                ok=False,
                message="refusing scroll: hijack_host_desktop is enabled (must be false)",
            )
        direc = (direction or "down").strip().lower()
        button = {"down": 5, "up": 4, "left": 6, "right": 7}.get(direc)
        if button is None:
            return VmActionResult(ok=False, message=f"sandbox scroll: bad direction {direction!r}")
        n = max(1, min(int(clicks), 20))
        status = self.status()
        if not status.meta.get("running"):
            return VmActionResult(ok=False, message=status.message)
        cmd = f"DISPLAY={self.display} xdotool click --repeat {n} {button}"
        argv = self._exec_argv("bash", "-lc", cmd)
        if argv is None:
            return VmActionResult(ok=False, message="docker not found on PATH")
        result = self._run_checked(argv, timeout=30.0, action="sandbox scroll")
        if isinstance(result, VmActionResult):
            return result
        if result.returncode != 0:
            err = (result.stderr or result.stdout or "").strip()
            return VmActionResult(ok=False, message=f"sandbox scroll failed: {err[:500]}")
        return VmActionResult(
            ok=True,
            message=f"sandbox scroll {direc} x{n} on {self.display}",
            meta={"direction": direc, "clicks": n, "hijack_host_desktop": False},
        )

    def ensure_ready(
        self,
        *,
        auto_start: bool = True,
        wait_sec: float = 20.0,
    ) -> VmActionResult:
        """Return ready status, or auto-start when the container is down.

        Never falls back to the host desktop. If Docker is missing, ``ok`` is
        False and the message tells the user how to start the sandbox.
        """
        status = self.status()
        if status.meta.get("running"):
            return status
        if not auto_start:
            return VmActionResult(
                ok=False,
                message=status.message or "sandbox is not running",
                meta=dict(status.meta),
            )
        if status.meta.get("docker") is False:
            return VmActionResult(
                ok=False,
                message=status.message
                or "docker not found on PATH — install Docker Desktop (WSL2)",
                meta=dict(status.meta),
            )
        # Prefer a fast up when the image already exists; build only if needed.
        started = self.start(build=False)
        if not started.ok:
            started = self.start(build=True)
        if not started.ok:
            return started
        deadline = time.monotonic() + max(0.0, float(wait_sec))
        last = self.status()
        while time.monotonic() < deadline:
            if last.meta.get("running") and last.meta.get("display_up", True):
                return last
            time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))
            last = self.status()
        if last.meta.get("running"):
            return last
        return VmActionResult(
            ok=False,
            message=last.message or started.message,
            meta=dict(last.meta or started.meta),
        )


_KEY_ALIASES = {
    "enter": "Return",
    "return": "Return",
    "tab": "Tab",
    "escape": "Escape",
    "esc": "Escape",
    "backspace": "BackSpace",
    "delete": "Delete",
    "space": "space",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "ctrl+l": "ctrl+l",
    "ctrl+a": "ctrl+a",
    "ctrl+c": "ctrl+c",
    "ctrl+v": "ctrl+v",
    "ctrl+t": "ctrl+t",
    "ctrl+w": "ctrl+w",
    "alt+left": "alt+Left",
}


def _normalize_key(key: str) -> str | None:
    raw = (key or "").strip()
    if not raw or len(raw) > 24:
        return None
    mapped = _KEY_ALIASES.get(raw.lower())
    if mapped:
        return mapped
    # Single printable character keys (xdotool names them as-is when safe).
    if len(raw) == 1 and raw.isalnum():
        return raw
    return None


def shlex_quote(value: str) -> str:
    """Minimal single-quote for embedding in bash -lc (stdlib shlex.quote)."""
    import shlex

    return shlex.quote(value)


def unwrap_result_href(href: str) -> str:
    """Turn a DuckDuckGo redirect or protocol-relative href into a destination URL."""
    raw = html.unescape((href or "").strip())
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    if "uddg=" in raw:
        parsed = urllib.parse.urlparse(raw if "://" in raw else "https:" + raw)
        qs = urllib.parse.parse_qs(parsed.query)
        dest = (qs.get("uddg") or [""])[0]
        if dest:
            return urllib.parse.unquote(dest)
    return raw


def readable_fetch_url(url: str) -> str:
    """Map a JS DuckDuckGo results URL to the HTML results page urllib can parse."""
    raw = (url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host in _DDG_JS_HOSTS:
        query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
        if query:
            return "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    return raw


def ddg_lite_fallback_url(url: str) -> str:
    """Lite DDG results URL used when the HTML endpoint challenges the sandbox."""
    raw = (url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    host = (parsed.netloc or "").lower()
    query = urllib.parse.parse_qs(parsed.query).get("q", [""])[0].strip()
    if not query:
        return ""
    if "duckduckgo.com" in host:
        return "https://lite.duckduckgo.com/lite/?" + urllib.parse.urlencode({"q": query})
    return ""


def is_search_engine_url(url: str) -> bool:
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return any(part in host for part in _SKIP_RESULT_HOST_PARTS)


def search_results_url(query: str) -> str:
    """Legacy HTML DuckDuckGo URL. Sandbox research must not browse this page."""
    q = (query or "").strip()
    return "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": q})


_FETCH_PAGE_SCRIPT = r"""
import html, re, sys, urllib.parse, urllib.request

url, limit, nlinks, fallback, ua = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]

def fetch(target):
    req = urllib.request.Request(
        target,
        headers={
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    return urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "replace")

def challenged(raw):
    lower = raw.lower()
    return "bots use duckduckgo too" in lower or "anomaly-modal" in lower

def unwrap(href):
    href = html.unescape((href or "").strip())
    if href.startswith("//"):
        href = "https:" + href
    if "uddg=" in href:
        parsed = urllib.parse.urlparse(href if "://" in href else "https:" + href)
        qs = urllib.parse.parse_qs(parsed.query)
        dest = (qs.get("uddg") or [""])[0]
        if dest:
            return urllib.parse.unquote(dest)
    return href

raw = fetch(url)
if challenged(raw):
    print("LINKS:")
    print("TEXT:")
    print("Search page returned a bot challenge; skipped without solving it.")
    raise SystemExit(0)

hrefs = re.findall(r'''href=["']([^"']+)''', raw, flags=re.I)
clean = re.sub(r"(?is)<(script|style|noscript).*?>.*?</\1>", " ", raw)
text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", clean))
text = re.sub(r"\s+", " ", text).strip()
print("LINKS:")
seen = set()
for href in hrefs:
    dest = unwrap(href)
    if not dest.startswith("http"):
        continue
    host = urllib.parse.urlparse(dest).netloc.lower()
    if "duckduckgo.com" in host or host.endswith("duck.com"):
        continue
    if dest in seen:
        continue
    seen.add(dest)
    print(dest)
    if len(seen) >= nlinks:
        break
print("TEXT:")
print(text[:limit])
"""


# ---------------------------------------------------------------------------
# Phrase helpers (CLI / HUD)
# ---------------------------------------------------------------------------

_SANDBOX_HINTS = (
    "in sandbox",
    "in the sandbox",
    "via sandbox",
    "using sandbox",
    "on sandbox",
    "in the vm",
    "in vm",
    "in the virtual desktop",
    "virtual desktop",
    "sandboxed",
)


def wants_sandbox(user_text: str) -> bool:
    """True when the utterance clearly asks for the sandboxed desktop."""
    lowered = (user_text or "").strip().lower()
    if not lowered:
        return False
    if lowered.startswith("sandbox ") or lowered == "sandbox":
        return True
    if lowered.startswith("start sandbox") or lowered.startswith("stop sandbox"):
        return True
    return any(h in lowered for h in _SANDBOX_HINTS)


_STRIP_SANDBOX_SUFFIX = re.compile(
    r"\s+(?:in|into|on|via|using)\s+(?:the\s+)?"
    r"(?:sandbox|vm|virtual\s+desktop)\s*[.!]?\s*$",
    re.I,
)
_STRIP_SANDBOX_PREFIX = re.compile(
    r"^(?:sandbox|vm)\s*[:\-]?\s+",
    re.I,
)


def strip_sandbox_hint(user_text: str) -> str:
    """Remove 'in sandbox' / 'sandbox:' wrappers so desktop intent parsers still match."""
    text = (user_text or "").strip()
    text = _STRIP_SANDBOX_PREFIX.sub("", text)
    text = _STRIP_SANDBOX_SUFFIX.sub("", text)
    return text.strip()


_SANDBOX_STATUS = re.compile(
    r"^(?:sandbox\s+status|status\s+(?:of\s+)?(?:the\s+)?sandbox|"
    r"is\s+(?:the\s+)?sandbox\s+running)[?.!]*$",
    re.I,
)
_SANDBOX_START = re.compile(
    r"^(?:(?:please\s+)?(?:start|launch|boot)(?:\s+the)?\s+sandbox|"
    r"sandbox\s+start)[!.]*$",
    re.I,
)
_SANDBOX_STOP = re.compile(
    r"^(?:(?:please\s+)?(?:stop|shutdown|shut\s+down)(?:\s+the)?\s+sandbox|"
    r"sandbox\s+stop)[!.]*$",
    re.I,
)
_SANDBOX_SHOT = re.compile(
    r"^(?:(?:take\s+a\s+)?(?:sandbox\s+)?screenshot(?:\s+in\s+(?:the\s+)?sandbox)?|"
    r"sandbox\s+screenshot)[!.]*$",
    re.I,
)


def parse_sandbox_command(user_text: str) -> str | None:
    """
    Return a high-level sandbox command name when the utterance is a control verb.

    Values: ``start`` | ``stop`` | ``status`` | ``screenshot`` | None
    """
    text = (user_text or "").strip()
    if not text:
        return None
    if _SANDBOX_START.match(text):
        return "start"
    if _SANDBOX_STOP.match(text):
        return "stop"
    if _SANDBOX_STATUS.match(text):
        return "status"
    if _SANDBOX_SHOT.match(text) and wants_sandbox(text):
        return "screenshot"
    if text.lower() in {"sandbox status", "sandbox start", "sandbox stop"}:
        return text.lower().split()[-1]
    return None
