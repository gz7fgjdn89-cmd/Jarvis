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
        "install_ps1": scripts / "install-desktop-shortcut.ps1",
    }


def desktop_dir() -> Path:
    # Prefer USERPROFILE\Desktop (typical Windows); fall back to ~/Desktop.
    home = Path(os.environ.get("USERPROFILE") or Path.home())
    return home / "Desktop"


def install_desktop_shortcut(root: Path | None = None) -> dict[str, Any]:
    """
    Create a Desktop JARVIS.lnk that runs the silent VBS launcher.
    On non-Windows hosts, returns a clear message (still validates scripts exist).
    """
    root = (root or repo_root()).resolve()
    paths = launcher_paths(root)
    missing = [name for name, path in paths.items() if name != "install_ps1" and not path.exists()]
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
                f"On Windows run: scripts\\windows\\install-desktop-shortcut.ps1 "
                f"or `jarvis install-shortcut` (repo={root})"
            ),
            "shortcut": None,
            "paths": {k: str(v) for k, v in paths.items()},
        }

    shortcut = desktop_dir() / "JARVIS.lnk"
    # PowerShell COM — avoids a pywin32 dependency.
    ps = f"""
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('Desktop')
$lnkPath = Join-Path $desktop 'JARVIS.lnk'
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnkPath)
$sc.TargetPath = '{paths["vbs"]}'
$sc.WorkingDirectory = '{root}'
$sc.WindowStyle = 7
$sc.Description = 'JARVIS HUD'
$sc.IconLocation = '{paths["ico"]},0'
$sc.Save()
Write-Output $lnkPath
"""
    result = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            ps,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "powershell failed").strip()
        return {"ok": False, "message": err, "shortcut": None}

    out = (result.stdout or "").strip() or str(shortcut)
    return {"ok": True, "message": f"Desktop shortcut created: {out}", "shortcut": out}
