"""/cek_laptop - cari pelaku yang bikin laptop lemot (tanpa modul tambahan).

Pakai PowerShell bawaan Windows: ukur CPU tiap proses selama 2 detik, RAM,
disk, baterai/mode hemat daya, kecepatan CPU (throttle), bot dobel, dan
program autostart. Hasil berupa teks HTML pendek untuk Telegram.
"""
from __future__ import annotations

import html
import json
import os
import subprocess

_PS = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$n=[Environment]::ProcessorCount
$gq={ Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine | Where-Object { $_.Name -like '*engtype_3D' } }
$null=& $gq
$a=@{}; Get-Process | ForEach-Object { $a[$_.Id]=$_.TotalProcessorTime.TotalMilliseconds }
Start-Sleep -Milliseconds 2000
$g=@{}; foreach($e in (& $gq)){ if($e.Name -match 'pid_(\d+)_luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)'){ $k=$matches[1]+'|'+$matches[2]; $g[$k]=[double]$g[$k]+[double]$e.UtilizationPercentage } }
$gpu=@($g.GetEnumerator() | Where-Object { $_.Value -gt 0 } | ForEach-Object { $s=$_.Key.Split('|'); [pscustomobject]@{id=[int]$s[0];luid=$s[1];u=[math]::Round($_.Value,1)} })
$vram=@(Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUAdapterMemory | ForEach-Object { if($_.Name -match 'luid_(0x[0-9A-Fa-f]+_0x[0-9A-Fa-f]+)'){ [pscustomobject]@{luid=$matches[1];ded=[math]::Round($_.DedicatedUsage/1MB);sh=[math]::Round($_.SharedUsage/1MB)} } })
$vc=@(Get-CimInstance Win32_VideoController | ForEach-Object { [string]$_.Name })
$dvr=(Get-ItemProperty 'HKCU:\System\GameConfigStore').GameDVR_Enabled
$cap=(Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\GameDVR').AppCaptureEnabled
$pref=@((Get-ItemProperty 'HKCU:\Software\Microsoft\DirectX\UserGpuPreferences').PSObject.Properties | Where-Object { $_.Name -match 'valorant|riot' } | ForEach-Object { [string]$_.Value })
$ov=Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes'
$p=Get-Process | Where-Object { $_.Id -ne 0 } | ForEach-Object {
  $c=0; if($a.ContainsKey($_.Id)){ $c=($_.TotalProcessorTime.TotalMilliseconds-$a[$_.Id])/20/$n }
  [pscustomobject]@{n=$_.ProcessName;id=$_.Id;c=[math]::Round($c,1);m=[math]::Round($_.WorkingSet64/1MB)} }
$os=Get-CimInstance Win32_OperatingSystem
$cpu=(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
$perf=(Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'").PercentProcessorPerformance
$disk=(Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'").PercentDiskTime
$py=@(Get-CimInstance Win32_Process -Filter "Name like 'python%'" | ForEach-Object { [pscustomobject]@{id=$_.ProcessId;cmd=[string]$_.CommandLine} })
$st=@(Get-CimInstance Win32_StartupCommand | ForEach-Object { [string]$_.Name })
$c=Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'"
$b=Get-CimInstance Win32_Battery | Select-Object -First 1
$plan=(powercfg /getactivescheme) -join ' '
[pscustomobject]@{proc=$p;ramTot=$os.TotalVisibleMemorySize;ramFree=$os.FreePhysicalMemory;cpu=$cpu;perf=$perf;disk=$disk;
 py=$py;start=$st;upDays=[math]::Round(((Get-Date)-$os.LastBootUpTime).TotalDays,1);cFree=$c.FreeSpace;cSize=$c.Size;
 batStat=$b.BatteryStatus;batPct=$b.EstimatedChargeRemaining;plan=$plan;gpu=$gpu;vram=$vram;vc=$vc;dvr=$dvr;cap=$cap;
 pref=$pref;ovAc=[string]$ov.ActiveOverlayAcPowerScheme;ovDc=[string]$ov.ActiveOverlayDcPowerScheme} | ConvertTo-Json -Depth 3 -Compress
"""


def _ambil() -> dict:
    hasil = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS],
        capture_output=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    teks = hasil.stdout.decode("utf-8", errors="replace").strip()
    awal = teks.find("{")
    if awal < 0:
        raise RuntimeError("PowerShell tidak memberi hasil: " + hasil.stderr.decode("utf-8", "replace")[:200])
    return json.loads(teks[awal:])


def _gb(kb_or_b, satuan_kb: bool) -> float:
    v = float(kb_or_b or 0)
    return v / (1024 ** 2) if satuan_kb else v / (1024 ** 3)


def _daftar(x) -> list:
    if not x:
        return []
    return [x] if isinstance(x, (dict, str)) else list(x)


# Mode daya Windows 11 (Pengaturan > Sistem > Daya): GUID "overlay".
HEMAT_DAYA = "961cc777-2547-4f9d-8174-7d86181b8a7a"
KINERJA_TERBAIK = "ded574b5-45a0-4f42-8737-46345c09c238"
GAME_DIKENAL = ("valorant-win64-shipping", "valorant")


def _cek_game(d: dict, procs: list, game: str, pakai_baterai: bool) -> tuple[list[str], list[str]]:
    """Temuan khusus gaming: GPU mana yang dipakai game, GPU/CPU mentok, rekam latar, mode daya."""
    temuan: list[str] = []
    info: list[str] = []
    gpu = _daftar(d.get("gpu"))
    vram = _daftar(d.get("vram"))
    vc = [str(x) for x in _daftar(d.get("vc"))]
    nama_game = game.lower().removesuffix(".exe") if game else ""
    cari = (nama_game,) if nama_game else GAME_DIKENAL
    pid_game = {p.get("id") for p in procs if str(p.get("n") or "").lower() in cari}
    if not nama_game and pid_game:
        nama_game = "valorant"
    if vc:
        info.append("🖥 Kartu grafis: " + html.escape(", ".join(vc)))
    if pid_game:
        cpu_game = sum(float(p.get("c") or 0) for p in procs if p.get("id") in pid_game)
        g_game = [x for x in gpu if x.get("id") in pid_game]
        util = min(100.0, sum(float(x.get("u") or 0) for x in g_game))
        luid = max(g_game, key=lambda x: float(x.get("u") or 0)).get("luid") if g_game else None
        info.append(f"🎮 {html.escape(game or nama_game)}: CPU <b>{cpu_game:.0f}%</b>, GPU <b>{util:.0f}%</b>")
        ded = {str(v.get("luid")): float(v.get("ded") or 0) for v in vram}
        if luid and len(ded) >= 2 and ded.get(luid, 0) < 300:
            temuan.append("🔴 <b>Game kemungkinan jalan di GPU bawaan (Intel/AMD)</b>, bukan kartu grafis utama. "
                          "Atur: Pengaturan Windows > Sistem > Layar > Grafis > VALORANT > <b>Kinerja tinggi</b>.")
        if util >= 90:
            temuan.append("🟠 GPU sudah mentok (~100%) → FPS ini memang batas kartu grafisnya. "
                          "Turunkan setting grafis / resolusi, atau pastikan laptop dicolok.")
        elif g_game and util < 60:
            temuan.append("🟠 GPU masih santai tapi FPS rendah → yang menahan CPU "
                          "(lihat CPU diperlambat / program lain di Top CPU).")
    elif nama_game:
        info.append(f"🎮 {html.escape(game)} tidak terlihat di daftar proses (mungkin dilindungi anti-cheat).")
    pref = [str(x) for x in _daftar(d.get("pref"))]
    if any("GpuPreference=1" in x for x in pref):
        temuan.append("🔴 Windows diatur menjalankan VALORANT di GPU <b>hemat daya</b> (GpuPreference=1) → ganti ke Kinerja tinggi.")
    if str(d.get("dvr")) == "1" or str(d.get("cap")) == "1":
        temuan.append("🟡 Xbox Game Bar 'rekam di latar' aktif → bisa makan FPS. Matikan di Pengaturan > Bermain game > Rekaman.")
    ov = str(d.get("ovDc") if pakai_baterai else d.get("ovAc") or "").lower()
    if ov == HEMAT_DAYA:
        temuan.append("🔴 Mode daya Windows = <b>Efisiensi daya terbaik</b> → CPU/GPU ditahan. "
                      "Ganti ke <b>Kinerja terbaik</b> (Pengaturan > Sistem > Daya).")
    elif ov and ov != KINERJA_TERBAIK and (pid_game or nama_game):
        temuan.append("🟡 Mode daya belum 'Kinerja terbaik' (Pengaturan > Sistem > Daya) → bisa menambah FPS.")
    return temuan, info


def diagnosa(pid_bot: int | None = None, cpu_bot_rata: float | None = None, game: str = "") -> str:
    pid_bot = pid_bot or os.getpid()
    d = _ambil()
    procs = d.get("proc") or []
    if isinstance(procs, dict):
        procs = [procs]

    # Gabung proses bernama sama (mis. chrome banyak tab).
    gabung: dict[str, list[float]] = {}
    bot_c = bot_m = 0.0
    for p in procs:
        nama = str(p.get("n") or "?")
        if nama.lower() == "idle":
            continue
        c, m = float(p.get("c") or 0), float(p.get("m") or 0)
        if p.get("id") == pid_bot:
            bot_c, bot_m = c, m
            nama = f"{nama} (BOT RO)"
        g = gabung.setdefault(nama, [0.0, 0.0, 0])
        g[0] += c
        g[1] += m
        g[2] += 1

    ram_tot = _gb(d.get("ramTot"), True)
    ram_pakai = ram_tot - _gb(d.get("ramFree"), True)
    ram_pct = ram_pakai / ram_tot * 100 if ram_tot else 0
    cpu = float(d.get("cpu") or 0)
    perf = d.get("perf")
    disk = float(d.get("disk") or 0)
    c_free, c_size = _gb(d.get("cFree"), False), _gb(d.get("cSize"), False)

    # Bot RO dobel?
    py = d.get("py") or []
    if isinstance(py, dict):
        py = [py]
    bot_jalan = [x for x in py if "bot.py" in str(x.get("cmd") or "").lower()]

    temuan: list[str] = []
    if len(bot_jalan) > 1:
        temuan.append(f"🔴 <b>Bot RO jalan {len(bot_jalan)}x sekaligus</b> (dobel) → matikan semua lalu nyalakan 1x.")
    if cpu >= 80:
        temuan.append(f"🔴 CPU penuh ({cpu:.0f}%).")
    if ram_pct >= 85:
        temuan.append(f"🔴 RAM hampir habis ({ram_pct:.0f}%) → laptop pakai disk sebagai RAM, jadi lambat.")
    if disk >= 80:
        temuan.append(f"🔴 Disk sibuk {disk:.0f}% (sering karena Windows Update / antivirus / RAM penuh).")
    if c_size and c_free / c_size < 0.1:
        temuan.append(f"🟠 Disk C hampir penuh (sisa {c_free:.0f} GB).")
    try:
        if perf is not None and float(perf) < 60:
            temuan.append(f"🟠 CPU diperlambat ke {float(perf):.0f}% kecepatan (panas / mode hemat baterai).")
    except (TypeError, ValueError):
        pass
    bat = d.get("batStat")
    if bat == 1:
        temuan.append(f"🟠 Laptop pakai <b>baterai</b> ({d.get('batPct')}%), tidak dicolok → Windows sering memperlambat CPU.")
    plan = str(d.get("plan") or "")
    if "saver" in plan.lower() or "hemat" in plan.lower():
        temuan.append("🟠 Mode daya = Hemat Daya (Power saver).")
    temuan_game, info_game = _cek_game(d, procs, game, bat == 1)
    temuan += temuan_game
    up = float(d.get("upDays") or 0)
    if up >= 7:
        temuan.append(f"🟡 Laptop belum restart {up:.0f} hari → coba restart sekali.")
    berat = {k.lower(): v for k, v in gabung.items()}
    for kunci, label in (("msmpeng", "Windows Defender sedang scan"),
                         ("tiworker", "Windows Update sedang memasang"),
                         ("trustedinstaller", "Windows Update sedang memasang"),
                         ("searchindexer", "Windows Search sedang mengindeks file"),
                         ("compattelrunner", "Telemetri Windows sedang jalan")):
        v = berat.get(kunci)
        if v and v[0] >= 8:
            temuan.append(f"🟠 {label} ({v[0]:.0f}% CPU) — biasanya sementara.")

    vonis = ("✅ Bot RO ringan, bukan pelakunya." if bot_c < 10 and bot_m < 450
             else "⚠️ Bot RO sedang lumayan berat.")
    b = [
        "🩺 <b>CEK LAPTOP</b>",
        f"CPU <b>{cpu:.0f}%</b> | RAM <b>{ram_pakai:.1f}/{ram_tot:.1f} GB ({ram_pct:.0f}%)</b> | Disk sibuk <b>{disk:.0f}%</b>",
        f"Bot RO: CPU <b>{bot_c:.1f}%</b>, RAM <b>{bot_m:.0f} MB</b> → {vonis}",
    ]
    if cpu_bot_rata is not None:
        b.append(f"Bot RO rata-rata sejak nyala: CPU <b>{cpu_bot_rata:.1f}%</b>")
    if game:
        b.append(f"🎮 Game lain di depan → bot cek RO pelan (tiap ~20 dtk), tanpa screenshot layar.")
    b += info_game
    b += [
        "",
        "<b>Temuan:</b>",
    ]
    b += [f"• {t}" for t in temuan] or ["• Tidak ada yang mencurigakan saat ini."]
    b.append("\n🔥 <b>Top CPU (2 detik):</b>")
    for k, (c, m, n) in sorted(gabung.items(), key=lambda x: -x[1][0])[:7]:
        b.append(f"• {html.escape(k)}{f' ×{int(n)}' if n > 1 else ''}: <b>{c:.1f}%</b> ({m:.0f} MB)")
    b.append("\n🧠 <b>Top RAM:</b>")
    for k, (c, m, n) in sorted(gabung.items(), key=lambda x: -x[1][1])[:7]:
        b.append(f"• {html.escape(k)}{f' ×{int(n)}' if n > 1 else ''}: <b>{m:.0f} MB</b>")
    st = d.get("start") or []
    if isinstance(st, str):
        st = [st]
    if st:
        b.append("\n🚀 <b>Ikut nyala saat laptop hidup:</b> " + html.escape(", ".join(str(x) for x in st[:15])))
    if up:
        b.append(f"\n⏱ Nyala sejak {up:.1f} hari lalu")
    return "\n".join(b)


if __name__ == "__main__":
    import re
    print(re.sub(r"<[^>]+>", "", diagnosa()))
