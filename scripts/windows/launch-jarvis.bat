@echo off
setlocal
rem Launch JARVIS HUD from the repo venv (double-click / Desktop shortcut).
rem Keep this file ASCII-only (PowerShell 5.1 / cmd safe).
set "SCRIPT_DIR=%~dp0"
rem scripts\windows -> repo root
for %%I in ("%SCRIPT_DIR%\..\..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"

if not exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
  echo JARVIS: missing .venv. Run first-time setup from README / docs\desktop.md
  echo Expected: %REPO_ROOT%\.venv\Scripts\python.exe
  pause
  exit /b 1
)

rem Prefer pythonw for GUI when present (no extra console). Fall back to python.exe.
set "PY=%REPO_ROOT%\.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=%REPO_ROOT%\.venv\Scripts\python.exe"

"%PY%" -m jarvis.cli ui
set "EC=%ERRORLEVEL%"
if not "%EC%"=="0" (
  echo JARVIS exited with code %EC%
  pause
)
exit /b %EC%
