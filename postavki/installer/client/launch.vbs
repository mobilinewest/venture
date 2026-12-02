' Starts the accounting app without a console window. /change -> enter server address manually, /tray -> start hidden in the tray.
Set fso = CreateObject("Scripting.FileSystemObject")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
arg = ""
If WScript.Arguments.Count > 0 Then
  If LCase(WScript.Arguments(0)) = "/change" Then arg = " -Change"
  If LCase(WScript.Arguments(0)) = "/tray" Then arg = " -Tray"
End If
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & dir & "\launch.ps1""" & arg, 0, False
