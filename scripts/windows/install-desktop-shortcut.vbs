' Create Desktop "JARVIS.lnk" without PowerShell (WScript.Shell COM).
' Double-click this file once after clone + venv, or run: jarvis install-shortcut
Option Explicit
Dim sh, fso, scriptDir, repoRoot, vbs, ico, bat, desktop, lnk, sc, py
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoRoot = fso.GetAbsolutePathName(scriptDir & "\..\..")
vbs = scriptDir & "\launch-jarvis.vbs"
ico = scriptDir & "\jarvis.ico"
bat = scriptDir & "\launch-jarvis.bat"

If Not fso.FileExists(vbs) Then
  MsgBox "Missing launcher: " & vbs, 16, "JARVIS"
  WScript.Quit 1
End If
If Not fso.FileExists(bat) Then
  MsgBox "Missing launcher: " & bat, 16, "JARVIS"
  WScript.Quit 1
End If
If Not fso.FileExists(ico) Then
  MsgBox "Missing icon: " & ico, 16, "JARVIS"
  WScript.Quit 1
End If

py = repoRoot & "\.venv\Scripts\python.exe"
If Not fso.FileExists(py) Then
  MsgBox "No .venv yet at " & py & vbCrLf & _
    "Create the venv and pip install -e .[windows] before launching.", 48, "JARVIS"
End If

desktop = sh.SpecialFolders("Desktop")
lnk = desktop & "\JARVIS.lnk"
Set sc = sh.CreateShortcut(lnk)
sc.TargetPath = vbs
sc.WorkingDirectory = repoRoot
sc.WindowStyle = 7
sc.Description = "JARVIS HUD"
sc.IconLocation = ico & ",0"
sc.Save

MsgBox "Desktop shortcut created:" & vbCrLf & lnk & vbCrLf & vbCrLf & _
  "Double-click JARVIS on the Desktop to open the HUD.", 64, "JARVIS"
