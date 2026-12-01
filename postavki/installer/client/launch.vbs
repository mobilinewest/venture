' Starts the accounting app without a console window. /change -> enter server address manually.
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
arg = ""
If WScript.Arguments.Count > 0 Then
  If LCase(WScript.Arguments(0)) = "/change" Then arg = " -Change"
End If
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & dir & "\launch.ps1""" & arg, 0, False
