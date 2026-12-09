' Double-click this file: launch GUI with pythonw.exe (no console window).
' Paths are resolved at runtime relative to this script / from PATH.
Option Explicit
Dim WshShell, fso, here, script, pyw, pyDir

Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

here = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(here, "charge_gui.py")
WshShell.CurrentDirectory = here

If Not fso.FileExists(script) Then
    MsgBox "charge_gui.py not found next to this launcher.", 16, "Charge assistant"
    WScript.Quit 1
End If

' 1) pythonw.exe next to the python.exe registered in HKCU
pyw = ""
On Error Resume Next
pyDir = WshShell.RegRead("HKCU\Software\Python\PythonCore\3.14\InstallPath\")
If Err.Number = 0 Then
    If Right(pyDir, 1) <> "\" Then pyDir = pyDir & "\"
    pyw = pyDir & "pythonw.exe"
    If Not fso.FileExists(pyw) Then pyw = ""
End If
Err.Clear
On Error GoTo 0

' 2) common user-install location
If pyw = "" Then
    pyw = WshShell.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python\Python314\pythonw.exe")
    If Not fso.FileExists(pyw) Then pyw = ""
End If

' 3) fall back to PATH resolution
If pyw = "" Then pyw = "pythonw.exe"

WshShell.Run """" & pyw & """ """ & script & """", 0, False
