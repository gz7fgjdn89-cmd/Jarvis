from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Sequence

from jarvis.config import repo_root

log = logging.getLogger(__name__)

DEFAULT_REMOTE = "origin"
DEFAULT_BRANCH = "main"
DEFAULT_EXTRAS = "windows"

RunFn = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]


def _default_run(cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def _git(run: RunFn, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(["git", *args], cwd)


def is_git_repo(root: Path, run: RunFn = _default_run) -> bool:
    result = _git(run, root, "rev-parse", "--is-inside-work-tree")
    return result.returncode == 0 and result.stdout.strip() == "true"


def working_tree_dirty(root: Path, run: RunFn = _default_run) -> bool:
    result = _git(run, root, "status", "--porcelain")
    if result.returncode != 0:
        return True
    return bool(result.stdout.strip())


def _rev_parse(run: RunFn, root: Path, ref: str) -> str | None:
    result = _git(run, root, "rev-parse", ref)
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def check_updates(
    root: Path | None = None,
    *,
    remote: str = DEFAULT_REMOTE,
    branch: str = DEFAULT_BRANCH,
    run: RunFn = _default_run,
) -> dict[str, Any]:
    """
    Fetch origin/main and report whether the checkout is behind / dirty.
    Does not mutate the working tree beyond `git fetch`.
    """
    root = (root or repo_root()).resolve()
    if not is_git_repo(root, run):
        return {
            "ok": False,
            "behind": False,
            "ahead": False,
            "dirty": False,
            "local_sha": None,
            "remote_sha": None,
            "message": f"Not a git repository: {root}",
            "needs_confirm": False,
        }

    fetch = _git(run, root, "fetch", remote, branch)
    if fetch.returncode != 0:
        err = (fetch.stderr or fetch.stdout or "fetch failed").strip()
        return {
            "ok": False,
            "behind": False,
            "ahead": False,
            "dirty": working_tree_dirty(root, run),
            "local_sha": _rev_parse(run, root, "HEAD"),
            "remote_sha": None,
            "message": f"git fetch failed: {err}",
            "needs_confirm": False,
        }

    local = _rev_parse(run, root, "HEAD")
    remote_ref = f"{remote}/{branch}"
    remote_sha = _rev_parse(run, root, remote_ref)
    if not local or not remote_sha:
        return {
            "ok": False,
            "behind": False,
            "ahead": False,
            "dirty": working_tree_dirty(root, run),
            "local_sha": local,
            "remote_sha": remote_sha,
            "message": f"Could not resolve HEAD or {remote_ref}",
            "needs_confirm": False,
        }

    behind_n = _git(run, root, "rev-list", "--count", f"HEAD..{remote_ref}")
    ahead_n = _git(run, root, "rev-list", "--count", f"{remote_ref}..HEAD")
    behind = behind_n.returncode == 0 and int(behind_n.stdout.strip() or "0") > 0
    ahead = ahead_n.returncode == 0 and int(ahead_n.stdout.strip() or "0") > 0
    dirty = working_tree_dirty(root, run)

    if behind:
        msg = f"Update available ({behind_n.stdout.strip()} commit(s) on {remote_ref})"
    elif ahead:
        msg = f"Local is ahead of {remote_ref}"
    else:
        msg = "Already up to date"

    if dirty:
        msg = f"{msg}. Local changes present — confirm before updating."

    return {
        "ok": True,
        "behind": behind,
        "ahead": ahead,
        "dirty": dirty,
        "local_sha": local,
        "remote_sha": remote_sha,
        "message": msg,
        "needs_confirm": dirty and behind,
    }


def _pip_reinstall(
    root: Path,
    *,
    extras: str,
    python: str,
    run: RunFn,
) -> subprocess.CompletedProcess[str]:
    spec = f".[{extras}]" if extras else "."
    return run([python, "-m", "pip", "install", "-e", spec], cwd=root)


def apply_updates(
    root: Path | None = None,
    *,
    remote: str = DEFAULT_REMOTE,
    branch: str = DEFAULT_BRANCH,
    extras: str = DEFAULT_EXTRAS,
    confirm_dirty: bool = False,
    python: str | None = None,
    run: RunFn = _default_run,
) -> dict[str, Any]:
    """
    Pull ff-only from origin/main when behind, then reinstall editable extras.

    Refuses dirty working trees unless confirm_dirty=True (still never hard-resets).
    """
    root = (root or repo_root()).resolve()
    python = python or sys.executable
    status = check_updates(root, remote=remote, branch=branch, run=run)
    if not status["ok"]:
        return {**status, "updated": False, "reinstalled": False}

    if not status["behind"]:
        return {
            **status,
            "updated": False,
            "reinstalled": False,
            "message": status["message"] if not status["dirty"] else "Already up to date (local changes kept)",
        }

    if status["dirty"] and not confirm_dirty:
        return {
            **status,
            "ok": False,
            "updated": False,
            "reinstalled": False,
            "needs_confirm": True,
            "message": "Local changes present — confirm before updating.",
        }

    remote_ref = f"{remote}/{branch}"
    pull = _git(run, root, "pull", "--ff-only", remote, branch)
    if pull.returncode != 0:
        err = (pull.stderr or pull.stdout or "pull failed").strip()
        return {
            **status,
            "ok": False,
            "updated": False,
            "reinstalled": False,
            "message": f"git pull --ff-only failed: {err}",
        }

    pip = _pip_reinstall(root, extras=extras, python=python, run=run)
    if pip.returncode != 0:
        err = (pip.stderr or pip.stdout or "pip failed").strip()
        return {
            **status,
            "ok": False,
            "updated": True,
            "reinstalled": False,
            "local_sha": _rev_parse(run, root, "HEAD"),
            "message": f"Pulled {remote_ref}, but pip install failed: {err}",
        }

    new_sha = _rev_parse(run, root, "HEAD")
    return {
        "ok": True,
        "behind": False,
        "ahead": False,
        "dirty": working_tree_dirty(root, run),
        "local_sha": new_sha,
        "remote_sha": status["remote_sha"],
        "updated": True,
        "reinstalled": True,
        "needs_confirm": False,
        "message": f"Updated to {new_sha[:7] if new_sha else remote_ref} and reinstalled .[{extras}]",
    }


def schedule_ui_restart(delay_sec: float = 0.6) -> None:
    """Spawn a fresh `jarvis ui` then exit this process (after a short delay)."""

    def _restart() -> None:
        root = repo_root()
        creationflags = 0
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                subprocess, "DETACHED_PROCESS", 0x00000008
            )
        # Prefer console python for relaunch so a failed restart is visible in logs;
        # fall back to whatever sys.executable is (may be pythonw).
        python = sys.executable
        if sys.platform == "win32":
            candidate = Path(sys.executable).with_name("python.exe")
            if candidate.is_file():
                python = str(candidate)
        env = os.environ.copy()
        env.setdefault("PYTHONUTF8", "1")
        try:
            log_dir = root / "out"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "jarvis-ui.log"
            log_fh = open(log_path, "a", encoding="utf-8")
            subprocess.Popen(
                [python, "-m", "jarvis.cli", "ui"],
                cwd=str(root),
                stdout=log_fh,
                stderr=log_fh,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
                start_new_session=(sys.platform != "win32"),
                env=env,
            )
        except Exception as exc:
            log.error("Failed to relaunch UI: %s", exc)
            return
        # Hard exit so pywebview cannot keep the old process alive.
        os._exit(0)

    timer = threading.Timer(delay_sec, _restart)
    timer.daemon = True
    timer.start()
