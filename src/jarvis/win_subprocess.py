"""Hide Windows console windows for child processes launched from pythonw / the HUD.

Desktop JARVIS runs under ``pythonw.exe`` (no console). Any console-subsystem
child (``git.exe``, ``python.exe``, ``powershell.exe``, ``cmd.exe``, ``docker.exe``)
then allocates a visible terminal that flashes open and closed. ``CREATE_NO_WINDOW``
keeps those children off-screen without changing argv, capture, or exit codes.

On non-Windows hosts the helper is a no-op so unit tests and CI stay unchanged.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any

# Win32 flags. CPython exposes the names on ``subprocess`` only on Windows builds.
WIN_CREATE_NO_WINDOW = 0x08000000
WIN_DETACHED_PROCESS = 0x00000008
WIN_CREATE_NEW_PROCESS_GROUP = 0x00000200


def win_create_no_window() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", WIN_CREATE_NO_WINDOW))


def hidden_creationflags(*, detached: bool = False) -> int:
    """Return creationflags that keep console children off-screen on Windows."""
    if sys.platform != "win32":
        return 0
    flags = win_create_no_window()
    if detached:
        flags |= int(getattr(subprocess, "DETACHED_PROCESS", WIN_DETACHED_PROCESS))
        flags |= int(
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", WIN_CREATE_NEW_PROCESS_GROUP)
        )
    return flags


def hidden_subprocess_kwargs(*, detached: bool = False) -> dict[str, Any]:
    """kwargs for ``subprocess.run`` / ``Popen``; empty on POSIX."""
    flags = hidden_creationflags(detached=detached)
    if flags:
        return {"creationflags": flags}
    return {}
