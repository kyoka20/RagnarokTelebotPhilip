' Menyalakan bot tanpa jendela apa pun (tidak ada di taskbar). Ditulis otomatis oleh bot (sembunyi.py).
' Cek bot jalan: kirim /status di Telegram. Matikan: /matikan ya atau 9_matikan_bot.bat
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = folder
sh.Run "cmd.exe /c """"" & folder & "\jalan_diam.bat""""", 0, False
