from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from jarvis.config import repo_root


def windows_scripts_dir(root: Path | None = None) -> Path:
    return (root or repo_root()) / "scripts" / "windows"


def launcher_paths(root: Path | None = None) -> dict[str, Path]:
    scripts = windows_scripts_dir(root)
    return {
        "bat": scripts / "launch-jarvis.bat",
        "vbs": scripts / "launch-jarvis.vbs",
        "ico": scripts / "jarvis.ico",
        "install_vbs": scripts / "install-desktop-shortcut.vbs",
        "install_ps1": scripts / "install-desktop-shortcut.ps1",
    }


def desktop_dir() -> Path:
    # Prefer USERPROFILE\Desktop (typical Windows); fall back to ~/Desktop.
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    return home / "Desktop"


def _wscript_exe() -> str:
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidate = system_root / "System32" / "wscript.exe"
    if candidate.is_file():
        return str(candidate)
    return "wscript.exe"


def _install_via_vbs(install_vbs: Path, root: Path) -> dict[str, Any]:
    """Create JARVIS.lnk using WScript (no PS required)."""
    result = subprocess.run(
        [_wscript_exe(), "//Nologo", str(install_vbs)],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    shortcut = desktop_dir() / "JARVIS.lnk"
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "wscript failed").strip()
        return {"ok": False, "message": err or "Shortcut installer failed", "shortcut": None}
    if shortcut.is_file():
        return {
            "ok": True,
            "message": f"Desktop shortcut created: {shortcut}",
            "shortcut": str(shortcut),
        }
    # Installer showed MsgBox but file may live on OneDrive Desktop etc.
    return {
        "ok": True,
        "message": f"Shortcut installer finished (expected {shortcut})",
        "shortcut": str(shortcut),
    }


def _install_via_com(vbs_target: Path, ico: Path, root: Path) -> dict[str, Any]:
    """
    Fallback: create the .lnk via WScript.Shell COM from Python.

    Uses a tiny temp .vbs (WScript.Shell COM). Avoids pywin32.
    """
    desktop = desktop_dir()
    desktop.mkdir(parents=True, exist_ok=True)
    shortcut = desktop / "JARVIS.lnk"
    # Escape for VB string literals (double quotes).
    def vb_str(value: Path | str) -> str:
        return str(value).replace('"', '""')

    helper = root / "out" / "_make_jarvis_shortcut.vbs"
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(
        "\r\n".join(
            [
                "Option Explicit",
                "Dim sh, sc",
                'Set sh = CreateObject("WScript.Shell")',
                f'Set sc = sh.CreateShortcut("{vb_str(shortcut)}")',
                f'sc.TargetPath = "{vb_str(vbs_target)}"',
                f'sc.WorkingDirectory = "{vb_str(root)}"',
                "sc.WindowStyle = 7",
                'sc.Description = "JARVIS HUD"',
                f'sc.IconLocation = "{vb_str(ico)},0"',
                "sc.Save",
            ]
        )
        + "\r\n",
        encoding="ascii",
        newline="\r\n",
    )
    result = subprocess.run(
        [_wscript_exe(), "//B", "//Nologo", str(helper)],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        helper.unlink(missing_ok=True)
    except OSError:
        pass
    if result.returncode != 0 or not shortcut.is_file():
        err = (result.stderr or result.stdout or "COM shortcut create failed").strip()
        return {"ok": False, "message": err, "shortcut": None}
    return {
        "ok": True,
        "message": f"Desktop shortcut created: {shortcut}",
        "shortcut": str(shortcut),
    }


def install_desktop_shortcut(root: Path | None = None) -> dict[str, Any]:
    """
    Create a Desktop JARVIS.lnk that runs the silent VBS launcher.

    Uses WScript / VBS only for day-to-day or first-time shortcut install.
    On non-Windows hosts, returns a clear message.
    """
    root = (root or repo_root()).resolve()
    paths = launcher_paths(root)
    required = ("bat", "vbs", "ico", "install_vbs")
    missing = [name for name in required if not paths[name].exists()]
    if missing:
        return {
            "ok": False,
            "message": f"Missing launcher files: {', '.join(missing)} under {windows_scripts_dir(root)}",
            "shortcut": None,
        }

    if sys.platform != "win32":
        return {
            "ok": False,
            "message": (
                "Desktop shortcut installer is Windows-only. "
                f"On Windows double-click scripts\\windows\\install-desktop-shortcut.vbs "
                f"or run `jarvis install-shortcut` (repo={root})"
            ),
            "shortcut": None,
            "paths": {k: str(v) for k, v in paths.items()},
        }

    # Silent COM helper for `jarvis install-shortcut` (no PS, no MsgBox).
    primary = _install_via_com(paths["vbs"], paths["ico"], root)
    if primary.get("ok"):
        return primary
    # Fallback: checked-in installer VBS (shows a confirmation MsgBox).
    return _install_via_vbs(paths["install_vbs"], root)
