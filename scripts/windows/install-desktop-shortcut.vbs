' Create Desktop "JARVIS.lnk" without PowerShell (WScript.Shell COM).
' Double-click once after clone + venv, or: jarvis install-shortcut
' Optional arg: silent  (no MsgBox; always WScript.Quit with a code)
Option Explicit
Dim sh, fso, scriptDir, repoRoot, launchVbs, ico, bat, desktop, lnk, sc, py
Dim wscriptExe, silent, arg0
On Error Resume Next

silent = False
If WScript.Arguments.Count > 0 Then
  arg0 = LCase(Trim(WScript.Arguments(0)))
  If arg0 = "silent" Or arg0 = "/silent" Or arg0 = "-silent" Then
    silent = True
  End If
End If

Set sh = CreateObject("WScript.Shell")
If Err.Number <> 0 Then
  Fail "CreateObject WScript.Shell failed: " & Err.Description
End If
Set fso = CreateObject("Scripting.FileSystemObject")
If Err.Number <> 0 Then
  Fail "CreateObject FileSystemObject failed: " & Err.Description
End If

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
repoRoot = fso.GetAbsolutePathName(scriptDir & "\..\..")
launchVbs = scriptDir & "\launch-jarvis.vbs"
ico = scriptDir & "\jarvis.ico"
bat = scriptDir & "\launch-jarvis.bat"
wscriptExe = sh.ExpandEnvironmentStrings("%SystemRoot%\System32\wscript.exe")

If Not fso.FileExists(launchVbs) Then Fail "Missing launcher: " & launchVbs
If Not fso.FileExists(bat) Then Fail "Missing launcher: " & bat
If Not fso.FileExists(ico) Then Fail "Missing icon: " & ico
If Not fso.FileExists(wscriptExe) Then Fail "Missing wscript.exe: " & wscriptExe

py = repoRoot & "\.venv\Scripts\python.exe"
If Not fso.FileExists(py) Then
  Warn "No .venv yet at " & py & vbCrLf & _
    "Create the venv and pip install -e .[windows] before launching."
End If

desktop = sh.SpecialFolders("Desktop")
If Len(Trim(desktop)) = 0 Then Fail "Could not resolve Desktop folder"
If Not fso.FolderExists(desktop) Then
  fso.CreateFolder desktop
  If Err.Number <> 0 Then Fail "Could not create Desktop folder: " & desktop
End If

lnk = desktop & "\JARVIS.lnk"
Err.Clear
Set sc = sh.CreateShortcut(lnk)
If Err.Number <> 0 Then Fail "CreateShortcut failed: " & Err.Description
sc.TargetPath = wscriptExe
sc.Arguments = "//Nologo """ & launchVbs & """"
sc.WorkingDirectory = repoRoot
sc.WindowStyle = 7
sc.Description = "JARVIS HUD"
sc.IconLocation = ico & ",0"
sc.Save
If Err.Number <> 0 Then Fail "Shortcut.Save failed: " & Err.Description
If Not fso.FileExists(lnk) Then Fail "Shortcut was not created at " & lnk

If Not silent Then
  MsgBox "Desktop shortcut created:" & vbCrLf & lnk & vbCrLf & vbCrLf & _
    "Double-click JARVIS on the Desktop to open the HUD.", 64, "JARVIS"
End If
WScript.Quit 0

Sub Warn(msg)
  If Not silent Then
    MsgBox msg, 48, "JARVIS"
  End If
End Sub

Sub Fail(msg)
  ' Do not WScript.Echo here: under wscript.exe Echo is another MsgBox.
  If Not silent Then
    MsgBox msg, 16, "JARVIS"
  End If
  WScript.Quit 1
End Sub
