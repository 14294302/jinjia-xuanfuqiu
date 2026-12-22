Option Explicit
Dim fso, wsh, base, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
Set wsh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
wsh.CurrentDirectory = base
cmd = "pythonw.exe """ & base & "\main.py"""
On Error Resume Next
wsh.Run cmd, 0, False
If Err.Number <> 0 Then
    MsgBox "Could not start Gold Pet. Check that Python 3.10+ is installed and on PATH. " & Err.Description, 16, "Gold Pet"
End If
