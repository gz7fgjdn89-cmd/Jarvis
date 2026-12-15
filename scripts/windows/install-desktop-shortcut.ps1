# Optional legacy installer. Prefer the VBS (no PowerShell):
#   scripts\windows\install-desktop-shortcut.vbs
#   or: jarvis install-shortcut
# Keep this file ASCII-only (PowerShell 5.1 safe).

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$VbsInstaller = Join-Path $ScriptDir "install-desktop-shortcut.vbs"
if (-not (Test-Path $VbsInstaller)) {
    throw "Missing VBS installer: $VbsInstaller"
}
# Delegate to WScript so behavior matches jarvis install-shortcut.
$wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
& $wscript //Nologo $VbsInstaller
if ($LASTEXITCODE -ne 0) {
    throw "VBS shortcut installer failed with exit $LASTEXITCODE"
}
