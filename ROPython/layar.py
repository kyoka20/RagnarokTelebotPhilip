"""Ambil screenshot. HANYA melihat layar, tidak mengirim input apa pun.

Dioptimalkan agar ringan untuk GPU & CPU saat game sedang berjalan:
- Satu instance `mss` per-thread (tidak buka/tutup GDI DC tiap detik).
- Cache HWND jendela game (tidak EnumWindows tiap detik).
- `sidik()` dan `gelap()` mengecilkan gambar dulu sebelum konversi grayscale (~15-30x lebih cepat).
"""
from __future__ import annotations

import ctypes
import io
import threading
import time
from ctypes import wintypes

import mss
from PIL import Image, ImageChops, ImageStat

# ------------------------------------------------------------------ mss per-thread

_tls = threading.local()
_mon_cache: tuple[float, dict] = (0.0, {"left": 0, "top": 0, "width": 1920, "height": 1080})


def _sct() -> mss.mss:
    s = getattr(_tls, "sct", None)
    if s is None:
        s = mss.mss()
        _tls.sct = s
    return s


def _reset_sct() -> None:
    s = getattr(_tls, "sct", None)
    if s is not None:
        try:
            s.close()
        except Exception:
            pass
        _tls.sct = None


def _ke_pil(tangkapan) -> Image.Image:
    return Image.frombytes("RGB", tangkapan.size, tangkapan.bgra, "raw", "BGRX")


def ambil_area(area: dict) -> Image.Image:
    """Screenshot kotak area saja. Koordinat = piksel asli di seluruh desktop."""
    kotak = {"left": int(area["left"]), "top": int(area["top"]),
             "width": int(area["width"]), "height": int(area["height"])}
    try:
        return _ke_pil(_sct().grab(kotak))
    except Exception:
        _reset_sct()
        return _ke_pil(_sct().grab(kotak))


def ambil_semua_monitor():
    """Screenshot gabungan semua monitor. Mengembalikan (gambar, left, top)."""
    try:
        s = _sct()
        m = s.monitors[0]
        return _ke_pil(s.grab(m)), m["left"], m["top"]
    except Exception:
        _reset_sct()
        s = _sct()
        m = s.monitors[0]
        return _ke_pil(s.grab(m)), m["left"], m["top"]


def area_semua_monitor() -> dict:
    global _mon_cache
    sekarang = time.monotonic()
    if sekarang - _mon_cache[0] < 10.0:
        return dict(_mon_cache[1])
    try:
        m = _sct().monitors[0]
    except Exception:
        _reset_sct()
        m = _sct().monitors[0]
    hasil = {k: m[k] for k in ("left", "top", "width", "height")}
    _mon_cache = (sekarang, hasil)
    return dict(hasil)


def ambil_layar_penuh(area: dict | None = None) -> Image.Image:
    """Screenshot satu monitor penuh: monitor tempat area berada.

    Kalau area belum diketahui, semua monitor diambil sekaligus.
    """
    try:
        s = _sct()
        daftar = s.monitors[1:] or s.monitors
        pilih = s.monitors[0]
        if area:
            cx = area["left"] + area["width"] // 2
            cy = area["top"] + area["height"] // 2
            for m in daftar:
                if m["left"] <= cx < m["left"] + m["width"] and m["top"] <= cy < m["top"] + m["height"]:
                    pilih = m
                    break
        return _ke_pil(s.grab(pilih))
    except Exception:
        _reset_sct()
        with mss.mss() as s:
            return _ke_pil(s.grab(s.monitors[0]))


# ------------------------------------------------------------------ Win32 API (diinisialisasi sekali)

class _BMI(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
        ("x", ctypes.c_int32), ("y", ctypes.c_int32), ("used", ctypes.c_uint32),
        ("important", ctypes.c_uint32),
    ]


class _MI(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
    ]


_win32_siap = False


def _siapkan_win32():
    global _win32_siap
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    k = ctypes.windll.kernel32
    if not _win32_siap:
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        u.GetAncestor.restype = wintypes.HWND
        u.GetForegroundWindow.restype = wintypes.HWND
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsWindow.restype = wintypes.BOOL
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindowVisible.restype = wintypes.BOOL
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = ctypes.c_void_p
        u.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
        u.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_uint]
        u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.MonitorFromWindow.restype = ctypes.c_void_p
        u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        g.CreateCompatibleDC.restype = ctypes.c_void_p
        g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = ctypes.c_void_p
        g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        g.GetDIBits.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
        ]
        g.DeleteObject.argtypes = [ctypes.c_void_p]
        g.DeleteDC.argtypes = [ctypes.c_void_p]
        k.OpenProcess.restype = ctypes.c_void_p
        k.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD),
        ]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        _win32_siap = True
    return u, g, k


# ------------------------------------------------------------------ jendela game
# Hanya MENANYAKAN ke Windows "jendela bernama X ada di posisi mana" (sama seperti
# OBS/Discord mencari jendela). Tidak ada apa pun yang dikirim ke game.

_hwnd_cache: dict[str, tuple[float, list[int]]] = {}


def _area_hwnd(u, hwnd: int, mon: dict) -> dict | None:
    if not u.IsWindow(hwnd) or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
        return None
    r = wintypes.RECT()
    p = wintypes.POINT(0, 0)
    if not (u.GetClientRect(hwnd, ctypes.byref(r)) and u.ClientToScreen(hwnd, ctypes.byref(p))):
        return None
    if r.right <= 0 or r.bottom <= 0:
        return None
    x0, y0 = max(p.x, mon["left"]), max(p.y, mon["top"])
    x1 = min(p.x + r.right, mon["left"] + mon["width"])
    y1 = min(p.y + r.bottom, mon["top"] + mon["height"])
    if x1 - x0 > 50 and y1 - y0 > 50:
        return {"left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0}
    return None


def jendela_game(judul: str) -> list[tuple[int, dict]]:
    """Cari jendela yang judulnya persis `judul` (tidak di-minimize).

    Memakai cache HWND (di-refresh tiap 10 detik atau jika jendela hilang) supaya
    tidak menjalankan EnumWindows setiap tick.
    """
    u, _, _ = _siapkan_win32()
    cari = judul.strip().casefold()
    mon = area_semua_monitor()
    sekarang = time.monotonic()

    cached = _hwnd_cache.get(cari)
    if cached and sekarang - cached[0] < 10.0 and cached[1]:
        hasil = []
        valid = True
        for hwnd in cached[1]:
            if not u.IsWindow(hwnd):
                valid = False
                break
            a = _area_hwnd(u, hwnd, mon)
            if a is not None:
                hasil.append((hwnd, a))
        if valid and hasil:
            return hasil

    ketemu_hwnd: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def periksa(hwnd, _):
        if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return True
        n = u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value.strip().casefold() == cari:
            ketemu_hwnd.append(int(hwnd))
        return True

    u.EnumWindows(periksa, 0)
    _hwnd_cache[cari] = (sekarang, ketemu_hwnd)
    hasil = []
    for hwnd in ketemu_hwnd:
        a = _area_hwnd(u, hwnd, mon)
        if a is not None:
            hasil.append((hwnd, a))
    return hasil


def ambil_jendela(hwnd: int) -> Image.Image | None:
    """Ambil gambar ISI jendela game langsung dari Windows (PrintWindow), dipakai sebagai
    cadangan HANYA saat jendela game tertutup aplikasi lain (Telegram/Chrome/WA).
    Hanya MEMINTA gambar, tidak mengirim input apa pun ke game.
    Mengembalikan None kalau tidak bisa (hasilnya hitam)."""
    u, g, _ = _siapkan_win32()
    r = wintypes.RECT()
    if not u.GetClientRect(hwnd, ctypes.byref(r)) or r.right < 50 or r.bottom < 50:
        return None
    w, h = r.right, r.bottom
    hdc = u.GetDC(hwnd)
    if not hdc:
        return None
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    try:
        g.SelectObject(mdc, bmp)
        if not u.PrintWindow(hwnd, mdc, 3):  # PW_CLIENTONLY | PW_RENDERFULLCONTENT
            return None
        bi = _BMI(ctypes.sizeof(_BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        if not g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0):
            return None
    finally:
        g.DeleteObject(bmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(hwnd, hdc)
    img = Image.frombytes("RGB", (w, h), buf, "raw", "BGRX")
    return None if gelap(img) else img


def game_di_depan(judul: str) -> bool:
    """True kalau jendela yang sedang aktif (di depan, menerima ketikan/klik) adalah jendela game.
    Hanya membaca judul jendela dari Windows, tidak menyentuh game."""
    u, _, _ = _siapkan_win32()
    h = u.GetForegroundWindow()
    if not h:
        return False
    h = u.GetAncestor(h, 2) or h  # GA_ROOT
    n = u.GetWindowTextLengthW(h)
    if n <= 0:
        return False
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(h, buf, n + 1)
    return buf.value.strip().casefold() == judul.strip().casefold()


def layar_penuh_lain(judul: str) -> str:
    """Nama program kalau jendela paling depan = aplikasi LAYAR PENUH yang bukan RO (mis. Valorant,
    video fullscreen). "" kalau tidak. Hanya membaca posisi/judul jendela dari Windows."""
    u, _, k = _siapkan_win32()
    h = u.GetForegroundWindow()
    if not h:
        return ""
    h = u.GetAncestor(h, 2) or h  # GA_ROOT
    n = u.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(max(n, 0) + 1)
    u.GetWindowTextW(h, buf, n + 1)
    teks = buf.value.strip()
    if judul and teks.casefold() == judul.strip().casefold():
        return ""
    kelas = ctypes.create_unicode_buffer(256)
    u.GetClassNameW(h, kelas, 256)
    if kelas.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        return ""
    gaya = u.GetWindowLongW(h, -16)  # GWL_STYLE
    if u.IsZoomed(h) and (gaya & 0x00C00000) == 0x00C00000:  # jendela biasa di-maximize (ada judul)
        return ""

    r = wintypes.RECT()
    mi = _MI()
    mi.cbSize = ctypes.sizeof(_MI)
    mon = u.MonitorFromWindow(h, 2)  # MONITOR_DEFAULTTONEAREST
    if not mon or not u.GetWindowRect(h, ctypes.byref(r)) or not u.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return ""
    m = mi.rcMonitor
    if not (r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom):
        return ""
    nama = ""
    try:
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        hp = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if hp:
            try:
                jalur = ctypes.create_unicode_buffer(520)
                ukuran = wintypes.DWORD(520)
                if k.QueryFullProcessImageNameW(hp, 0, jalur, ctypes.byref(ukuran)):
                    nama = jalur.value.replace("/", "\\").rsplit("\\", 1)[-1]
            finally:
                k.CloseHandle(hp)
    except Exception:
        pass
    return nama or teks or kelas.value or "?"


def titik_milik(x: int, y: int, daftar_hwnd: set[int]) -> bool:
    """True kalau titik (x, y) di layar memang menampilkan salah satu jendela game
    (bukan jendela lain yang menutupinya, misalnya WhatsApp/Telegram)."""
    u, _, _ = _siapkan_win32()
    h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not h:
        return False
    akar = u.GetAncestor(h, 2) or h  # GA_ROOT
    return int(akar) in daftar_hwnd or int(h) in daftar_hwnd


def gelap(img: Image.Image) -> bool:
    """True kalau gambar nyaris hitam polos (layar mati / game fullscreen exclusive).
    Dicek di thumbnail mini 64x36 supaya sangat cepat (~0,1 ms)."""
    kecil = img.resize((64, 36), Image.NEAREST).convert("L")
    stat = ImageStat.Stat(kecil)
    return stat.mean[0] < 12 and stat.stddev[0] < 4


def sidik(img: Image.Image) -> Image.Image:
    """Versi mini (96x54 abu-abu) untuk membandingkan dua screenshot dengan sangat cepat."""
    return img.resize((96, 54), Image.NEAREST).convert("L")


def beda(a: Image.Image | None, b: Image.Image) -> float:
    """Rata-rata perbedaan piksel dua sidik (0 = persis sama, 255 = beda total)."""
    if a is None or a.size != b.size:
        return 255.0
    return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]


def ke_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def ke_jpg(img: Image.Image, kualitas: int = 85) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=kualitas)
    return buf.getvalue()
