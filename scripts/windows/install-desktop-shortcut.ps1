# Creates Desktop "JARVIS.lnk" via WScript.Shell COM (pure PowerShell).
# Prefer day-to-day: jarvis install-shortcut  OR  double-click
#   scripts\windows\install-desktop-shortcut.vbs
# Keep this file ASCII-only (PowerShell 5.1 safe).
#
# Note: do not gate success on wscript.exe $LASTEXITCODE - GUI subsystem
# apps often leave it $null, and ($null -ne 0) is $true in PowerShell.

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..\..")).Path
$LaunchVbs = Join-Path $ScriptDir "launch-jarvis.vbs"
$Ico = Join-Path $ScriptDir "jarvis.ico"
$Bat = Join-Path $ScriptDir "launch-jarvis.bat"
$Wscript = Join-Path $env:SystemRoot "System32\wscript.exe"

foreach ($p in @($LaunchVbs, $Ico, $Bat, $Wscript)) {
    if (-not (Test-Path -LiteralPath $p)) {
        throw "Missing required file: $p"
    }
}

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    Write-Warning "No .venv yet at $Python - create the venv and pip install -e '.[windows]' before launching."
}

$Desktop = [Environment]::GetFolderPath("Desktop")
if ([string]::IsNullOrWhiteSpace($Desktop)) {
    throw "Could not resolve Desktop folder"
}
if (-not (Test-Path -LiteralPath $Desktop)) {
    New-Item -ItemType Directory -Path $Desktop -Force | Out-Null
}

$LnkPath = Join-Path $Desktop "JARVIS.lnk"
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($LnkPath)
$Shortcut.TargetPath = $Wscript
$Shortcut.Arguments = "//Nologo `"$LaunchVbs`""
$Shortcut.WorkingDirectory = $RepoRoot
$Shortcut.WindowStyle = 7
$Shortcut.Description = "JARVIS HUD"
$Shortcut.IconLocation = "$Ico,0"
$Shortcut.Save()

if (-not (Test-Path -LiteralPath $LnkPath)) {
    throw "Shortcut was not created at $LnkPath"
}

Write-Host "Desktop shortcut created: $LnkPath"
Write-Host "Double-click JARVIS on the Desktop to open the HUD."
