"""Desktop shortcut installer — logic tests (no Windows / wscript required)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import jarvis.desktop.shortcut as shortcut


def test_desktop_dir_prefers_onedrive_when_present(tmp_path, monkeypatch):
    home = tmp_path / "User"
    home.mkdir()
    plain = home / "Desktop"
    plain.mkdir()
    od = tmp_path / "OneDrive"
    od_desktop = od / "Desktop"
    od_desktop.mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("OneDrive", str(od))
    assert shortcut.desktop_dir() == od_desktop


def test_desktop_dir_falls_back_to_userprofile(tmp_path, monkeypatch):
    home = tmp_path / "User"
    desk = home / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("OneDrive", raising=False)
    monkeypatch.delenv("OneDriveConsumer", raising=False)
    monkeypatch.delenv("OneDriveCommercial", raising=False)
    assert shortcut.desktop_dir() == desk


def test_build_shortcut_vbs_targets_wscript_and_quits():
    text = shortcut.build_shortcut_vbs(
        shortcut=Path(r"C:\Users\f\Desktop\JARVIS.lnk"),
        launch_vbs=Path(r"C:\repo\scripts\windows\launch-jarvis.vbs"),
        ico=Path(r"C:\repo\scripts\windows\jarvis.ico"),
        working_directory=Path(r"C:\repo"),
        wscript_exe=r"C:\Windows\System32\wscript.exe",
    )
    assert "CreateObject(\"WScript.Shell\")" in text
    assert "wscript.exe" in text.lower()
    assert "launch-jarvis.vbs" in text
    assert "WScript.Quit 0" in text
    assert 'sc.Arguments = "//Nologo' in text
    assert "powershell" not in text.lower()
    # ASCII only (PowerShell / WScript safe)
    assert all(ord(c) < 128 for c in text)


def test_build_shortcut_vbs_escapes_quotes():
    text = shortcut.build_shortcut_vbs(
        shortcut=Path(r'C:\weird"path\JARVIS.lnk'),
        launch_vbs=Path(r"C:\repo\launch-jarvis.vbs"),
        ico=Path(r"C:\repo\jarvis.ico"),
        working_directory=Path(r"C:\repo"),
        wscript_exe=r"C:\Windows\System32\wscript.exe",
    )
    assert '""path' in text


def test_install_ps1_uses_com_not_wscript_exitcode():
    """Regression: GUI wscript leaves $LASTEXITCODE $null; ($null -ne 0) is true."""
    ps1 = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "install-desktop-shortcut.ps1"
    )
    text = ps1.read_text(encoding="ascii")
    assert "New-Object -ComObject WScript.Shell" in text
    assert "CreateShortcut" in text
    assert "Test-Path -LiteralPath $LnkPath" in text
    # Must not gate on wscript exit codes (the PR14 regression).
    assert "VBS shortcut installer failed" not in text
    assert "if ($LASTEXITCODE" not in text
    assert "& $wscript" not in text


def test_install_vbs_has_silent_and_quit():
    vbs = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "windows"
        / "install-desktop-shortcut.vbs"
    )
    text = vbs.read_text(encoding="ascii")
    assert "silent" in text.lower()
    assert "WScript.Quit 0" in text
    assert "WScript.Quit 1" in text
    assert "SpecialFolders(\"Desktop\")" in text
    assert "wscript.exe" in text.lower()
    assert "CreateShortcut" in text


def test_install_via_com_treats_lnk_as_success(tmp_path, monkeypatch):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    lnk = desk / "JARVIS.lnk"
    monkeypatch.setattr(shortcut, "desktop_dir", lambda: desk)
    monkeypatch.setattr(shortcut, "_wscript_exe", lambda: "wscript.exe")

    def fake_run(*_args, **_kwargs):
        lnk.write_bytes(b"lnk")
        return MagicMock(returncode=None, stderr="", stdout="")

    monkeypatch.setattr(shortcut.subprocess, "run", fake_run)
    root = tmp_path / "repo"
    root.mkdir()
    result = shortcut._install_via_com(
        tmp_path / "launch-jarvis.vbs",
        tmp_path / "jarvis.ico",
        root,
    )
    assert result["ok"] is True
    assert result["shortcut"] == str(lnk)


def test_install_via_com_fails_without_lnk(tmp_path, monkeypatch):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    monkeypatch.setattr(shortcut, "desktop_dir", lambda: desk)
    monkeypatch.setattr(shortcut, "_wscript_exe", lambda: "wscript.exe")
    monkeypatch.setattr(
        shortcut.subprocess,
        "run",
        lambda *_a, **_k: MagicMock(returncode=1, stderr="boom", stdout=""),
    )
    root = tmp_path / "repo"
    root.mkdir()
    result = shortcut._install_via_com(
        tmp_path / "launch-jarvis.vbs",
        tmp_path / "jarvis.ico",
        root,
    )
    assert result["ok"] is False
    assert "boom" in result["message"]


def test_install_via_vbs_passes_silent_and_trusts_lnk(tmp_path, monkeypatch):
    desk = tmp_path / "Desktop"
    desk.mkdir()
    lnk = desk / "JARVIS.lnk"
    monkeypatch.setattr(shortcut, "desktop_dir", lambda: desk)
    monkeypatch.setattr(shortcut, "_wscript_exe", lambda: "wscript.exe")
    seen: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        seen.append(list(cmd))
        lnk.write_bytes(b"lnk")
        return MagicMock(returncode=None, stderr="", stdout="")

    monkeypatch.setattr(shortcut.subprocess, "run", fake_run)
    result = shortcut._install_via_vbs(tmp_path / "install.vbs", tmp_path)
    assert result["ok"] is True
    assert seen and seen[0][-1] == "silent"


def test_install_desktop_shortcut_non_windows(tmp_path):
    # Use real repo scripts so required files exist.
    result = shortcut.install_desktop_shortcut()
    if shortcut.sys.platform == "win32":
        # On Windows this would try wscript; skip assertion shape.
        assert "ok" in result
    else:
        assert result["ok"] is False
        assert "Windows-only" in result["message"]


def test_install_desktop_shortcut_missing_files(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(shortcut, "windows_scripts_dir", lambda root=None: empty)
    monkeypatch.setattr(
        shortcut,
        "launcher_paths",
        lambda root=None: {
            "bat": empty / "missing.bat",
            "vbs": empty / "missing.vbs",
            "ico": empty / "missing.ico",
            "install_vbs": empty / "missing-install.vbs",
            "install_ps1": empty / "missing.ps1",
        },
    )
    result = shortcut.install_desktop_shortcut(empty)
    assert result["ok"] is False
    assert "Missing launcher files" in result["message"]
