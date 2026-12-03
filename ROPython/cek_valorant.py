"""/cek_valorant - bukti sesi Valorant TERAKHIR (walau game sudah ditutup), untuk cari sebab FPS drop.

Yang dikumpulkan (semua hanya DIBACA, tidak ada yang diubah):
- Log Valorant (ShooterGame.log): GPU yang dipakai, resolusi, dll. Jam mulai/selesai sesi = waktu file log.
- Setting Valorant (RiotUserSettings.ini / GameUserSettings.ini): batas FPS, VSync, mode layar, kualitas.
- Catatan Windows (Event Log) SELAMA sesi: CPU diperlambat firmware (panas), colok/cabut charger,
  Defender scan, Windows Update, driver grafis error, RAM habis, program crash, tugas terjadwal.
- Program yang dibuka selama sesi (Prefetch, kalau Windows mengizinkan).
- Log bot RO selama sesi.
Ringkasan pendek -> Telegram; semua file mentah -> zip (dikirim ke developer).
"""
from __future__ import annotations

import glob
import html
import io
import json
import os
import re
import subprocess
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import proses

FOLDER_BOT = Path(__file__).resolve().parent
MAKS_LOG = 15 * 1024 * 1024  # per file log Valorant di zip (ambil bagian akhir kalau lebih besar)

_PS = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$a=[datetime]::Parse($env:VS_MULAI); $b=[datetime]::Parse($env:VS_SELESAI)
$cari=@(
 @{LogName='System';ProviderName='Microsoft-Windows-Kernel-Processor-Power';Id=37,35,55},
 @{LogName='System';ProviderName='Microsoft-Windows-Kernel-Power';Id=105,41,506,507},
 @{LogName='System';ProviderName='Display';Id=4101},
 @{LogName='System';ProviderName='nvlddmkm'},
 @{LogName='System';ProviderName='amdkmdag'},
 @{LogName='System';ProviderName='Microsoft-Windows-Resource-Exhaustion-Detector';Id=2004},
 @{LogName='System';ProviderName='Microsoft-Windows-WindowsUpdateClient';Id=19,20,43,44},
 @{LogName='Microsoft-Windows-Windows Defender/Operational';Id=1000,1001,1002,1116,2000},
 @{LogName='Application';ProviderName='Application Error';Id=1000},
 @{LogName='Application';ProviderName='Application Hang';Id=1002},
 @{LogName='Microsoft-Windows-TaskScheduler/Operational';Id=100}
)
$ev=@(); foreach($f in $cari){ $f.StartTime=$a; $f.EndTime=$b
  $ev+=@(Get-WinEvent -FilterHashtable $f -MaxEvents 300 | ForEach-Object {
    $m=[string]$_.Message; if($m.Length -gt 220){$m=$m.Substring(0,220)}
    [pscustomobject]@{t=$_.TimeCreated.ToString('yyyy-MM-dd HH:mm:ss');p=$_.ProviderName;id=$_.Id;m=($m -replace '\s+',' ')} }) }
$pf=@(Get-ChildItem 'C:\Windows\Prefetch\*.pf' | Where-Object { $_.LastWriteTime -ge $a -and $_.LastWriteTime -le $b } |
  Sort-Object LastWriteTime | ForEach-Object { [pscustomobject]@{t=$_.LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss');n=($_.Name -replace '-[0-9A-F]{8}\.pf$','')} })
$pfOk=Test-Path 'C:\Windows\Prefetch\*.pf'
$jalan=@(Get-Process | Where-Object { $_.StartTime -ge $a -and $_.StartTime -le $b } | Sort-Object StartTime |
  ForEach-Object { [pscustomobject]@{t=$_.StartTime.ToString('yyyy-MM-dd HH:mm:ss');n=$_.ProcessName} })
$kini=Get-Date
$umur=@(Get-Process | Where-Object { $_.StartTime -and $_.StartTime -le $b -and $_.Id -ne 0 } | ForEach-Object {
  $det=($kini-$_.StartTime).TotalSeconds
  if($det -gt 60){ [pscustomobject]@{n=$_.ProcessName;cpu=[math]::Round($_.TotalProcessorTime.TotalSeconds,1);det=[math]::Round($det);
    m=[math]::Round($_.WorkingSet64/1MB);mulai=$_.StartTime.ToString('yyyy-MM-dd HH:mm')} } })
[pscustomobject]@{ev=$ev;pf=$pf;pfOk=$pfOk;jalan=$jalan;umur=$umur} | ConvertTo-Json -Depth 3 -Compress
"""

# Kata kunci baris penting di ShooterGame.log
_POLA_LOG = re.compile(r"adapter|gpu brand|cpu brand|rhi|d3d1[12]|vendor|driver|resolution|fullscreen|vsync|"
                       r"frame ?rate|max ?fps|reflex|physical memory|memory total|battery|monitor|refresh", re.I)
_POLA_SETTING = re.compile(r"fps|frame|vsync|reflex|fullscreen|resolution|quality|battery|multithread|"
                           r"material|texture|detail|shadow|antialias|anisotrop|bloom|distortion|clarity|"
                           r"vignette|experimentalsharpen|letterbox", re.I)


_CAP = re.compile(r"^\[(\d{4})\.(\d\d)\.(\d\d)-(\d\d)\.(\d\d)\.(\d\d)")
_BUKA = re.compile(r"Log file (open|closed), (\d\d/\d\d/\d\d \d\d:\d\d:\d\d)")


def _jam_cap(baris: str) -> datetime | None:
    m = _CAP.match(baris)
    return datetime(*map(int, m.groups())) if m else None


def sesi_dan_ronde(teks: str) -> tuple[datetime | None, datetime | None, list[dict]]:
    """Jam buka/tutup log (jam laptop) + statistik performa tiap ronde dari ShooterGame.log.
    Valorant menulis 'End of Round Perf statistics' tiap ronde: Avg. Engine Latency (ms) = lama 1 frame,
    Avg. Work (ms) = kerja CPU, Avg. Slack (ms) = menunggu (GPU/batas FPS), Valorant/System CPU Util."""
    buka = tutup = None
    geser = timedelta(0)  # cap waktu di dalam log = UTC; geser ke jam laptop
    pertama_cap = None
    ronde: list[dict] = []
    kini: dict | None = None
    for b in teks.splitlines():
        m = _BUKA.search(b)
        if m:
            t = datetime.strptime(m.group(2), "%m/%d/%y %H:%M:%S")
            if m.group(1) == "open" and buka is None:
                buka = t
            elif m.group(1) == "closed":
                tutup = t
        if pertama_cap is None:
            pertama_cap = _jam_cap(b)
            if pertama_cap and buka:
                detik = (buka - pertama_cap).total_seconds()
                geser = timedelta(minutes=round(detik / 900) * 15)
        if "End of Round Perf statistics" in b:
            t = _jam_cap(b)
            kini = {"jam": (t + geser) if t else None}
            ronde.append(kini)
            continue
        if kini is not None:
            if b.startswith("\t") and ":" in b:
                k, _, v = b.strip().rpartition(":")
                try:
                    kini[k.strip()] = float(v)
                except ValueError:
                    pass
            elif b.startswith("[") and "LogClientPerRoundTelemetryComponent" not in b:
                kini = None
    ronde = [r for r in ronde if r.get("Avg. Engine Latency (ms)")]
    return buka, tutup, ronde


def ringkas_ronde(ronde: list[dict], n_cpu: int) -> tuple[list[str], list[str], str]:
    """(temuan, baris info, csv) dari statistik ronde."""
    if not ronde:
        return [], ["📊 Statistik per ronde tidak ada di log (belum main match / log terpotong)."], ""
    n_cpu = max(1, n_cpu)
    baris_csv = ["jam,fps,work_ms,slack_ms,cpu_valorant_pct,cpu_sistem_pct,cpu_program_lain_pct,ram_sistem_pct,detik"]
    data = []
    for r in ronde:
        lat = r.get("Avg. Engine Latency (ms)") or 0
        fps = 1000 / lat if lat > 0 else 0
        kerja, slack = r.get("Avg. Work (ms)", 0), r.get("Avg. Slack (ms)", 0)
        val = r.get("Valorant CPU Util(mean)", 0) / n_cpu  # % per inti -> % seluruh CPU
        sis = r.get("System CPU Util(mean)", 0)
        lain = max(0.0, sis - val)
        ram = r.get("System Memory Util(mean)", 0)
        jam = r["jam"].strftime("%H:%M") if r.get("jam") else "?"
        data.append((jam, fps, kerja, slack, val, sis, lain, ram))
        baris_csv.append(f"{jam},{fps:.0f},{kerja:.2f},{slack:.2f},{val:.0f},{sis:.0f},{lain:.0f},{ram:.0f},"
                         f"{r.get('Total Time(secs)', 0):.0f}")
    n = len(data)
    fps_rata = sum(d[1] for d in data) / n
    kerja_rata = sum(d[2] for d in data) / n
    slack_rata = sum(d[3] for d in data) / n
    lain_rata = sum(d[6] for d in data) / n
    sis_rata = sum(d[5] for d in data) / n
    ram_rata = sum(d[7] for d in data) / n
    info = [f"📊 <b>{n} ronde</b>: FPS rata-rata <b>{fps_rata:.0f}</b> "
            f"(terendah {min(d[1] for d in data):.0f}, tertinggi {max(d[1] for d in data):.0f})",
            f"• Kerja CPU per frame {kerja_rata:.1f} ms, menunggu (GPU/batas FPS) {slack_rata:.1f} ms",
            f"• CPU seluruh laptop {sis_rata:.0f}%, dipakai <b>program lain (bukan Valorant) {lain_rata:.0f}%</b>",
            f"• RAM laptop terpakai {ram_rata:.0f}%"]
    temuan = []
    if kerja_rata >= 0.7 * (kerja_rata + slack_rata):
        temuan.append("🟠 <b>CPU yang menahan FPS</b> (kerja CPU hampir seluruh waktu frame). Program lain yang "
                      "makan CPU, laptop panas, atau mode hemat daya langsung menurunkan FPS.")
    elif slack_rata > kerja_rata:
        temuan.append("🟠 Frame banyak MENUNGGU → yang menahan GPU (kartu grafis) atau ada batas FPS di setting.")
    if lain_rata >= 15:
        temuan.append(f"🔴 <b>Program lain makan rata-rata {lain_rata:.0f}% CPU</b> selama main → lihat daftar program di bawah.")
    if ram_rata >= 85:
        temuan.append(f"🔴 RAM laptop {ram_rata:.0f}% terpakai selama main → tutup Chrome/Discord dll.")
    jelek = sorted(data, key=lambda d: d[1])[:3]
    if n >= 4 and jelek[0][1] < fps_rata * 0.75:
        info.append("• Ronde terburuk: " + ", ".join(
            f"{d[0]} {d[1]:.0f} fps (program lain {d[6]:.0f}% CPU)" for d in jelek))
    return temuan, info, "\n".join(baris_csv)


def _daftar(x) -> list:
    if not x:
        return []
    return [x] if isinstance(x, dict) else list(x)


def _folder_valorant() -> Path | None:
    p = Path(os.environ.get("LOCALAPPDATA", "")) / "VALORANT" / "Saved"
    return p if p.is_dir() else None


def _baca_ekor(p: Path, maks: int) -> bytes:
    with open(p, "rb") as f:
        f.seek(0, 2)
        n = f.tell()
        f.seek(max(0, n - maks))
        return f.read()


def _ps(mulai: datetime, selesai: datetime) -> dict:
    env = dict(os.environ, VS_MULAI=mulai.isoformat(timespec="seconds"), VS_SELESAI=selesai.isoformat(timespec="seconds"))
    h = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS],
                       capture_output=True, timeout=120, env=env,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    teks = h.stdout.decode("utf-8", errors="replace").strip()
    awal = teks.find("{")
    if awal < 0:
        raise RuntimeError("PowerShell tidak memberi hasil: " + h.stderr.decode("utf-8", "replace")[:200])
    return json.loads(teks[awal:])


def _log_bot(mulai: datetime, selesai: datetime) -> list[str]:
    baris: list[str] = []
    for nama in ("bot.log.3", "bot.log.2", "bot.log.1", "bot.log"):
        p = FOLDER_BOT / "log" / nama
        if not p.is_file():
            continue
        for b in p.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                t = datetime.strptime(b[:19], "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if mulai <= t <= selesai:
                baris.append(b)
    return baris


def kumpulkan(teks_laptop: str = "") -> tuple[str, bytes | None]:
    """Mengembalikan (ringkasan HTML untuk Telegram, isi zip atau None)."""
    sv = _folder_valorant()
    if not sv:
        return ("🎮 Folder Valorant tidak ditemukan di akun Windows ini "
                "(%LOCALAPPDATA%\\VALORANT). Mungkin Valorant dipasang di akun Windows lain.", None)
    log_utama = sv / "Logs" / "ShooterGame.log"
    log_semua = sorted(glob.glob(str(sv / "Logs" / "ShooterGame*.log")), key=os.path.getmtime, reverse=True)
    if not log_utama.is_file() and log_semua:
        log_utama = Path(log_semua[0])
    if not log_utama.is_file():
        return ("🎮 Log Valorant belum ada (Valorant belum pernah dibuka di akun Windows ini).", None)

    isi_log = _baca_ekor(log_utama, MAKS_LOG).decode("utf-8", errors="replace")
    buka, tutup, ronde = sesi_dan_ronde(isi_log)
    if not ronde:  # sesi terakhir cuma buka lobby -> pakai sesi sebelumnya yang ada match-nya
        for x in log_semua[:4]:
            p = Path(x)
            if p == log_utama:
                continue
            t2 = _baca_ekor(p, MAKS_LOG).decode("utf-8", errors="replace")
            b2, c2, r2 = sesi_dan_ronde(t2)
            if r2:
                log_utama, isi_log, buka, tutup, ronde = p, t2, b2, c2, r2
                break
    akhir_file = datetime.fromtimestamp(log_utama.stat().st_mtime)
    selesai = tutup or akhir_file
    mulai = buka or (selesai - timedelta(hours=3))
    if not timedelta(minutes=1) <= selesai - mulai <= timedelta(hours=16):
        mulai, selesai = akhir_file - timedelta(hours=3), akhir_file
    jendela_a, jendela_b = mulai - timedelta(minutes=10), selesai + timedelta(minutes=5)
    temuan_ronde, info_ronde, csv_ronde = ringkas_ronde(ronde, os.cpu_count() or 1)

    # --- log Valorant: baris penting (unik, tanpa cap waktu)
    penting, sudah = [], set()
    for b in isi_log.splitlines():
        if not _POLA_LOG.search(b):
            continue
        inti = re.sub(r"^\[[^\]]*\]\[[^\]]*\]", "", b).strip()
        if inti and inti not in sudah:
            sudah.add(inti)
            penting.append(inti[:200])
    dipakai = next((b.split("Adapter Name:", 1)[1].strip() for b in penting if "Adapter Name:" in b), "")

    # --- setting Valorant (file paling baru)
    setting_file: list[Path] = []
    for nama in ("RiotUserSettings.ini", "GameUserSettings.ini"):
        calon = sorted(sv.glob(f"Config/**/{nama}"), key=lambda p: p.stat().st_mtime, reverse=True)
        if calon:
            setting_file.append(calon[0])
    setting = []
    for p in setting_file:
        for b in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in b and _POLA_SETTING.search(b):
                setting.append(b.strip()[:150])
    setting_fps = [b for b in setting if re.search(r"fps|vsync|framerate|fullscreenmode|resolutionsize", b, re.I)
                   and not re.match(r"Last(User)?Confirmed|EAresIntSettingName::PlayerPerf", b)]

    # --- catatan Windows selama sesi
    try:
        d = _ps(jendela_a, jendela_b)
        ps_gagal = ""
    except Exception as e:  # noqa: BLE001
        d, ps_gagal = {}, str(e)
    ev = sorted(_daftar(d.get("ev")), key=lambda x: str(x.get("t")))
    pf = _daftar(d.get("pf"))
    jalan = _daftar(d.get("jalan"))

    def hitung(prov: str, ids: tuple = ()) -> list[dict]:
        return [e for e in ev if prov.lower() in str(e.get("p", "")).lower() and (not ids or e.get("id") in ids)]

    throttle = hitung("Kernel-Processor-Power", (37,))
    charger = hitung("Kernel-Power", (105,))
    tidur = hitung("Kernel-Power", (506, 507, 41))
    defender = hitung("Defender", (1000, 1001, 1002, 2000))
    wu = hitung("WindowsUpdateClient")
    gpu_err = hitung("Display") + hitung("nvlddmkm") + hitung("amdkmdag")
    ram = hitung("Resource-Exhaustion")
    crash = hitung("Application Error") + hitung("Application Hang")
    tugas = hitung("TaskScheduler")
    bot_log = _log_bot(jendela_a, jendela_b)

    temuan = list(temuan_ronde)
    if throttle:
        temuan.append(f"🔴 <b>CPU diperlambat firmware {len(throttle)}x</b> selama main (biasanya karena PANAS / "
                      "daya kurang) → bersihkan kipas, pakai alas pendingin, laptop dicolok.")
    if charger:
        temuan.append(f"🟠 Sumber daya berganti {len(charger)}x (charger dicabut/dicolok) → pakai baterai = FPS turun.")
    if defender:
        temuan.append(f"🟠 Windows Defender jalan {len(defender)}x selama main (scan makan CPU & disk).")
    if wu:
        temuan.append(f"🟠 Windows Update aktif {len(wu)}x selama main.")
    if gpu_err:
        temuan.append(f"🔴 Driver kartu grafis bermasalah {len(gpu_err)}x → update driver GPU.")
    if ram:
        temuan.append("🔴 Windows lapor RAM hampir habis selama main.")
    if crash:
        temuan.append(f"🟡 {len(crash)} program crash/hang selama main.")
    if dipakai and re.search(r"intel|uhd|iris|radeon\(tm\)|vega|basic render", dipakai, re.I):
        temuan.append("🔴 <b>Log Valorant menyebut GPU bawaan (Intel/AMD), bukan kartu grafis utama</b> → "
                      "Pengaturan > Sistem > Layar > Grafis > VALORANT > Kinerja tinggi.")

    # Program yang hidup selama sesi & masih jalan: rata-rata CPU sejak dibuka (Windows menyimpan total
    # waktu CPU tiap program sampai ditutup). Bukan persis selama main, tapi program berat tetap ketahuan.
    n_cpu = os.cpu_count() or 1
    umur: dict[str, list] = {}
    for x in _daftar(d.get("umur")):
        nama = str(x.get("n") or "?")
        if nama.lower() in ("idle", "system", "registry", "memory compression"):
            continue
        u = umur.setdefault(nama, [0.0, 0.0, 0, str(x.get("mulai") or "")])
        det = max(60.0, float(x.get("det") or 60))
        u[0] += float(x.get("cpu") or 0) / det * 100 / n_cpu
        u[1] += float(x.get("m") or 0)
        u[2] += 1
        u[3] = min(u[3], str(x.get("mulai") or "")) or u[3]
    umur_urut = sorted(umur.items(), key=lambda kv: -kv[1][0])
    for nama, (c, m, n, _) in umur_urut[:3]:
        if c >= 5 and nama.lower() not in ("dwm", "csrss"):
            temuan.append(f"🟠 <b>{html.escape(nama)}</b> rata-rata makan {c:.0f}% CPU terus-menerus sejak dibuka "
                          f"(ikut jalan selama main, RAM {m:.0f} MB).")
    rekam_n, rekam_cpu, rekam = proses.rata_rata(jendela_a, jendela_b)

    nama_pf = sorted({str(x.get("n")) for x in pf})
    nama_jalan = sorted({str(x.get("n")) for x in jalan})
    r = [
        "🎮 <b>CEK SESI VALORANT TERAKHIR</b>",
        f"Sesi: <b>{mulai:%d/%m %H:%M}</b> – <b>{selesai:%H:%M}</b> ({(selesai - mulai).total_seconds() / 60:.0f} menit)",
        "",
        "<b>Temuan selama main:</b>",
    ]
    r += [f"• {t}" for t in temuan] or ["• Tidak ada catatan Windows yang mencurigakan selama sesi."]
    r.append("")
    r += info_ronde
    if dipakai:
        r.append(f"\n🖥 GPU yang dipakai Valorant: <b>{html.escape(dipakai)}</b>")
    if rekam:
        r.append(f"\n📋 <b>Task Manager selama main</b> (rekaman bot, {rekam_n} menit, CPU total rata-rata "
                 f"{rekam_cpu:.0f}%):")
        r += [f"• {html.escape(n)}: <b>{c:.1f}%</b> CPU, {m:.0f} MB" for n, c, m in rekam[:8]]
    if umur_urut:
        r.append("\n📋 <b>Program yang ikut jalan selama main</b> (rata-rata CPU sejak dibuka, masih jalan):")
        r += [f"• {html.escape(n)}{f' ×{k}' if k > 1 else ''}: <b>{c:.1f}%</b> CPU, {m:.0f} MB (buka {w[11:] or '?'})"
              for n, (c, m, k, w) in umur_urut[:10]]
    if setting_fps:
        r.append("\n⚙️ <b>Setting FPS Valorant:</b>")
        r += [f"• <code>{html.escape(b)}</code>" for b in setting_fps[:10]]
    if nama_pf:
        r.append("\n📂 <b>Program yang dibuka selama main:</b> " + html.escape(", ".join(nama_pf[:30])))
    elif nama_jalan:
        r.append("\n📂 <b>Program yang mulai jalan selama main (masih jalan):</b> " + html.escape(", ".join(nama_jalan[:30])))
    if tugas:
        r.append(f"\n⏰ Tugas terjadwal Windows berjalan {len(tugas)}x selama main.")
    r.append(f"\n🤖 Log bot RO selama sesi: {len(bot_log)} baris.")
    if ps_gagal:
        r.append(f"\n(Catatan Windows tidak terbaca: {html.escape(ps_gagal[:150])})")

    # --- zip berisi semua bahan mentah
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("ringkasan.txt", re.sub(r"<[^>]+>", "", "\n".join(r)))
        z.writestr("log_valorant_penting.txt", "\n".join(penting))
        z.writestr("statistik_per_ronde.csv", csv_ronde or "(tidak ada)")
        for p in [Path(x) for x in log_semua[:2]]:
            z.writestr(f"valorant_logs/{p.name}", _baca_ekor(p, MAKS_LOG))
        for p in setting_file:
            z.writestr(f"valorant_setting/{p.name}", p.read_bytes())
        z.writestr("windows_event_selama_sesi.txt",
                   "\n".join(f"{e.get('t')} | {e.get('p')} #{e.get('id')} | {e.get('m')}" for e in ev) or "(kosong)")
        z.writestr("program_dibuka_prefetch.txt",
                   "\n".join(f"{x.get('t')} {x.get('n')}" for x in pf)
                   or ("(kosong)" if d.get("pfOk") else "(Prefetch tidak bisa dibaca tanpa admin)"))
        z.writestr("proses_mulai_selama_sesi.txt", "\n".join(f"{x.get('t')} {x.get('n')}" for x in jalan) or "(kosong)")
        z.writestr("bot_log_selama_sesi.txt", "\n".join(bot_log) or "(kosong)")
        z.writestr("program_cpu_sejak_dibuka.txt", "\n".join(
            f"{n} x{k} | rata-rata {c:.2f}% CPU sejak dibuka | {m:.0f} MB | buka {w}"
            for n, (c, m, k, w) in umur_urut) or "(kosong)")
        if proses.FILE_LOG.is_file():
            z.writestr("game_proses.log", _baca_ekor(proses.FILE_LOG, 2 * 1024 * 1024))
        if teks_laptop:
            z.writestr("cek_laptop_sekarang.txt", re.sub(r"<[^>]+>", "", teks_laptop))
    return "\n".join(r), buf.getvalue()


if __name__ == "__main__":
    teks, isi = kumpulkan()
    print(re.sub(r"<[^>]+>", "", teks))
    if isi:
        Path("cek_valorant_tes.zip").write_bytes(isi)
        print(f"\nzip: {len(isi) / 1024:.0f} KB -> cek_valorant_tes.zip")
