@echo off
setlocal
rem Launch JARVIS HUD from the repo venv (double-click / Desktop shortcut).
set "SCRIPT_DIR=%~dp0"
rem scripts\windows -> repo root
for %%I in ("%SCRIPT_DIR%\..\..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"

if not exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
  echo JARVIS: missing .venv. Run first-time setup from README / docs\desktop.md
  echo Expected: %REPO_ROOT%\.venv\Scripts\python.exe
  pause
  exit /b 1
)

"%REPO_ROOT%\.venv\Scripts\python.exe" -m jarvis.cli ui
set "EC=%ERRORLEVEL%"
if not "%EC%"=="0" (
  echo JARVIS exited with code %EC%
  pause
)
exit /b %EC%
