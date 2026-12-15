' Silent launcher: no console flash when double-clicking the Desktop shortcut.
Option Explicit
Dim sh, fso, scriptDir, bat
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
bat = scriptDir & "\launch-jarvis.bat"
' 0 = hidden window
sh.Run """" & bat & """", 0, False
