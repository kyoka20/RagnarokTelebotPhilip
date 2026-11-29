# Penjaga bot: dijalankan Windows Task Scheduler (lewat jaga_bot_diam.vbs) saat login dan tiap 5 menit.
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
            $_.CommandLine -like '*bot.py*' -or $_.CommandLine -like '*4_jalankan_bot.bat*' -or $_.CommandLine -like '*jalan_diam.bat*'
        } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Seconds 2
        break
    }
}

$jalan = Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -like '*bot.py*' -or $_.CommandLine -like '*4_jalankan_bot.bat*' -or $_.CommandLine -like '*jalan_diam.bat*'
}
if (-not $jalan) {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + (Join-Path $folder 'jalankan_bot_diam.vbs') + '"') -WorkingDirectory $folder
    Add-Content -Path $log -Value "$waktu bot tidak jalan -> dinyalakan (tersembunyi)"
}
