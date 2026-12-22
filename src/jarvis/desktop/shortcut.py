from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from jarvis.config import repo_root
from jarvis.win_subprocess import hidden_subprocess_kwargs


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
    """
    Resolve the real Desktop folder.

    USERPROFILE\\Desktop is wrong when OneDrive redirects Desktop; prefer
    OneDrive\\Desktop when that directory exists.
    """
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    candidates: list[Path] = []
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        base = os.environ.get(key)
        if base:
            candidates.append(Path(base) / "Desktop")
    candidates.append(home / "Desktop")
    candidates.append(Path.home() / "Desktop")
    for path in candidates:
        if path.is_dir():
            return path
    return candidates[0]


def _wscript_exe() -> str:
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidate = system_root / "System32" / "wscript.exe"
    if candidate.is_file():
        return str(candidate)
    return "wscript.exe"


def _vb_str(value: Path | str) -> str:
    """Escape a value for a VBScript double-quoted string literal."""
    return str(value).replace('"', '""')


def build_shortcut_vbs(
    *,
    shortcut: Path,
    launch_vbs: Path,
    ico: Path,
    working_directory: Path,
    wscript_exe: str | None = None,
) -> str:
    """
    Build a silent VBS that creates JARVIS.lnk via WScript.Shell COM.

    Target is wscript.exe with the launcher VBS as arguments — more reliable
    than TargetPath pointing at a .vbs file directly.
    """
    wscript = wscript_exe or _wscript_exe()
    args = f'//Nologo "{launch_vbs}"'
    lines = [
        "Option Explicit",
        "Dim sh, sc",
        'Set sh = CreateObject("WScript.Shell")',
        f'Set sc = sh.CreateShortcut("{_vb_str(shortcut)}")',
        f'sc.TargetPath = "{_vb_str(wscript)}"',
        f'sc.Arguments = "{_vb_str(args)}"',
        f'sc.WorkingDirectory = "{_vb_str(working_directory)}"',
        "sc.WindowStyle = 7",
        'sc.Description = "JARVIS HUD"',
        f'sc.IconLocation = "{_vb_str(ico)},0"',
        "sc.Save",
        "WScript.Quit 0",
    ]
    return "\r\n".join(lines) + "\r\n"


def _install_via_vbs(install_vbs: Path, root: Path) -> dict[str, Any]:
    """Create JARVIS.lnk using the checked-in installer VBS (silent)."""
    result = subprocess.run(
        [_wscript_exe(), "//Nologo", str(install_vbs), "silent"],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
        **hidden_subprocess_kwargs(),
    )
    shortcut = desktop_dir() / "JARVIS.lnk"
    # GUI-subsystem wscript may leave returncode unset/odd; trust the .lnk.
    if shortcut.is_file():
        return {
            "ok": True,
            "message": (
                f"Desktop shortcut created: {shortcut} "
                f"(→ {root}; re-run install-shortcut after moving the repo)"
            ),
            "shortcut": str(shortcut),
        }
    if result.returncode not in (0, None):
        err = (result.stderr or result.stdout or "wscript failed").strip()
        return {"ok": False, "message": err or "Shortcut installer failed", "shortcut": None}
    return {
        "ok": False,
        "message": f"Shortcut installer finished but {shortcut} was not found",
        "shortcut": None,
    }


def _install_via_com(vbs_target: Path, ico: Path, root: Path) -> dict[str, Any]:
    """
    Primary path: create the .lnk via a tiny temp VBS (WScript.Shell COM).

    Avoids pywin32 and PowerShell. Success is verified by the .lnk existing.
    """
    desktop = desktop_dir()
    desktop.mkdir(parents=True, exist_ok=True)
    shortcut = desktop / "JARVIS.lnk"
    helper = root / "out" / "_make_jarvis_shortcut.vbs"
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(
        build_shortcut_vbs(
            shortcut=shortcut,
            launch_vbs=vbs_target,
            ico=ico,
            working_directory=root,
        ),
        encoding="ascii",
        newline="\r\n",
    )
    result = subprocess.run(
        [_wscript_exe(), "//B", "//Nologo", str(helper)],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
        **hidden_subprocess_kwargs(),
    )
    try:
        helper.unlink(missing_ok=True)
    except OSError:
        pass
    if shortcut.is_file():
        return {
            "ok": True,
            "message": (
                f"Desktop shortcut created: {shortcut} "
                f"(→ {root}; re-run install-shortcut after moving the repo)"
            ),
            "shortcut": str(shortcut),
        }
    err = (result.stderr or result.stdout or "COM shortcut create failed").strip()
    return {"ok": False, "message": err or "COM shortcut create failed", "shortcut": None}


def install_desktop_shortcut(root: Path | None = None) -> dict[str, Any]:
    """
    Create a Desktop JARVIS.lnk that runs the silent VBS launcher.

    Uses WScript / VBS only (no PowerShell). On non-Windows hosts, returns a
    clear message.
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

    primary = _install_via_com(paths["vbs"], paths["ico"], root)
    if primary.get("ok"):
        return primary
    return _install_via_vbs(paths["install_vbs"], root)
