from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Sequence

from jarvis.desktop.updater import (
    apply_updates,
    build_restart_wait_cmd,
    check_updates,
    console_python,
    gui_python,
    working_tree_dirty,
)


class FakeGit:
    """Minimal scripted git/pip runner for updater unit tests."""

    def __init__(self) -> None:
        self.dirty = False
        self.behind = 0
        self.ahead = 0
        self.local = "aaa111"
        self.remote = "bbb222"
        self.fetch_ok = True
        self.pull_ok = True
        self.pip_ok = True
        self.calls: list[list[str]] = []

    def __call__(self, cmd: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(cmd))
        args = list(cmd)
        if args[:1] == ["git"]:
            return self._git(args[1:])
        if args[:3] == [args[0], "-m", "pip"]:
            code = 0 if self.pip_ok else 1
            return subprocess.CompletedProcess(args, code, stdout="ok", stderr="")
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="unknown")

    def _out(self, code: int, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git"], code, stdout=stdout, stderr=stderr)

    def _git(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        if args[:2] == ["rev-parse", "--is-inside-work-tree"]:
            return self._out(0, "true\n")
        if args[:1] == ["status"] and "--porcelain" in args:
            return self._out(0, " M file\n" if self.dirty else "")
        if args[:1] == ["fetch"]:
            return self._out(0 if self.fetch_ok else 1, "", "" if self.fetch_ok else "network")
        if args[:2] == ["rev-parse", "HEAD"]:
            return self._out(0, self.local + "\n")
        if args[:1] == ["rev-parse"] and args[1].startswith("origin/"):
            return self._out(0, self.remote + "\n")
        if args[:2] == ["rev-list", "--count"] and args[2].startswith("HEAD.."):
            return self._out(0, f"{self.behind}\n")
        if args[:2] == ["rev-list", "--count"] and args[2].endswith("..HEAD"):
            return self._out(0, f"{self.ahead}\n")
        if args[:1] == ["pull"]:
            if self.pull_ok:
                self.local = self.remote
                self.behind = 0
                return self._out(0, "Updating\n")
            return self._out(1, "", "conflict")
        return self._out(1, "", f"unhandled: {args}")


def test_check_updates_up_to_date(tmp_path: Path):
    fake = FakeGit()
    fake.behind = 0
    result = check_updates(tmp_path, run=fake)
    assert result["ok"] is True
    assert result["behind"] is False
    assert result["dirty"] is False
    assert "up to date" in result["message"].lower()


def test_check_updates_behind_and_dirty(tmp_path: Path):
    fake = FakeGit()
    fake.behind = 3
    fake.dirty = True
    result = check_updates(tmp_path, run=fake)
    assert result["ok"] is True
    assert result["behind"] is True
    assert result["dirty"] is True
    assert result["needs_confirm"] is True


def test_apply_refuses_dirty_without_confirm(tmp_path: Path):
    fake = FakeGit()
    fake.behind = 2
    fake.dirty = True
    result = apply_updates(tmp_path, run=fake, confirm_dirty=False)
    assert result["ok"] is False
    assert result["needs_confirm"] is True
    assert result["updated"] is False
    assert not any(c[:2] == ["git", "pull"] for c in fake.calls)


def test_apply_pulls_and_reinstalls_when_clean(tmp_path: Path):
    fake = FakeGit()
    fake.behind = 1
    fake.dirty = False
    result = apply_updates(tmp_path, run=fake, extras="windows", python="python")
    assert result["ok"] is True
    assert result["updated"] is True
    assert result["reinstalled"] is True
    assert any(c[:2] == ["git", "pull"] for c in fake.calls)
    assert any("-m" in c and "pip" in c for c in fake.calls)


def test_apply_with_confirm_dirty_still_no_hard_reset(tmp_path: Path):
    fake = FakeGit()
    fake.behind = 1
    fake.dirty = True
    result = apply_updates(tmp_path, run=fake, confirm_dirty=True, python="python")
    assert result["ok"] is True
    assert result["updated"] is True
    # Never uses reset --hard
    assert not any("reset" in c for c in fake.calls)


def test_working_tree_dirty_helper(tmp_path: Path):
    fake = FakeGit()
    fake.dirty = False
    assert working_tree_dirty(tmp_path, run=fake) is False
    fake.dirty = True
    assert working_tree_dirty(tmp_path, run=fake) is True


def test_console_python_prefers_python_exe_over_pythonw(tmp_path: Path, monkeypatch):
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    py = scripts / "python.exe"
    pyw = scripts / "pythonw.exe"
    py.write_text("", encoding="utf-8")
    pyw.write_text("", encoding="utf-8")
    monkeypatch.setattr("jarvis.desktop.updater.sys.platform", "win32")
    assert Path(console_python(str(pyw))).name.lower() == "python.exe"
    assert Path(console_python(str(py))).name.lower() == "python.exe"


def test_gui_python_prefers_pythonw(tmp_path: Path, monkeypatch):
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    py = scripts / "python.exe"
    pyw = scripts / "pythonw.exe"
    py.write_text("", encoding="utf-8")
    pyw.write_text("", encoding="utf-8")
    monkeypatch.setattr("jarvis.desktop.updater.sys.platform", "win32")
    assert Path(gui_python(str(py))).name.lower() == "pythonw.exe"


def test_apply_uses_console_python_not_pythonw(tmp_path: Path, monkeypatch):
    fake = FakeGit()
    fake.behind = 1
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    py = scripts / "python.exe"
    pyw = scripts / "pythonw.exe"
    py.write_text("", encoding="utf-8")
    pyw.write_text("", encoding="utf-8")
    monkeypatch.setattr("jarvis.desktop.updater.sys.platform", "win32")
    result = apply_updates(tmp_path, run=fake, extras="windows", python=str(pyw))
    assert result["ok"] is True
    pip_calls = [c for c in fake.calls if len(c) >= 3 and c[1] == "-m" and c[2] == "pip"]
    assert pip_calls
    assert Path(pip_calls[0][0]).name.lower() == "python.exe"


def test_build_restart_wait_cmd_waits_for_old_pid(tmp_path: Path, monkeypatch):
    """Update restart must not launch a second HUD until the old PID is gone."""
    monkeypatch.setattr("jarvis.desktop.updater.sys.platform", "win32")
    scripts = tmp_path / "scripts" / "windows"
    scripts.mkdir(parents=True)
    vbs = scripts / "launch-jarvis.vbs"
    vbs.write_text("' launch\r\n", encoding="ascii")
    text = build_restart_wait_cmd(tmp_path, old_pid=4242)
    assert "4242" in text
    assert "tasklist" in text
    assert ":wait" in text
    assert "launch-jarvis.vbs" in text
    assert "wscript" in text.lower()
    # Must not start HUD before the wait loop.
    wait_idx = text.index(":wait")
    launch_idx = text.index(":launch")
    assert wait_idx < launch_idx
