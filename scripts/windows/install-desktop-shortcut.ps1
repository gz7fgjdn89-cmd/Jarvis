# Creates a Desktop "JARVIS" shortcut that launches the HUD (silent VBS).
# Run once after clone + venv setup:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\install-desktop-shortcut.ps1

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..\..")).Path
$Vbs = Join-Path $ScriptDir "launch-jarvis.vbs"
$Ico = Join-Path $ScriptDir "jarvis.ico"
$Bat = Join-Path $ScriptDir "launch-jarvis.bat"

foreach ($p in @($Vbs, $Ico, $Bat)) {
    if (-not (Test-Path $p)) {
        throw "Missing required file: $p"
    }
}

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Warning "No .venv yet at $Python — create the venv and pip install -e `".[windows]` before launching."
}

$Desktop = [Environment]::GetFolderPath("Desktop")
$LnkPath = Join-Path $Desktop "JARVIS.lnk"
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($LnkPath)
$Shortcut.TargetPath = $Vbs
$Shortcut.WorkingDirectory = $RepoRoot
$Shortcut.WindowStyle = 7
$Shortcut.Description = "JARVIS HUD"
$Shortcut.IconLocation = "$Ico,0"
$Shortcut.Save()

Write-Host "Desktop shortcut created: $LnkPath"
Write-Host "Double-click JARVIS on the Desktop to open the HUD."
