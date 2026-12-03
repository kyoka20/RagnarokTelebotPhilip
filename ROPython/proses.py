"""Perekam ringan ala Task Manager (tanpa modul tambahan, tanpa PowerShell): CPU & RAM tiap program.

Dipakai bot saat game lain layar penuh (mis. Valorant) di depan: tiap 60 dtk satu baris ke
log/game_proses.log, supaya sesudah main bisa dilihat program apa yang berat SELAMA main.
Hanya MEMBACA angka pemakaian dari Windows (OpenProcess hak baca terbatas), tidak mengubah apa pun.
"""
from __future__ import annotations

import ctypes
import os
import re
from collections import defaultdict
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

FILE_LOG = Path(__file__).resolve().parent / "log" / "game_proses.log"
MAKS_FILE = 2 * 1024 * 1024


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def _ft(f: wintypes.FILETIME) -> int:
    return (f.dwHighDateTime << 32) | f.dwLowDateTime


def _api():
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PMC), wintypes.DWORD]
    k.K32EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k.GetSystemTimes.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3
    return k


def ambil() -> tuple[dict[int, tuple[str, int, int]], int, int]:
    """({pid: (nama, waktu_cpu_100ns, ram_byte)}, idle_100ns, total_100ns sistem)."""
    k = _api()
    arr = (wintypes.DWORD * 8192)()
    dapat = wintypes.DWORD()
    k.K32EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(dapat))
    hasil: dict[int, tuple[str, int, int]] = {}
    c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
    for pid in arr[: dapat.value // 4]:
        if not pid:
            continue
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
                continue
            buf = ctypes.create_unicode_buffer(520)
            n = wintypes.DWORD(520)
            nama = buf.value.rsplit("\\", 1)[-1] if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else "?"
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            ram = pmc.WorkingSetSize if k.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb) else 0
            hasil[pid] = (re.sub(r"\.exe$", "", nama, flags=re.I), _ft(kt) + _ft(ut), int(ram))
        finally:
            k.CloseHandle(h)
    idle, kern, user = (wintypes.FILETIME() for _ in range(3))
    k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
    return hasil, _ft(idle), _ft(kern) + _ft(user)  # waktu kernel sistem sudah termasuk idle


class Perekam:
    def __init__(self):
        self.lama = None

    def sampel(self, top: int = 10) -> str | None:
        """Satu baris ringkas sejak sampel sebelumnya (None untuk sampel pertama)."""
        baru = ambil()
        lama, self.lama = self.lama, baru
        if lama is None:
            return None
        (p0, i0, t0), (p1, i1, t1) = lama, baru
        total = max(1, t1 - t0)  # sudah dikali jumlah inti
        cpu_sis = max(0.0, 100 * (1 - (i1 - i0) / total))
        per: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for pid, (nama, cpu, ram) in p1.items():
            sebelum = p0.get(pid)
            d = cpu - sebelum[1] if sebelum and sebelum[0] == nama else 0
            per[nama][0] += max(0, d) * 100 / total
            per[nama][1] += ram / 1048576
        urut = sorted(per.items(), key=lambda x: -x[1][0])[:top]
        isi = ", ".join(f"{n} {c:.1f}% {r:.0f}MB" for n, (c, r) in urut)
        return f"CPU total {cpu_sis:.0f}% | {isi}"


def tulis(game: str, baris: str) -> None:
    FILE_LOG.parent.mkdir(exist_ok=True)
    try:
        if FILE_LOG.stat().st_size > MAKS_FILE:  # buang separuh lama
            sisa = FILE_LOG.read_bytes()[-MAKS_FILE // 2:]
            FILE_LOG.write_bytes(sisa[sisa.find(b"\n") + 1:])
    except OSError:
        pass
    with open(FILE_LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} | {game} | {baris}\n")


_POLA = re.compile(r"^(\S+ \S+) \| [^|]*\| CPU total (\d+)% \| (.*)$")
_ITEM = re.compile(r"(.+?) ([\d.]+)% (\d+)MB")


def rata_rata(mulai: datetime, selesai: datetime) -> tuple[int, float, list[tuple[str, float, float]]]:
    """Dari log/game_proses.log dalam rentang waktu: (jumlah sampel, CPU total rata-rata,
    [(program, CPU rata-rata %, RAM rata-rata MB)] urut paling berat)."""
    if not FILE_LOG.is_file():
        return 0, 0.0, []
    n, cpu_tot = 0, 0.0
    jumlah: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for b in FILE_LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        m = _POLA.match(b)
        if not m:
            continue
        try:
            t = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        if not mulai <= t <= selesai:
            continue
        n += 1
        cpu_tot += float(m.group(2))
        for item in m.group(3).split(", "):
            mi = _ITEM.fullmatch(item.strip())
            if mi:
                jumlah[mi.group(1)][0] += float(mi.group(2))
                jumlah[mi.group(1)][1] += float(mi.group(3))
    if not n:
        return 0, 0.0, []
    urut = sorted(((k, v[0] / n, v[1] / n) for k, v in jumlah.items()), key=lambda x: -x[1])
    return n, cpu_tot / n, urut


if __name__ == "__main__":
    import time
    p = Perekam()
    p.sampel()
    time.sleep(3)
    print(p.sampel())
    print("jumlah CPU:", os.cpu_count())
