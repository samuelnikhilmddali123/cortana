Option Explicit

Dim WshShell
Dim Fso
Dim ScriptDirectory
Dim BatchPath
Dim Command

Set WshShell = CreateObject("WScript.Shell")
Set Fso = CreateObject("Scripting.FileSystemObject")

ScriptDirectory = Fso.GetParentFolderName(WScript.ScriptFullName)
BatchPath = Fso.BuildPath(ScriptDirectory, "cortana.bat")

If Not Fso.FileExists(BatchPath) Then
    WScript.Quit 1
End If

Command = Chr(34) & BatchPath & Chr(34)
WshShell.Run Command, 0, False

Set WshShell = Nothing
Set Fso = Nothing
