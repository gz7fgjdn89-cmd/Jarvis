@echo off
setlocal EnableExtensions
rem Launch JARVIS HUD from the repo venv (double-click / Desktop shortcut).
rem Keep this file ASCII-only (cmd / WScript safe - no PowerShell required).
set "SCRIPT_DIR=%~dp0"
rem scripts\windows -> repo root
for %%I in ("%SCRIPT_DIR%\..\..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"

rem Ensure git is findable when launched from a minimal WScript environment.
if exist "%ProgramFiles%\Git\cmd\git.exe" set "PATH=%ProgramFiles%\Git\cmd;%PATH%"
if exist "%ProgramFiles%\Git\bin\git.exe" set "PATH=%ProgramFiles%\Git\bin;%PATH%"
if exist "%ProgramFiles(x86)%\Git\cmd\git.exe" set "PATH=%ProgramFiles(x86)%\Git\cmd;%PATH%"
if exist "%ProgramFiles(x86)%\Git\bin\git.exe" set "PATH=%ProgramFiles(x86)%\Git\bin;%PATH%"
if exist "%LocalAppData%\Programs\Git\cmd\git.exe" set "PATH=%LocalAppData%\Programs\Git\cmd;%PATH%"
if exist "%LocalAppData%\Programs\Git\bin\git.exe" set "PATH=%LocalAppData%\Programs\Git\bin;%PATH%"

if not exist "%REPO_ROOT%\out" mkdir "%REPO_ROOT%\out"
set "LAUNCH_LOG=%REPO_ROOT%\out\jarvis-launch.log"
echo [%DATE% %TIME%] launch start REPO=%REPO_ROOT%>> "%LAUNCH_LOG%"

if not exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
  echo JARVIS: missing .venv. Run first-time setup from README / docs\desktop.md
  echo Expected: %REPO_ROOT%\.venv\Scripts\python.exe
  echo [%DATE% %TIME%] missing venv>> "%LAUNCH_LOG%"
  pause
  exit /b 1
)

rem Prefer pythonw for GUI when present (no extra console). Fall back to python.exe.
set "PYW=%REPO_ROOT%\.venv\Scripts\pythonw.exe"
set "PY=%REPO_ROOT%\.venv\Scripts\python.exe"
if exist "%PYW%" (
  set "RUNNER=%PYW%"
) else (
  set "RUNNER=%PY%"
)

echo [%DATE% %TIME%] using %RUNNER%>> "%LAUNCH_LOG%"
where git >> "%LAUNCH_LOG%" 2>&1

rem Stale Desktop .lnk diagnosis: prove which checkout + editable install this icon runs.
echo [%DATE% %TIME%] identity probe>> "%LAUNCH_LOG%"
"%PY%" -c "import jarvis,sys; from pathlib import Path; print('jarvis', jarvis.__file__); print('exe', sys.executable); print('version', getattr(jarvis,'__version__','?'))" >> "%LAUNCH_LOG%" 2>&1
git -C "%REPO_ROOT%" rev-parse --short HEAD >> "%LAUNCH_LOG%" 2>&1

rem Ensure sounddevice + SpeechRecognition after a plain git pull (no HUD Update).
rem Uses console python.exe so pip output lands in the launch log (never pythonw).
echo [%DATE% %TIME%] ensure speech deps>> "%LAUNCH_LOG%"
"%PY%" -m jarvis.desktop.deps >> "%LAUNCH_LOG%" 2>&1
if not "%ERRORLEVEL%"=="0" (
  echo [%DATE% %TIME%] speech deps ensure failed - HUD will still open; mic may stub>> "%LAUNCH_LOG%"
)

"%RUNNER%" -m jarvis.cli ui >> "%LAUNCH_LOG%" 2>&1
set "EC=%ERRORLEVEL%"
echo [%DATE% %TIME%] exit code %EC%>> "%LAUNCH_LOG%"

if not "%EC%"=="0" (
  echo JARVIS exited with code %EC%
  echo See log: %LAUNCH_LOG%
  rem If pythonw failed silently, retry once with python.exe so the user sees errors.
  if /I not "%RUNNER%"=="%PY%" (
    echo Retrying with python.exe...
    echo [%DATE% %TIME%] retry with python.exe>> "%LAUNCH_LOG%"
    "%PY%" -m jarvis.cli ui
    set "EC=%ERRORLEVEL%"
  )
  if not "%EC%"=="0" pause
)
exit /b %EC%
