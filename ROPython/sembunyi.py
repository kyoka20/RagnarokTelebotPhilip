"""Mode tersembunyi: bot jalan di belakang layar, tanpa jendela CMD dan tanpa ikon di taskbar.

Cara kerja:
- `jalankan_bot_diam.vbs` menjalankan `jalan_diam.bat` dengan jendela tersembunyi (gaya 0).
  `jalan_diam.bat` = loop nyala-ulang yang sama dengan 4_jalankan_bot.bat, tanpa `pause`.
- Bot dibuka lewat 4_jalankan_bot.bat (jendela kelihatan)? `pindah_kalau_perlu` menutup jendela itu
  dan menyalakan bot lagi lewat vbs (tersembunyi). Jadi cukup sekali update, laptop Philip ikut pindah.
- File .bat/.ps1/.vbs TIDAK ikut auto-update GitHub, jadi isinya ditulis oleh bot sendiri di sini
  (`pasang_berkas`, tiap bot menyala, hanya kalau isinya beda).
- Penjaga (Task Scheduler) diarahkan ke `jaga_bot_diam.vbs` supaya tidak ada kedipan PowerShell tiap 5 menit.

Mematikan mode ini: config.json `"jalan_tersembunyi": false`.
Kalau mau ubah isi bat/vbs/ps1: edit teks di BERKAS di bawah (bukan file .bat-nya langsung).
"""
from __future__ import annotations

import os
import subprocess
import sys

import umum

PENANDA_ENV = "RO_BOT_DIAM"  # di-set oleh jalan_diam.bat
NAMA_TUGAS = "Bot Pemantau DPS"
TANPA_JENDELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

JALAN_DIAM_BAT = r"""@echo off
rem Dijalankan oleh jalankan_bot_diam.vbs dengan jendela TERSEMBUNYI (tidak ada di taskbar).
rem File ini ditulis otomatis oleh bot (sembunyi.py). Jangan diedit di sini.
chcp 65001 >nul
cd /d "%~dp0"
set RO_BOT_DIAM=1
if not exist ".venv\Scripts\python.exe" exit /b 1

:ulang
if exist "BOT_DIMATIKAN.txt" exit /b 0
".venv\Scripts\python.exe" bot.py
if %errorlevel%==0 exit /b 0
if %errorlevel%==2 exit /b 2
timeout /t 10 /nobreak >nul
goto ulang
"""

JALANKAN_DIAM_VBS = '''' Menyalakan bot tanpa jendela apa pun (tidak ada di taskbar). Ditulis otomatis oleh bot (sembunyi.py).
' Cek bot jalan: kirim /status di Telegram. Matikan: /matikan ya atau 9_matikan_bot.bat
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = folder
sh.Run "cmd.exe /c """"" & folder & "\\jalan_diam.bat""""", 0, False
'''

JAGA_DIAM_VBS = '''' Menjalankan jaga_bot.ps1 tanpa jendela HANYA jika heartbeat bot hilang/basi (>120 dtk).
' Saat bot sehat: selesai <2 ms tanpa PowerShell/WMI (anti lag/FPS drop saat main game).
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
detak = folder & "\\log\\bot_hidup.txt"
If fso.FileExists(detak) Then
    umur = DateDiff("s", fso.GetFile(detak).DateLastModified, Now)
    If umur >= 0 And umur < 120 Then WScript.Quit 0
End If
CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & folder & "\\jaga_bot.ps1""", 0, False
'''

_POLA_BOT = ("$_.CommandLine -like '*bot.py*' -or $_.CommandLine -like '*4_jalankan_bot.bat*' "
             "-or $_.CommandLine -like '*jalan_diam.bat*'")

JAGA_BOT_PS1 = r"""# Penjaga bot: dijalankan Windows Task Scheduler (lewat jaga_bot_diam.vbs) saat login dan tiap 5 menit.
# File ini ditulis otomatis oleh bot (sembunyi.py). Jangan diedit di sini.
# - Kalau bot tidak sedang jalan -> bot dinyalakan TERSEMBUNYI (tanpa jendela, tidak ada di taskbar).
# - Pengaman: kalau bot memakai RAM lebih dari 800 MB (normalnya sekitar 50 MB), bot dimatikan
#   lalu langsung dinyalakan lagi, supaya laptop tidak pernah jadi berat.
$folder = $PSScriptRoot
$log = Join-Path $folder 'log\penjaga.log'
$waktu = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

# Sengaja dimatikan (/matikan atau 9_matikan_bot.bat) -> jangan dinyalakan lagi...
# ...KECUALI laptop sudah restart / login ulang sejak dimatikan: maka tanda dihapus & bot menyala lagi.
$tanda = Join-Path $folder 'BOT_DIMATIKAN.txt'
if (Test-Path $tanda) {
    $sesi = Get-Process explorer -ErrorAction SilentlyContinue | Sort-Object StartTime | Select-Object -First 1 -ExpandProperty StartTime
    if (-not $sesi) { $sesi = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime }
    if ((Get-Item $tanda).LastWriteTime -lt $sesi) {
        Remove-Item $tanda -Force -ErrorAction SilentlyContinue
        Add-Content -Path $log -Value "$waktu laptop sudah restart/login ulang sejak /matikan -> bot dinyalakan lagi"
    } else {
        exit
    }
}

$bot = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*bot.py*' }
foreach ($p in $bot) {
    $proses = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    if ($proses -and $proses.WorkingSet64 -gt 800MB) {
        Add-Content -Path $log -Value ("$waktu RAM bot {0:N0} MB (terlalu besar) -> bot dimulai ulang" -f ($proses.WorkingSet64 / 1MB))
        Get-CimInstance Win32_Process | Where-Object {
            POLA
        } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
        break
    }
}

$jalan = Get-CimInstance Win32_Process | Where-Object {
    POLA
}
if (-not $jalan) {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + (Join-Path $folder 'jalankan_bot_diam.vbs') + '"') -WorkingDirectory $folder
    Add-Content -Path $log -Value "$waktu bot tidak jalan -> dinyalakan (tersembunyi)"
}
""".replace("POLA", _POLA_BOT)

MINIMIZE_BAT = r"""@echo off
rem Menyalakan bot TERSEMBUNYI (tanpa jendela, tidak ada di taskbar). Ditulis otomatis oleh bot (sembunyi.py).
cd /d "%~dp0"
start "" wscript.exe "%~dp0jalankan_bot_diam.vbs"
"""

MATIKAN_BAT = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Matikan bot sepenuhnya: penjaga (jaga_bot.ps1) tidak menyalakannya lagi.
rem Menyalakan lagi: buka 4_jalankan_bot.bat (file BOT_DIMATIKAN.txt otomatis terhapus).
rem File ini ditulis otomatis oleh bot (sembunyi.py).
> "BOT_DIMATIKAN.txt" echo Dimatikan manual %date% %time%
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID } | Where-Object { $_.CommandLine -like '*bot.py*' -or $_.CommandLine -like '*4_jalankan_bot.bat*' -or $_.CommandLine -like '*4b_jalankan_bot_minimize.bat*' -or $_.CommandLine -like '*jalan_diam.bat*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
echo [OK] Bot dimatikan dan tidak akan menyala sendiri.
echo Untuk menyalakan lagi: buka 4_jalankan_bot.bat
pause
"""

AUTOSTART_BAT = r"""@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem File ini ditulis otomatis oleh bot (sembunyi.py).
echo Memasang autostart bot (jalan tersembunyi saat login + dicek tiap 5 menit)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$a = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('\"' + '%~dp0jaga_bot_diam.vbs' + '\"') -WorkingDirectory '%~dp0';" ^
  "$t1 = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME;" ^
  "$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5);" ^
  "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2);" ^
  "Register-ScheduledTask -TaskName 'Bot Pemantau DPS' -Action $a -Trigger $t1,$t2 -Settings $s -Description 'Menjaga bot pemantau DPS tetap jalan' -Force | Out-Null"
if errorlevel 1 (
  echo [X] Gagal memasang autostart.
) else (
  echo [OK] Autostart terpasang. Untuk melepas: klik dua kali 7_hapus_autostart.bat
)
pause
"""

# nama file -> isi. 4_jalankan_bot.bat sengaja TIDAK ditulis (bisa sedang berjalan = kacau kalau diedit).
BERKAS = {
    "jalan_diam.bat": JALAN_DIAM_BAT,
    "jalankan_bot_diam.vbs": JALANKAN_DIAM_VBS,
    "jaga_bot_diam.vbs": JAGA_DIAM_VBS,
    "jaga_bot.ps1": JAGA_BOT_PS1,
    "4b_jalankan_bot_minimize.bat": MINIMIZE_BAT,
    "9_matikan_bot.bat": MATIKAN_BAT,
    "6_pasang_autostart.bat": AUTOSTART_BAT,
}


def pasang_berkas(log=None) -> list[str]:
    """Tulis file pembantu kalau isinya beda (akhir baris CRLF). Hasil: daftar file yang ditulis."""
    ditulis = []
    for nama, isi in BERKAS.items():
        data = isi.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")
        path = umum.FOLDER / nama
        try:
            if path.exists() and path.read_bytes() == data:
                continue
            sementara = path.with_name(path.name + ".baru")
            sementara.write_bytes(data)
            os.replace(sementara, path)
            ditulis.append(nama)
        except OSError as e:
            if log:
                log("Gagal menulis %s: %s" % (nama, e))
    return ditulis


def _ps(perintah: str, timeout: int = 30) -> str:
    hasil = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", perintah],
                           capture_output=True, text=True, timeout=timeout, creationflags=TANPA_JENDELA)
    return (hasil.stdout or "").strip()


def arahkan_penjaga(log=None) -> None:
    """Task Scheduler 'Bot Pemantau DPS' lama menjalankan powershell langsung (kedip tiap 5 menit).
    Arahkan ke wscript + jaga_bot_diam.vbs (benar-benar tanpa jendela). Tidak ada tugasnya = dibiarkan."""
    vbs = str(umum.FOLDER / "jaga_bot_diam.vbs").replace("'", "''")
    folder = str(umum.FOLDER).replace("'", "''")
    perintah = (
        f"$t = Get-ScheduledTask -TaskName '{NAMA_TUGAS}' -ErrorAction SilentlyContinue; "
        "if (-not $t) { 'tidak-ada'; exit }; "
        "if ($t.Actions[0].Execute -like '*wscript*') { 'sudah'; exit }; "
        f"$a = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('\"' + '{vbs}' + '\"') -WorkingDirectory '{folder}'; "
        f"Set-ScheduledTask -TaskName '{NAMA_TUGAS}' -Action $a -ErrorAction Stop | Out-Null; 'diubah'"
    )
    try:
        hasil = _ps(perintah)
        if log and hasil == "diubah":
            log("Penjaga Task Scheduler diarahkan ke jaga_bot_diam.vbs (tanpa kedipan jendela).")
    except Exception as e:  # noqa: BLE001
        if log:
            log("Gagal mengarahkan penjaga Task Scheduler: %s" % e)


def _perintah_proses(pid: int) -> str:
    return _ps(f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine")


def pindah_kalau_perlu(cfg: dict, log=None) -> bool:
    """Bot menyala dari 4_jalankan_bot.bat (jendela kelihatan)? Tutup jendela itu, nyalakan lagi tersembunyi.
    True = bot ini harus langsung keluar (penggantinya sudah dinyalakan)."""
    if os.name != "nt" or cfg.get("jalan_tersembunyi", True) is False:
        return False
    try:
        pasang_berkas(log)
        arahkan_penjaga(log)
    except Exception as e:  # noqa: BLE001
        if log:
            log("Persiapan mode tersembunyi gagal: %s" % e)
        return False
    if os.environ.get(PENANDA_ENV) == "1":
        return False  # sudah tersembunyi
    try:
        induk = os.getppid()
        if "4_jalankan_bot.bat" not in _perintah_proses(induk).lower():
            return False  # dijalankan manual (mis. tes developer) -> jangan apa-apakan jendelanya
        vbs = umum.FOLDER / "jalankan_bot_diam.vbs"
        if not vbs.exists() or not (umum.FOLDER / "jalan_diam.bat").exists():
            return False
        # Matikan loop 4_jalankan_bot.bat dulu (supaya tidak menyalakan bot kedua), lalu nyalakan versi tersembunyi.
        subprocess.run(["taskkill", "/F", "/PID", str(induk)], capture_output=True, timeout=15,
                       creationflags=TANPA_JENDELA)
        subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(umum.FOLDER), close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                         | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except Exception as e:  # noqa: BLE001
        if log:
            log("Pindah ke mode tersembunyi gagal, bot tetap jalan di jendela biasa: %s" % e)
        return False
    if log:
        log("Pindah ke mode tersembunyi: jendela CMD ditutup, bot dinyalakan lagi tanpa jendela.")
    return True


if __name__ == "__main__":  # developer: tulis ulang file pembantu di folder ini (untuk di-commit)
    print(pasang_berkas(print) or "tidak ada yang berubah")
    sys.exit(0)
