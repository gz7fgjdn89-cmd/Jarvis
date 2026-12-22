from __future__ import annotations

import importlib.util
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

from jarvis.config import repo_root
from jarvis.win_subprocess import hidden_subprocess_kwargs

log = logging.getLogger(__name__)

# Packages the Windows Desktop launcher should ensure for mic + HUD speech.
_SPEECH_MODULES = ("sounddevice", "speech_recognition")


def missing_speech_modules() -> list[str]:
    missing: list[str] = []
    for name in _SPEECH_MODULES:
        if importlib.util.find_spec(name) is None:
            missing.append(name)
    return missing


def ensure_windows_speech_deps(
    root: Path | None = None,
    *,
    python: str | None = None,
    extras: str = "windows",
) -> dict[str, Any]:
    """
    If sounddevice / SpeechRecognition are missing, pip install -e .[windows].

    Used by the Desktop launch script so a plain `git pull` without reinstall
    still gets a working mic backend on next double-click.
    """
    root = (root or repo_root()).resolve()
    python = python or sys.executable
    missing = missing_speech_modules()
    if not missing:
        return {
            "ok": True,
            "installed": False,
            "missing": [],
            "message": "Speech deps already present",
        }

    spec = f".[{extras}]" if extras else "."
    log.info("Installing missing speech deps %s via pip install -e %s", missing, spec)
    proc = subprocess.run(
        [python, "-m", "pip", "install", "-e", spec],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
        **hidden_subprocess_kwargs(),
    )
    still = missing_speech_modules()
    if proc.returncode != 0 or still:
        err = (proc.stderr or proc.stdout or "pip failed").strip()
        return {
            "ok": False,
            "installed": False,
            "missing": still or missing,
            "message": (
                f"Could not install speech deps ({still or missing}). "
                f"Run: pip install -e \".[{extras}]\" — {err[:400]}"
            ),
        }
    return {
        "ok": True,
        "installed": True,
        "missing": [],
        "message": f"Installed .[{extras}] for missing: {', '.join(missing)}",
    }


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    result = ensure_windows_speech_deps()
    print(result["message"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
