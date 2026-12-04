' Menjalankan jaga_bot.ps1 tanpa jendela HANYA jika heartbeat bot hilang/basi (>120 dtk).
' Saat bot sehat: selesai <2 ms tanpa PowerShell/WMI (anti lag/FPS drop saat main game).
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
detak = folder & "\log\bot_hidup.txt"
If fso.FileExists(detak) Then
    umur = DateDiff("s", fso.GetFile(detak).DateLastModified, Now)
    If umur >= 0 And umur < 120 Then WScript.Quit 0
End If
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & folder & "\jaga_bot.ps1""", 0, False
