"""OCR (baca tulisan dari gambar) + parser angka.

Urutan mesin OCR:
  1. OCR bawaan Windows (paket winocr) - tidak perlu install tambahan.
  2. Tesseract - cadangan, hanya dipakai kalau OCR Windows tidak bisa jalan
     atau kalau di config ditulis "mesin": "tesseract".

Cara baca: script mencari baris yang tulisannya mirip label (mis. "DMG Per Second"),
lalu mengambil angka di sebelah kanannya. Jadi posisi boleh bergeser sedikit.
"""
from __future__ import annotations

import asyncio
import difflib
import os
import re
import shutil
import threading
from dataclasses import dataclass

from PIL import Image, ImageOps

LABEL_TOTAL = "Total DMG"
LABEL_REKOR = "Highest Solo DMG Record"
VARIAN = ("asli", "kontras", "ambang")
TESSERACT_UMUM = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


class OcrError(Exception):
    pass


@dataclass
class Kata:
    teks: str
    x: float
    y: float
    w: float
    h: float


@dataclass
class HasilBaca:
    dps: int | None = None
    total: int | None = None
    rekor: int | None = None
    label_ketemu: bool = False
    teks: str = ""
    mesin: str = ""
    varian: str = ""
    kotak: tuple | None = None  # (x0, y0, x1, y1) letak baris hasil di dalam gambar
    panel: bool = False  # True = panel hasil asli (ada baris Total DMG / Highest Solo DMG Record di dekatnya)


# ---------------------------------------------------------------- parser angka

_PENGALI = {"": 1, "k": 1_000, "rb": 1_000, "m": 1_000_000, "jt": 1_000_000, "b": 1_000_000_000}
_POLA_ANGKA = re.compile(r"([\d.,]*\d[\d.,]*)(k|rb|m|jt|b)?")
_SALAH_BACA = str.maketrans({"O": "0", "o": "0", "l": "1", "I": "1", "|": "1", "S": "5"})


def parse_angka(teks: str) -> int | None:
    """Ubah tulisan jadi angka bulat.

    "52.140" -> 52140   "52,140" -> 52140   "52140" -> 52140
    "52.1K"  -> 52100   "1.2M"   -> 1200000 "1,234.5" -> 1235
    """
    if not teks:
        return None
    t = teks.strip().lower().replace(" ", "").strip(":;")
    m = _POLA_ANGKA.fullmatch(t)
    if not m:
        return None
    angka, akhiran = m.group(1).strip(".,"), m.group(2) or ""
    if not angka:
        return None
    bagian = re.split(r"[.,]", angka)
    pemisah = re.findall(r"[.,]", angka)
    if any(b == "" for b in bagian):
        return None
    if not pemisah:
        nilai = float(angka)
    else:
        ribuan_semua = 1 <= len(bagian[0]) <= 3 and all(len(b) == 3 for b in bagian[1:])
        if ribuan_semua and not akhiran:
            # 52.140 / 1,234,567 -> pemisah ribuan
            nilai = float("".join(bagian))
        elif ribuan_semua and akhiran and len(pemisah) > 1:
            nilai = float("".join(bagian))
        else:
            # pemisah terakhir = koma desimal, sisanya pemisah ribuan
            nilai = float("".join(bagian[:-1]) + "." + bagian[-1])
    return int(nilai * _PENGALI[akhiran] + 0.5)


def _perbaiki(teks: str) -> str:
    """Betulkan salah baca umum (O jadi 0, l jadi 1) HANYA kalau kata itu mayoritas angka."""
    t = teks.strip().strip(":;")
    digit = sum(c.isdigit() for c in t)
    if t and digit * 2 >= len(t):
        return t.translate(_SALAH_BACA)
    return t


def _mirip_angka(teks: str) -> bool:
    return _POLA_ANGKA.fullmatch(_perbaiki(teks).lower()) is not None


# ---------------------------------------------------------------- preprocessing

def siapkan_gambar(img: Image.Image, varian: str, perbesar: float = 2, ambang: int = 190) -> Image.Image:
    """Perbesar + (opsional) grayscale/threshold supaya tulisan lebih jelas."""
    w, h = img.size
    skala = max(1.0, float(perbesar))
    skala = min(skala, 4000 / max(w, h))  # jangan terlalu besar
    if skala > 1.01:
        img = img.resize((int(w * skala), int(h * skala)), Image.BILINEAR)
    if varian == "asli":
        return img.convert("RGB")
    abu = ImageOps.autocontrast(ImageOps.grayscale(img))
    if varian == "kontras":
        return abu
    # "ambang": tulisan terang -> hitam, latar -> putih
    return abu.point(lambda p: 0 if p >= ambang else 255)


# ---------------------------------------------------------------- mesin OCR

_windows_rusak: str | None = None
_bahasa_dipakai: dict[str, str] = {}
_winrt_tls = threading.local()


def _bahasa_windows(minta: str) -> str:
    if minta in _bahasa_dipakai:
        return _bahasa_dipakai[minta]
    from winrt.windows.media.ocr import OcrEngine

    ada = [b.language_tag for b in OcrEngine.available_recognizer_languages]
    if not ada:
        raise OcrError("Windows belum punya paket bahasa untuk OCR.")
    pilih = ada[0]
    if minta in ada:
        pilih = minta
    else:
        for b in ada:
            if b.lower().startswith(minta[:2].lower()):
                pilih = b
                break
    _bahasa_dipakai[minta] = pilih
    return pilih


def _winrt_engine(bahasa: str):
    """Cache OcrEngine & event loop per-thread (hindari buat-hapus ProactorEventLoop & COM tiap detik)."""
    engines = getattr(_winrt_tls, "engines", None)
    if engines is None:
        engines = {}
        _winrt_tls.engines = engines
    tag = _bahasa_windows(bahasa)
    eng = engines.get(tag)
    if eng is None:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine

        eng = OcrEngine.try_create_from_language(Language(tag))
        if eng is None:
            raise OcrError(f"OcrEngine Windows tidak mendukung bahasa {tag}.")
        engines[tag] = eng
    loop = getattr(_winrt_tls, "loop", None)
    if loop is None or loop.is_closed():
        loop = asyncio.new_event_loop()
        _winrt_tls.loop = loop
    return eng, loop


async def _winrt_recognize(eng, raw: bytes, w: int, h: int, fmt):
    from winrt.windows.graphics.imaging import SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    writer = DataWriter()
    writer.write_bytes(raw)
    sb = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), fmt, w, h)
    try:
        return await eng.recognize_async(sb)
    finally:
        sb.close()


def _ocr_windows(img: Image.Image, bahasa: str) -> list[Kata]:
    from winrt.windows.graphics.imaging import BitmapPixelFormat

    eng, loop = _winrt_engine(bahasa)
    # GRAY8 = 1 byte/piksel (4x lebih hemat RAM & lebih cepat dari RGBA8) dengan akurasi setara.
    abu = img if img.mode == "L" else img.convert("L")
    res = loop.run_until_complete(
        _winrt_recognize(eng, abu.tobytes(), abu.width, abu.height, BitmapPixelFormat.GRAY8)
    )
    kata = []
    for baris in res.lines:
        for w in baris.words:
            k = w.bounding_rect
            kata.append(Kata(w.text, k.x, k.y, k.width, k.height))
    return kata


def cari_tesseract(path_config: str = "") -> str | None:
    for calon in (path_config, shutil.which("tesseract"), TESSERACT_UMUM):
        if calon and os.path.isfile(calon):
            return calon
    return None


def _ocr_tesseract(img: Image.Image, path_config: str) -> list[Kata]:
    exe = cari_tesseract(path_config)
    if not exe:
        raise OcrError("Tesseract belum terpasang (lihat README bagian Tesseract).")
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = exe
    d = pytesseract.image_to_data(img, config="--psm 11", output_type=pytesseract.Output.DICT)
    kata = []
    for i, t in enumerate(d["text"]):
        if t.strip():
            kata.append(Kata(t.strip(), d["left"][i], d["top"][i], d["width"][i], d["height"][i]))
    return kata


def _jalankan_mesin(img: Image.Image, cfg_ocr: dict) -> tuple[list[Kata], str]:
    global _windows_rusak
    mesin = str(cfg_ocr.get("mesin", "auto")).lower()
    if mesin in ("auto", "windows") and _windows_rusak is None:
        try:
            return _ocr_windows(img, cfg_ocr.get("bahasa", "en-US")), "windows"
        except Exception as e:  # winocr tidak ada / bahasa tidak ada / dll
            if mesin == "windows":
                raise OcrError(f"OCR Windows gagal: {e}") from e
            _windows_rusak = str(e)
    if mesin == "windows":
        raise OcrError(f"OCR Windows gagal: {_windows_rusak}")
    try:
        return _ocr_tesseract(img, cfg_ocr.get("tesseract_path", "")), "tesseract"
    except OcrError as e:
        if _windows_rusak:
            raise OcrError(f"OCR Windows gagal ({_windows_rusak}) dan cadangan juga gagal: {e}") from e
        raise


# ---------------------------------------------------------------- tafsir hasil

def _kelompokkan_baris(kata: list[Kata]) -> list[list[Kata]]:
    """Kumpulkan kata yang tingginya sejajar jadi satu baris, urut kiri ke kanan."""
    baris: list[list[Kata]] = []
    for k in sorted(kata, key=lambda k: k.y + k.h / 2):
        cy = k.y + k.h / 2
        for b in baris:
            rata_cy = sum(x.y + x.h / 2 for x in b) / len(b)
            rata_h = sum(x.h for x in b) / len(b)
            if abs(cy - rata_cy) <= 0.6 * max(k.h, rata_h):
                b.append(k)
                break
        else:
            baris.append([k])
    for b in baris:
        b.sort(key=lambda k: k.x)
    return baris


def _norm(teks: str) -> str:
    return re.sub(r"[^a-z0-9]", "", teks.lower())


def _semua_label(baris: list[list[Kata]], label: str) -> list[tuple[int | None, float, list[Kata], bool]]:
    """Semua tempat tulisan yang mirip `label`: daftar (angka, skor, kata label+angka, angka disingkat?).

    "Disingkat" = angkanya pakai K/M/B (mis. "4.9M"). Itu ciri meteran DPS saat bertarung;
    layar hasil VICTORY selalu menulis angka lengkap (mis. "4900000").

    Satu "baris" bisa ikut berisi tulisan lain yang kebetulan sejajar (jendela lain, monitor
    sebelah), jadi yang dicari adalah potongan kata yang mirip label, lalu angka TEPAT di
    kanannya.
    """
    target = _norm(label)
    jumlah_kata = max(1, len(label.split()))
    calon = []
    for b in baris:
        terbaik = None
        for s in range(len(b)):
            if _mirip_angka(b[s].teks):
                continue
            for e in range(s + 1, min(len(b), s + jumlah_kata + 2) + 1):
                if _mirip_angka(b[e - 1].teks):
                    break
                teks = _norm("".join(k.teks for k in b[s:e]))
                if not teks:
                    continue
                skor = 1.0 if target in teks and len(teks) <= len(target) + 12 else \
                    difflib.SequenceMatcher(None, target, teks).ratio()
                if skor < 0.85:  # 0.75 terlalu longgar: "DMG Record" sempat dikira "DMG Per Second"
                    continue
                # Angka: kata-kata angka yang menyambung tepat setelah label.
                # Potongan angka (mis. "52" "140") hanya disambung kalau jaraknya rapat.
                j = e
                while j < len(b) and _mirip_angka(b[j].teks) and (
                        j == e or b[j].x - (b[j - 1].x + b[j - 1].w) <= 0.8 * b[j - 1].h):
                    j += 1
                angka_kata = b[e:j]
                jarak_ok = bool(angka_kata) and angka_kata[0].x - (b[e - 1].x + b[e - 1].w) <= 30 * b[e - 1].h
                teks_angka = "".join(_perbaiki(k.teks) for k in angka_kata)
                angka = parse_angka(teks_angka) if jarak_ok else None
                singkat = angka is not None and any(c.isalpha() for c in teks_angka)
                nilai = (angka is not None, skor)
                if terbaik is None or nilai > terbaik[0]:
                    terbaik = (nilai, angka, skor, b[s:e] + (angka_kata if jarak_ok else []), singkat)
        if terbaik:
            calon.append(terbaik[1:])
    return calon


def _cari_label(baris: list[list[Kata]], label: str):
    """Cari tulisan yang mirip `label`.

    Mengembalikan (angka di kanannya, label ketemu?, kata-kata label+angka).
    Yang punya angka diutamakan (penting saat membaca satu layar penuh,
    karena tulisan yang sama bisa muncul di jendela lain tanpa angka).
    """
    calon = _semua_label(baris, label)
    if not calon:
        return None, False, [], False
    angka, _, kata, singkat = max(calon, key=lambda c: (c[0] is not None, c[1]))
    return angka, True, kata, singkat


def tafsir(kata: list[Kata], label: str) -> HasilBaca:
    baris = _kelompokkan_baris(kata)
    hasil = HasilBaca(teks="\n".join(" ".join(k.teks for k in b) for b in baris))
    if not label.strip():
        # Mode "angka saja": area cuma berisi angka, tanpa label.
        calon = [parse_angka(_perbaiki(k.teks)) for k in kata if _mirip_angka(k.teks)]
        calon = [c for c in calon if c is not None]
        if calon:
            hasil.dps = max(calon)
            hasil.label_ketemu = True
        return hasil
    # Tulisan "DMG Per Second" bisa muncul lebih dari sekali di layar: panel hasil VICTORY,
    # dan juga meteran DPS saat bertarung ("DMG Per Second 4.9M" + "Total DMG 93.8M").
    # Ciri panel hasil asli:
    #   - angkanya ditulis lengkap (meteran pakai singkatan K/M), dan
    #   - ada baris "Highest Solo DMG Record", atau baris "Total DMG" berangka lengkap, di dekatnya.
    pilihan = None
    for angka, skor, b_dps, dps_singkat in _semua_label(baris, label):
        tinggi = max(k.h for k in b_dps)
        tengah = sum(k.y + k.h / 2 for k in b_dps) / len(b_dps)
        kiri, kanan = min(k.x for k in b_dps), max(k.x + k.w for k in b_dps)

        def satu_panel(b):
            cy = sum(k.y + k.h / 2 for k in b) / len(b)
            bx0, bx1 = min(k.x for k in b), max(k.x + k.w for k in b)
            return abs(cy - tengah) <= 6 * tinggi and bx0 < kanan and bx1 > kiri

        dekat = [b for b in baris if b is not b_dps and satu_panel(b)]
        total, _, b_total, total_singkat = _cari_label(dekat, LABEL_TOTAL)
        rekor, ada_rekor, b_rekor, _ = _cari_label(dekat, LABEL_REKOR)
        panel = not dps_singkat and (ada_rekor or (total is not None and not total_singkat))
        nilai = (angka is not None, panel, skor)
        if pilihan is None or nilai > pilihan[0]:
            pilihan = (nilai, angka, total, rekor, panel, list(b_dps) + b_total + b_rekor)
    if pilihan is None:
        return hasil
    _, hasil.dps, hasil.total, hasil.rekor, hasil.panel, terpakai = pilihan
    hasil.label_ketemu = True
    hasil.kotak = (min(k.x for k in terpakai), min(k.y for k in terpakai),
                   max(k.x + k.w for k in terpakai), max(k.y + k.h for k in terpakai))
    return hasil


def baca_hasil(img: Image.Image, label: str, cfg_ocr: dict, varian_dicoba=VARIAN) -> HasilBaca:
    """Fungsi utama: gambar -> HasilBaca. Mencoba beberapa cara preprocessing."""
    terbaik = HasilBaca()
    for varian in varian_dicoba:
        siap = siapkan_gambar(img, varian, cfg_ocr.get("perbesar", 2), cfg_ocr.get("ambang", 190))
        kata, mesin = _jalankan_mesin(siap, cfg_ocr)
        hasil = tafsir(kata, label)
        hasil.mesin, hasil.varian = mesin, varian
        if hasil.kotak:
            skala = siap.width / img.width  # kembalikan ke ukuran gambar asli
            hasil.kotak = tuple(int(v / skala) for v in hasil.kotak)
        if _yakin(hasil):
            return hasil
        if _lebih_baik(hasil, terbaik):
            terbaik = hasil
    return terbaik


# Damage Challenge berlangsung sekitar 2 menit, jadi Total DMG / DPS selalu sekitar 116-120.
# Dari 270+ screenshot asli: semuanya di 110-120. Kalau jauh dari itu, ada angka yang salah baca
# (mis. tertutup efek di layar), dan cara baca lain dicoba dulu.
DETIK_MIN, DETIK_MAX = 95, 135


def konsisten(h: HasilBaca) -> bool:
    if not h.dps or not h.total:
        return True
    return DETIK_MIN <= h.total / h.dps <= DETIK_MAX


def _yakin(h: HasilBaca) -> bool:
    return h.dps is not None and h.panel and konsisten(h)


def _nilai(h: HasilBaca) -> tuple:
    return (h.dps is not None, h.panel, konsisten(h), h.label_ketemu)


def _lebih_baik(a: HasilBaca, b: HasilBaca) -> bool:
    return not b.mesin or _nilai(a) > _nilai(b)


def cari_di_layar(img: Image.Image, label: str, cfg_ocr: dict) -> HasilBaca:
    """Mode OTOMATIS: cari panel hasil di screenshot satu layar penuh (tanpa setup area).

    Dibaca ukuran asli dulu (~40 ms). TIDAK pernah memperbesar seluruh layar 2x (4K) agar
    CPU/FPS game tidak drop; kalau panel/label terlihat tapi angkanya meragukan, hanya
    potongan kecil di sekitar panel yang diperbesar dan dibaca ulang.
    """
    kata1, mesin1 = _jalankan_mesin(img, cfg_ocr)
    terbaik = tafsir(kata1, label)
    terbaik.mesin, terbaik.varian = mesin1, "asli"
    if _yakin(terbaik):
        return terbaik

    meteran = terbaik.label_ketemu and not terbaik.panel and terbaik.dps is not None  # HUD saat bertarung
    if meteran:
        return terbaik

    # Kalau kotak panel ketemu tapi angkanya meragukan -> baca ulang potongan panel saja.
    kotak_fokus = terbaik.kotak
    if kotak_fokus is None and re.search(r"dmg|second|total|record", terbaik.teks, re.I):
        # Ada tanda-tanda kata panel (mis. huruf terlalu kecil di 1x) -> cari koordinat kata kunci
        # lalu crop area sekitar kata kunci itu saja (bukan seluruh layar 2x!).
        cocok = [k for k in kata1 if re.search(r"dmg|second|total|record", k.teks, re.I)]
        if cocok:
            x0 = min(k.x for k in cocok)
            y0 = min(k.y for k in cocok)
            x1 = max(k.x + k.w for k in cocok)
            y1 = max(k.y + k.h for k in cocok)
            # Hanya crop kalau region-nya cukup terfokus (< 70% luas layar), beri padding cukup untuk angka di kanan
            if (x1 - x0) < img.width * 0.7 and (y1 - y0) < img.height * 0.7:
                kotak_fokus = (int(x0), int(y0), int(min(img.width, x1 + img.width * 0.28)), int(y1))

    if kotak_fokus:
        x0, y0, x1, y1 = kotak_fokus
        kiri, atas = max(0, int(x0) - 60), max(0, int(y0) - 45)
        kanan, bawah = min(img.width, int(x1) + 60), min(img.height, int(y1) + 45)
        if kanan - kiri >= 30 and bawah - atas >= 20:
            potong = img.crop((kiri, atas, kanan, bawah))
            varian = VARIAN if terbaik.panel else ("asli", "kontras")
            skala = 3 if terbaik.panel else 2
            hasil = baca_hasil(potong, label, dict(cfg_ocr, perbesar=skala), varian)
            if hasil.kotak:
                hx0, hy0, hx1, hy1 = hasil.kotak
                hasil.kotak = (kiri + hx0, atas + hy0, kiri + hx1, atas + hy1)
            elif terbaik.kotak:
                hasil.kotak = terbaik.kotak
            if _lebih_baik(hasil, terbaik):
                # Pertahankan teks layar penuh agar detektor halaman (Status/Enchant/Statistics) tetap jalan
                if not hasil.panel and terbaik.teks:
                    hasil.teks = terbaik.teks
                terbaik = hasil
    return terbaik
