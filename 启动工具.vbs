' SR-Outpaint-Tool launcher (no console window).
' Reads python_path.txt in the same folder, falls back to pythonw on PATH.
Option Explicit

Dim fso, sh, base, cfg, py, line
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh  = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base

py = ""
cfg = base & "\python_path.txt"
If fso.FileExists(cfg) Then
    Dim f, ts
    Set f = fso.OpenTextFile(cfg, 1)
    Do While Not f.AtEndOfStream
        line = Trim(f.ReadLine)
        If Len(line) > 0 Then
            py = line
            Exit Do
        End If
    Loop
    f.Close
End If

If py = "" Then py = "pythonw.exe"
If Not fso.FileExists(py) And InStr(py, "\") > 0 Then py = "pythonw.exe"

If Not fso.FileExists(base & "\main.py") Then
    MsgBox "main.py not found. Please put this file next to main.py.", 16, "SR Outpaint Tool"
    WScript.Quit 1
End If

On Error Resume Next
sh.Run """" & py & """ """ & base & "\main.py""", 0, False
If Err.Number <> 0 Then
    Err.Clear
    sh.Run "pyw -3 """ & base & "\main.py""", 0, False
End If
If Err.Number <> 0 Then
    MsgBox "Failed to start: no usable Python found (pythonw.exe)." & vbCrLf & _
           "Install Python 3.10+ or write the full pythonw.exe path into python_path.txt.", 16, "SR Outpaint Tool"
End If
