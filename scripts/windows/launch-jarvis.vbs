' Silent launcher: no console flash when double-clicking the Desktop shortcut.
' Prepends common Git for Windows dirs so HUD Update works even if PATH is bare.
Option Explicit
Dim sh, fso, scriptDir, bat, pathNow, gitDirs, i, d
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
bat = scriptDir & "\launch-jarvis.bat"

pathNow = sh.Environment("PROCESS").Item("PATH")
gitDirs = Array( _
  sh.ExpandEnvironmentStrings("%ProgramFiles%\Git\cmd"), _
  sh.ExpandEnvironmentStrings("%ProgramFiles%\Git\bin"), _
  sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%\Git\cmd"), _
  sh.ExpandEnvironmentStrings("%ProgramFiles(x86)%\Git\bin"), _
  sh.ExpandEnvironmentStrings("%LocalAppData%\Programs\Git\cmd"), _
  sh.ExpandEnvironmentStrings("%LocalAppData%\Programs\Git\bin") _
)
For i = 0 To UBound(gitDirs)
  d = gitDirs(i)
  If fso.FolderExists(d) Then
    pathNow = d & ";" & pathNow
  End If
Next
sh.Environment("PROCESS").Item("PATH") = pathNow

' 0 = hidden window
sh.Run """" & bat & """", 0, False
