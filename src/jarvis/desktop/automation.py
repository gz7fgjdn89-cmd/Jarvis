"""Windows desktop automation skills — focus, type, click (pyautogui).

Safety:
  - Defaults to dry_run (log only).
  - Optional require_confirm before live input.
  - Never escalates privileges (no runas / UAC / admin shells).
  - Soft allowlist + rate limit; pyautogui FAILSAFE left on when live.

Docs: docs/desktop.md § Desktop automation · configs/safety.yaml ``desktop``.
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from jarvis.desktop.intent import DesktopIntent

log = logging.getLogger(__name__)

ALLOWED_ACTIONS = frozenset({"focus_window", "type_text", "click", "search", "hotkey"})

# Hotkeys Jarvis may emit for heuristics — never Win/UAC/admin combos.
_SAFE_HOTKEYS = frozenset(
    {
        frozenset({"enter"}),
        frozenset({"ctrl", "l"}),
        frozenset({"ctrl", "k"}),
        frozenset({"ctrl", "e"}),
        frozenset({"ctrl", "a"}),
        frozenset({"ctrl", "t"}),
        frozenset({"escape"}),
        frozenset({"tab"}),
    }
)

_BLOCKED_KEY_TOKENS = frozenset(
    {
        "win",
        "winleft",
        "winright",
        "command",
        "alt",  # Alt alone / Alt+… often system menus; ban from free hotkeys
    }
)


@dataclass
class DesktopActionResult:
    ok: bool
    message: str
    dry_run: bool
    needs_confirm: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


class InputBackend(Protocol):
    def focus_window(self, title_contains: str) -> dict[str, Any]: ...

    def type_text(self, text: str, *, interval: float = 0.02) -> dict[str, Any]: ...

    def click(self, x: int, y: int) -> dict[str, Any]: ...

    def hotkey(self, *keys: str) -> dict[str, Any]: ...

    def window_rect(self, title_contains: str) -> tuple[int, int, int, int] | None: ...


class StubBackend:
    """CI-safe backend — records intended OS actions without touching the desktop."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def focus_window(self, title_contains: str) -> dict[str, Any]:
        self.calls.append({"op": "focus_window", "title": title_contains})
        return {"ok": True, "matched_title": f"[stub] {title_contains}", "hwnd": 0}

    def type_text(self, text: str, *, interval: float = 0.02) -> dict[str, Any]:
        self.calls.append({"op": "type_text", "text": text, "interval": interval})
        return {"ok": True, "chars": len(text)}

    def click(self, x: int, y: int) -> dict[str, Any]:
        self.calls.append({"op": "click", "x": x, "y": y})
        return {"ok": True, "x": x, "y": y}

    def hotkey(self, *keys: str) -> dict[str, Any]:
        self.calls.append({"op": "hotkey", "keys": list(keys)})
        return {"ok": True, "keys": list(keys)}

    def window_rect(self, title_contains: str) -> tuple[int, int, int, int] | None:
        self.calls.append({"op": "window_rect", "title": title_contains})
        # Fake primary-ish window for heuristic click tests.
        return (100, 100, 1200, 800)


class PyAutoGuiBackend:
    """Live input via pyautogui + Win32 focus (ctypes). Never requests elevation."""

    def __init__(self) -> None:
        try:
            import pyautogui  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - exercised when extras missing
            raise RuntimeError(
                'pyautogui missing — pip install -e ".[windows]" '
                "(or .[desktop] with pyautogui)"
            ) from exc
        # Corner abort stays on — intentional safety for live desktop control.
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.05
        self._pag = pyautogui

    def focus_window(self, title_contains: str) -> dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "message": "focus_window requires Windows"}
        from jarvis.capture.windows_window import list_windows, resolve_hwnd
        from jarvis.capture.base import CaptureTarget

        target = CaptureTarget(mode="window", title_contains=title_contains)
        hwnd, matched = resolve_hwnd(target, enumerator=list_windows)
        if hwnd is None:
            return {
                "ok": False,
                "message": f"No visible window matching «{title_contains}»",
            }
        self._set_foreground(hwnd)
        return {"ok": True, "matched_title": matched or title_contains, "hwnd": hwnd}

    def _set_foreground(self, hwnd: int) -> None:
        from ctypes import windll

        user32 = windll.user32
        # Restore if minimized, then foreground — no elevation APIs.
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)

    def type_text(self, text: str, *, interval: float = 0.02) -> dict[str, Any]:
        # write() handles most unicode; never shell-executes the string.
        self._pag.write(text, interval=interval)
        return {"ok": True, "chars": len(text)}

    def click(self, x: int, y: int) -> dict[str, Any]:
        self._pag.click(x, y)
        return {"ok": True, "x": x, "y": y}

    def hotkey(self, *keys: str) -> dict[str, Any]:
        self._pag.hotkey(*keys)
        return {"ok": True, "keys": list(keys)}

    def window_rect(self, title_contains: str) -> tuple[int, int, int, int] | None:
        if sys.platform != "win32":
            return None
        from jarvis.capture.windows_window import list_windows, resolve_hwnd
        from jarvis.capture.base import CaptureTarget
        from ctypes import byref, windll
        from ctypes.wintypes import RECT

        target = CaptureTarget(mode="window", title_contains=title_contains)
        hwnd, _ = resolve_hwnd(target, enumerator=list_windows)
        if hwnd is None:
            return None
        rect = RECT()
        if not windll.user32.GetWindowRect(hwnd, byref(rect)):
            return None
        return (
            int(rect.left),
            int(rect.top),
            max(1, int(rect.right - rect.left)),
            max(1, int(rect.bottom - rect.top)),
        )


class DesktopSafetyGate:
    """dry-run / confirm / allowlist / rate limit — never privilege escalation."""

    def __init__(self, cfg: dict[str, Any] | None = None) -> None:
        self.cfg = dict(cfg or {})
        self.enabled = bool(self.cfg.get("enabled", True))
        self.dry_run = bool(self.cfg.get("dry_run", True))
        self.require_confirm = bool(self.cfg.get("require_confirm", True))
        self.block_privilege = bool(self.cfg.get("block_privilege_escalation", True))
        allow = self.cfg.get("allowlisted_actions")
        self.allow = set(allow) if allow else set(ALLOWED_ACTIONS)
        self.max_per_min = float(self.cfg.get("max_actions_per_minute", 20))
        self._timestamps: list[float] = []

    def check(
        self,
        action: str,
        *,
        confirmed: bool = False,
        hotkeys: tuple[str, ...] | None = None,
    ) -> DesktopActionResult | None:
        """Return a rejection / needs_confirm result, or None if allowed to proceed."""
        if not self.enabled:
            return DesktopActionResult(
                ok=False,
                message="Desktop automation disabled in configs/safety.yaml",
                dry_run=self.dry_run,
            )
        if action not in self.allow:
            return DesktopActionResult(
                ok=False,
                message=f"desktop action {action} not allowlisted",
                dry_run=self.dry_run,
            )
        if self.block_privilege and hotkeys:
            tokens = {k.lower() for k in hotkeys}
            if tokens & _BLOCKED_KEY_TOKENS:
                return DesktopActionResult(
                    ok=False,
                    message=(
                        "Blocked hotkey — Jarvis never sends Win/Alt system "
                        "or privilege-escalation shortcuts"
                    ),
                    dry_run=self.dry_run,
                    detail={"keys": list(hotkeys)},
                )
            if frozenset(tokens) not in _SAFE_HOTKEYS:
                return DesktopActionResult(
                    ok=False,
                    message=f"Hotkey {hotkeys} not on the safe allowlist",
                    dry_run=self.dry_run,
                    detail={"keys": list(hotkeys)},
                )
        now = time.monotonic()
        self._timestamps = [t for t in self._timestamps if now - t < 60.0]
        if self.max_per_min > 0 and len(self._timestamps) >= self.max_per_min:
            return DesktopActionResult(
                ok=False,
                message="desktop action rate limit exceeded",
                dry_run=self.dry_run,
            )
        # Live path: require explicit confirm unless dry-run (dry-run never needs it).
        if not self.dry_run and self.require_confirm and not confirmed:
            return DesktopActionResult(
                ok=True,
                message="Confirm desktop action before live input",
                dry_run=False,
                needs_confirm=True,
            )
        self._timestamps.append(now)
        return None


def _desktop_section(safety_cfg: dict[str, Any] | None) -> dict[str, Any]:
    """Accept full safety.yaml or the nested ``desktop`` subsection."""
    cfg = safety_cfg or {}
    nested = cfg.get("desktop")
    if isinstance(nested, dict):
        return dict(nested)
    # Full safety.yaml without a desktop block → defaults (dry-run on).
    if any(
        k in cfg
        for k in ("workspace_limits_m", "allowlisted_skills", "software_estop", "max_skill_rate_hz")
    ):
        return {}
    # Caller passed the desktop subsection directly.
    if any(k in cfg for k in ("enabled", "allowlisted_actions", "max_actions_per_minute")):
        return dict(cfg)
    return {}


def build_backend(
    *,
    force_stub: bool = False,
    dry_run: bool = True,
) -> InputBackend:
    """Prefer stub in CI / dry-run / non-Windows; pyautogui when live on Windows."""
    if force_stub or dry_run or sys.platform != "win32":
        return StubBackend()
    try:
        return PyAutoGuiBackend()
    except RuntimeError:
        log.warning("pyautogui unavailable — using stub backend")
        return StubBackend()


class DesktopAutomation:
    """Execute parsed DesktopIntent through SafetyGate + input backend."""

    def __init__(
        self,
        safety_cfg: dict[str, Any] | None = None,
        *,
        backend: InputBackend | None = None,
    ) -> None:
        desk_cfg = _desktop_section(safety_cfg)
        self.gate = DesktopSafetyGate(desk_cfg)
        self.type_interval = float(desk_cfg.get("type_interval_s", 0.02))
        self._backend = backend or build_backend(
            force_stub=False,
            dry_run=self.gate.dry_run,
        )

    @property
    def dry_run(self) -> bool:
        return self.gate.dry_run

    def execute(
        self,
        intent: DesktopIntent,
        *,
        confirmed: bool = False,
    ) -> DesktopActionResult:
        rejected = self.gate.check(intent.action, confirmed=confirmed)
        if rejected is not None:
            if rejected.needs_confirm:
                rejected.message = f"{intent.summary()} — confirm to run live"
                rejected.detail = {
                    "intent": {
                        "action": intent.action,
                        "text": intent.text,
                        "window_title": intent.window_title,
                        "x": intent.x,
                        "y": intent.y,
                        "heuristic": intent.heuristic,
                    }
                }
            return rejected

        dry = self.gate.dry_run
        prefix = "[DRY-RUN] " if dry else ""

        try:
            if intent.action == "focus_window":
                return self._focus(intent, prefix=prefix, dry=dry)
            if intent.action == "type_text":
                return self._type(intent, prefix=prefix, dry=dry)
            if intent.action == "click":
                return self._click(intent, prefix=prefix, dry=dry)
            if intent.action == "search":
                return self._search(intent, prefix=prefix, dry=dry, confirmed=confirmed)
            return DesktopActionResult(
                ok=False,
                message=f"unknown desktop action {intent.action}",
                dry_run=dry,
            )
        except Exception as exc:
            log.exception("desktop automation failed: %s", exc)
            return DesktopActionResult(
                ok=False,
                message=f"Desktop action failed: {exc}",
                dry_run=dry,
            )

    def _focus(
        self, intent: DesktopIntent, *, prefix: str, dry: bool
    ) -> DesktopActionResult:
        title = (intent.window_title or "").strip()
        if not title:
            return DesktopActionResult(
                ok=False, message="focus_window needs a window title", dry_run=dry
            )
        if dry:
            msg = f"{prefix}focus_window(title_contains={title!r})"
            log.info("desktop: %s", msg)
            # Still exercise stub for auditability.
            detail = self._backend.focus_window(title)
            return DesktopActionResult(ok=True, message=msg, dry_run=True, detail=detail)
        detail = self._backend.focus_window(title)
        if not detail.get("ok", True):
            return DesktopActionResult(
                ok=False,
                message=str(detail.get("message") or "focus failed"),
                dry_run=False,
                detail=detail,
            )
        msg = f"Focused «{detail.get('matched_title') or title}»"
        log.info("desktop: %s", msg)
        return DesktopActionResult(ok=True, message=msg, dry_run=False, detail=detail)

    def _type(
        self, intent: DesktopIntent, *, prefix: str, dry: bool
    ) -> DesktopActionResult:
        text = intent.text or ""
        if intent.window_title:
            focus = self._focus(
                DesktopIntent(action="focus_window", window_title=intent.window_title),
                prefix=prefix,
                dry=dry,
            )
            if not focus.ok:
                return focus
            time.sleep(0.15 if not dry else 0)
        if dry:
            msg = f"{prefix}type_text({text!r}, interval={self.type_interval})"
            log.info("desktop: %s", msg)
            detail = self._backend.type_text(text, interval=self.type_interval)
            return DesktopActionResult(ok=True, message=msg, dry_run=True, detail=detail)
        detail = self._backend.type_text(text, interval=self.type_interval)
        msg = f"Typed {len(text)} character(s)"
        log.info("desktop: %s", msg)
        return DesktopActionResult(ok=True, message=msg, dry_run=False, detail=detail)

    def _safe_hotkey(
        self, *keys: str, prefix: str, dry: bool, confirmed: bool
    ) -> DesktopActionResult:
        rejected = self.gate.check("hotkey", confirmed=confirmed, hotkeys=keys)
        if rejected is not None and not rejected.needs_confirm:
            return rejected
        # Confirm already handled at intent level for search/type bundles.
        if dry:
            msg = f"{prefix}hotkey{keys}"
            log.info("desktop: %s", msg)
            detail = self._backend.hotkey(*keys)
            return DesktopActionResult(ok=True, message=msg, dry_run=True, detail=detail)
        detail = self._backend.hotkey(*keys)
        msg = f"Hotkey {'+'.join(keys)}"
        return DesktopActionResult(ok=True, message=msg, dry_run=False, detail=detail)

    def _click(
        self, intent: DesktopIntent, *, prefix: str, dry: bool
    ) -> DesktopActionResult:
        if intent.heuristic:
            return self._click_heuristic(intent, prefix=prefix, dry=dry)
        if intent.x is None or intent.y is None:
            return DesktopActionResult(
                ok=False, message="click needs x,y or a heuristic", dry_run=dry
            )
        x, y = int(intent.x), int(intent.y)
        if dry:
            msg = f"{prefix}click({x}, {y})"
            log.info("desktop: %s", msg)
            detail = self._backend.click(x, y)
            return DesktopActionResult(ok=True, message=msg, dry_run=True, detail=detail)
        detail = self._backend.click(x, y)
        msg = f"Clicked ({x}, {y})"
        log.info("desktop: %s", msg)
        return DesktopActionResult(ok=True, message=msg, dry_run=False, detail=detail)

    def _click_heuristic(
        self, intent: DesktopIntent, *, prefix: str, dry: bool
    ) -> DesktopActionResult:
        heuristic = (intent.heuristic or "").strip().lower()
        # Prefer keyboard heuristics — more reliable than pixel guessing.
        if heuristic == "address_bar":
            return self._safe_hotkey(
                "ctrl", "l", prefix=prefix, dry=dry, confirmed=True
            )
        if heuristic == "search_box":
            # Browser search / omnibox-ish: Ctrl+K is common; fall back to coords.
            hk = self._safe_hotkey(
                "ctrl", "k", prefix=prefix, dry=dry, confirmed=True
            )
            if hk.ok:
                return hk
            title = intent.window_title or "Chrome"
            rect = self._backend.window_rect(title)
            if rect is None:
                return DesktopActionResult(
                    ok=False,
                    message=f"Could not locate window «{title}» for search_box click",
                    dry_run=dry,
                )
            left, top, width, height = rect
            x = left + width // 2
            y = top + max(40, height // 12)
            return self._click(
                DesktopIntent(action="click", x=x, y=y),
                prefix=prefix,
                dry=dry,
            )
        return DesktopActionResult(
            ok=False,
            message=f"Unknown click heuristic {heuristic!r}",
            dry_run=dry,
        )

    def _search(
        self,
        intent: DesktopIntent,
        *,
        prefix: str,
        dry: bool,
        confirmed: bool,
    ) -> DesktopActionResult:
        query = intent.text or ""
        title = intent.window_title or "Chrome"
        steps: list[str] = []

        focus = self._focus(
            DesktopIntent(action="focus_window", window_title=title),
            prefix=prefix,
            dry=dry,
        )
        if not focus.ok:
            return focus
        steps.append(focus.message)

        addr = self._safe_hotkey(
            "ctrl", "l", prefix=prefix, dry=dry, confirmed=confirmed or dry
        )
        if not addr.ok:
            return addr
        steps.append(addr.message)

        typed = self._type(
            DesktopIntent(action="type_text", text=query),
            prefix=prefix,
            dry=dry,
        )
        if not typed.ok:
            return typed
        steps.append(typed.message)

        enter = self._safe_hotkey(
            "enter", prefix=prefix, dry=dry, confirmed=confirmed or dry
        )
        if not enter.ok:
            return enter
        steps.append(enter.message)

        msg = f"{prefix}search {query!r} via «{title}»"
        log.info("desktop: %s", msg)
        return DesktopActionResult(
            ok=True,
            message=msg,
            dry_run=dry,
            detail={"steps": steps},
        )
