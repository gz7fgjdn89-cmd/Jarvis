from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from jarvis.config import repo_root
from jarvis.win_subprocess import hidden_subprocess_kwargs

log = logging.getLogger(__name__)

DEFAULT_REMOTE = "origin"
DEFAULT_BRANCH = "main"
DEFAULT_EXTRAS = "windows"

# Common Git for Windows install locations (VBS/Desktop launch often has a bare PATH).
_WIN_GIT_CANDIDATES = (
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "cmd" / "git.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    / "Git"
    / "cmd"
    / "git.exe",
    Path(os.environ.get("LocalAppData", "")) / "Programs" / "Git" / "cmd" / "git.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "git.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    / "Git"
    / "bin"
    / "git.exe",
)

RunFn = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]


def resolve_git_exe() -> str:
    """
    Return an absolute git.exe when possible.

    Desktop .vbs → .bat launches often inherit a minimal PATH where bare `git`
    is missing even though Git for Windows is installed.
    """
    which = shutil.which("git")
    if which:
        return which
    if sys.platform == "win32":
        for candidate in _WIN_GIT_CANDIDATES:
            try:
                if candidate.is_file():
                    return str(candidate)
            except OSError:
                continue
    return "git"


def ensure_git_on_path(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Copy env and prepend the directory that contains git.exe when resolved."""
    out = dict(env if env is not None else os.environ)
    git = resolve_git_exe()
    git_path = Path(git)
    if git_path.is_file():
        git_dir = str(git_path.parent)
        path = out.get("PATH") or out.get("Path") or ""
        parts = path.split(os.pathsep) if path else []
        if git_dir not in parts:
            out["PATH"] = git_dir + (os.pathsep + path if path else "")
    return out


def console_python(preferred: str | None = None) -> str:
    """
    Prefer python.exe over pythonw.exe for pip / tooling.

    `pythonw -m pip` under a hidden VBS parent often hangs or exits silently.
    """
    current = preferred or sys.executable
    if sys.platform != "win32":
        return current
    path = Path(current)
    if path.name.lower() == "pythonw.exe":
        sibling = path.with_name("python.exe")
        if sibling.is_file():
            return str(sibling)
    return current


def gui_python(preferred: str | None = None) -> str:
    """Prefer pythonw.exe for HUD relaunch when the venv has it."""
    current = preferred or sys.executable
    if sys.platform != "win32":
        return current
    path = Path(current)
    if path.name.lower() == "python.exe":
        sibling = path.with_name("pythonw.exe")
        if sibling.is_file():
            return str(sibling)
    if path.name.lower() == "pythonw.exe" and path.is_file():
        return str(path)
    # Fall back to console python from the same Scripts dir if needed.
    return console_python(current)


def _default_run(cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = ensure_git_on_path()
    env.setdefault("PYTHONUTF8", "1")
    # Swap bare `git` for a resolved absolute path when PATH is still bare.
    argv = list(cmd)
    if argv and argv[0] == "git":
        argv[0] = resolve_git_exe()
    return subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
        env=env,
        **hidden_subprocess_kwargs(),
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
        err_l = err.lower()
        missing = (
            "not recognized" in err_l
            or "not found" in err_l
            or "errno 2" in err_l
            or "the system cannot find" in err_l
            or "no such file" in err_l
        )
        if missing or (resolve_git_exe() == "git" and shutil.which("git") is None):
            err = (
                "git not found on PATH (Desktop VBS launch). "
                "Install Git for Windows, or re-open via scripts\\windows\\launch-jarvis.bat. "
                f"Detail: {err}"
            )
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
    # Always use console python for pip (never pythonw).
    py = console_python(python)
    spec = f".[{extras}]" if extras else "."
    return run([py, "-m", "pip", "install", "-e", spec], cwd=root)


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
    python = console_python(python or sys.executable)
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


def _launcher_vbs(root: Path) -> Path | None:
    vbs = root / "scripts" / "windows" / "launch-jarvis.vbs"
    return vbs if vbs.is_file() else None


def _launcher_bat(root: Path) -> Path | None:
    bat = root / "scripts" / "windows" / "launch-jarvis.bat"
    return bat if bat.is_file() else None


def _hud_launch_argv(root: Path) -> list[str]:
    """Argv that opens a fresh HUD (same path as Desktop icon when possible)."""
    if sys.platform == "win32":
        vbs = _launcher_vbs(root)
        if vbs is not None:
            wscript = (
                Path(os.environ.get("SystemRoot", r"C:\Windows"))
                / "System32"
                / "wscript.exe"
            )
            return [
                str(wscript) if wscript.is_file() else "wscript.exe",
                "//B",
                "//Nologo",
                str(vbs),
            ]
        bat = _launcher_bat(root)
        if bat is not None:
            return ["cmd.exe", "/c", str(bat)]
    return [gui_python(), "-m", "jarvis.cli", "ui"]


def build_restart_wait_cmd(root: Path, old_pid: int) -> str:
    """
    ASCII cmd.exe script: wait until ``old_pid`` exits, settle, then relaunch HUD.

    Spawning a second WebView2 while the old HUD is still alive leaves a frozen
    zombie window; Ferdinand had to close the old one before the new HUD appeared.
    """
    launch = _hud_launch_argv(root)
    # Quote each arg for cmd; paths may contain spaces.
    launch_line = " ".join(f'"{a}"' if " " in a or a.endswith(".vbs") else a for a in launch)
    # Keep ASCII-only (WScript / cmd safe). Self-delete after launch.
    return "\r\n".join(
        [
            "@echo off",
            "setlocal EnableExtensions",
            f'set "TARGET_PID={int(old_pid)}"',
            "set \"N=0\"",
            ":wait",
            'tasklist /FI "PID eq %TARGET_PID%" 2>nul | find "%TARGET_PID%" >nul',
            "if errorlevel 1 goto launch",
            "timeout /t 1 /nobreak >nul",
            "set /a N+=1",
            "if %N% GEQ 45 goto launch",
            "goto wait",
            ":launch",
            "rem Brief settle so WebView2 / Edge releases the old process.",
            "ping -n 2 127.0.0.1 >nul",
            f"cd /d \"{root}\"",
            launch_line,
            'del "%~f0" >nul 2>&1',
            "",
        ]
    )


def schedule_ui_restart(delay_sec: float = 0.8) -> None:
    """
    Hard-exit this HUD, then relaunch only after the old PID is gone.

    Prefers the Desktop VBS/BAT launcher so git PATH, deps ensure, and pythonw
    handling match a normal double-click — no PowerShell.

    Order matters: never start a second WebView2 while this process still owns
    the frozen old window (Update left a zombie HUD until Ferdinand closed it).
    """

    def _restart() -> None:
        root = repo_root()
        env = ensure_git_on_path()
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONUNBUFFERED", "1")
        # CREATE_NO_WINDOW so the restart helper does not flash a cmd console
        # from pythonw; DETACHED so it survives this process exiting.
        popen_hide = hidden_subprocess_kwargs(detached=sys.platform == "win32")

        log_dir = root / "out"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "jarvis-ui.log"
            log_fh = open(log_path, "a", encoding="utf-8")
        except OSError as exc:
            log.error("Cannot open restart log: %s", exc)
            log_fh = subprocess.DEVNULL

        my_pid = os.getpid()
        try:
            if sys.platform == "win32":
                helper = log_dir / "jarvis-restart-once.cmd"
                helper.write_text(
                    build_restart_wait_cmd(root, my_pid), encoding="ascii", errors="replace"
                )
                log.info(
                    "Restarting HUD after PID %s exits (helper=%s)",
                    my_pid,
                    helper,
                )
                subprocess.Popen(
                    ["cmd.exe", "/c", str(helper)],
                    cwd=str(root),
                    stdout=log_fh,
                    stderr=log_fh,
                    stdin=subprocess.DEVNULL,
                    env=env,
                    close_fds=True,
                    **popen_hide,
                )
            else:
                # POSIX: wait for our PID, then relaunch (no second concurrent HUD).
                launch = _hud_launch_argv(root)
                wait_script = (
                    f"while kill -0 {my_pid} 2>/dev/null; do sleep 0.4; done; "
                    f"sleep 0.6; cd {shlex.quote(str(root))} && exec "
                    + " ".join(shlex.quote(a) for a in launch)
                )
                log.info("Restarting HUD after PID %s exits (sh)", my_pid)
                subprocess.Popen(
                    ["/bin/sh", "-c", wait_script],
                    cwd=str(root),
                    stdout=log_fh,
                    stderr=log_fh,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    env=env,
                    close_fds=True,
                )
        except Exception as exc:
            log.error("Failed to schedule HUD relaunch: %s", exc)
            return
        # Hard exit NOW — waiter above launches only after this process is gone.
        os._exit(0)

    timer = threading.Timer(delay_sec, _restart)
    timer.daemon = True
    timer.start()
