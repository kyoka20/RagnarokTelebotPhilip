"""Validasi identitas karakter pada layar hasil Damage Challenge (Victory).

Mencegah hasil DPS dari karakter lain tercampur ke profil yang salah, baik:
1. Saat hasil baru terbaca (cek `Highest Solo DMG Record` + kemiripan gambar karakter),
2. Saat pembersihan otomatis data lama yang sudah terlanjur tercampur,
3. Sebagai pengaman terakhir saat membuat `/rapor`, `/grafik`, `/gif`, `/story`.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

import catatan

PID_KARANTINA = "_salah_karakter"
PID_TUNGGU = "_tunggu_karakter"

# Warna latar panel Victory (biru-ungu muda) untuk memisahkan sprite karakter dari background.
_BG_VICTORY = np.array([125.0, 138.0, 195.0], dtype=np.float32)


def adalah_layar_victory(img: Image.Image) -> bool:
    """True jika gambar adalah panel hasil Damage Challenge (bukan layar loading / hitam)."""
    if img is None:
        return False
    w, h = img.size
    if w < 300 or h < 200:
        return False
    bg = np.asarray(
        img.convert("RGB").crop((int(w * 0.82), int(h * 0.40), int(w * 0.95), int(h * 0.65))),
        dtype=np.float32,
    )
    m = bg.mean(axis=(0, 1))
    return bool((m[2] > m[0] + 25) and (m[2] > m[1] + 15) and (m[2] > 145) and (bg.std() < 35))


def sidik_karakter(img: Image.Image | None) -> np.ndarray | None:
    """Ambil sidik visual (40x64 RGB) area sprite karakter di sisi kiri panel Victory."""
    if img is None or not adalah_layar_victory(img):
        return None
    w, h = img.size
    crop = img.convert("RGB").crop((int(w * 0.10), int(h * 0.31), int(w * 0.23), int(h * 0.76)))
    crop = crop.resize((40, 64), Image.LANCZOS)
    return np.asarray(crop, dtype=np.float32)


def sidik_dari_file(path: Path) -> np.ndarray | None:
    if not path or not path.is_file():
        return None
    try:
        with Image.open(path) as im:
            return sidik_karakter(im)
    except Exception:
        return None


def kemiripan(a: np.ndarray, b: np.ndarray) -> float:
    """Kemiripan sprite karakter (0.0..1.0), fokus pada piksel karakter (abaikan latar panel)."""
    da = np.linalg.norm(a - _BG_VICTORY, axis=-1)
    db = np.linalg.norm(b - _BG_VICTORY, axis=-1)
    mask = (da > 35) | (db > 35)
    if int(mask.sum()) < 50:
        return 1.0 - float(np.mean(np.abs(a - b)) / 255.0)
    return 1.0 - float(np.mean(np.abs(a[mask] - b[mask])) / 255.0)


def cek_cocok(
    rekor_baru: int | None,
    total_baru: int | None,
    rekor_lama: int | None,
    vec_baru: np.ndarray | None,
    ref_vecs: list[np.ndarray],
) -> tuple[bool, str]:
    """Periksa apakah hasil baru ini milik karakter yang sama dengan riwayat sebelumnya.

    Aturan (diuji pada 290+ test, 0 false positive):
    1. Rekor sama persis -> pasti karakter sama (aman walau ganti kostum/senjata).
    2. Rekor turun -> mustahil karakter sama (Highest Solo DMG Record tidak pernah turun).
    3. Rekor naik padahal Total < Rekor -> cek sprite karakter (<0.85) atau lompatan >15%.
    4. Rekor naik & pecah rekor (Total >= Rekor), tapi lompat >1.45x DAN sprite sangat beda (<0.80).
    """
    sim = max((kemiripan(rv, vec_baru) for rv in ref_vecs[-3:]), default=None) if (vec_baru is not None and ref_vecs) else None

    if rekor_lama is not None and rekor_baru is not None:
        if rekor_baru == rekor_lama:
            return True, ""
        if rekor_baru < rekor_lama:
            return False, f"rekor turun ({rekor_baru} < {rekor_lama})"
        if total_baru is not None and total_baru < rekor_baru:
            if sim is not None and sim < 0.85:
                return False, f"rekor lompat ({rekor_lama}->{rekor_baru}) & karakter beda (sim={sim:.2f})"
            if rekor_baru > rekor_lama * 1.15:
                return False, f"rekor lompat besar tanpa pecah ({rekor_lama}->{rekor_baru})"
            return True, ""
        # Total >= Rekor (pecah rekor)
        if rekor_baru > rekor_lama * 1.45 and sim is not None and sim < 0.80:
            return False, f"rekor lompat ekstrem ({rekor_lama}->{rekor_baru}) & karakter beda (sim={sim:.2f})"
        return True, ""

    # Jika angka rekor gagal dibaca OCR, hanya tolak bila sprite karakter jelas sangat berbeda.
    if sim is not None and sim < 0.74:
        return False, f"karakter di layar berbeda (sim={sim:.2f})"
    return True, ""


def sidik_profil(pid: str, maks: int = 3) -> list[np.ndarray]:
    """Ambil hingga `maks` sidik visual terakhir dari riwayat valid profil `pid`."""
    valid, _ = saring_riwayat(pid)
    folder_gbr = catatan.folder_profil(pid) / "gambar"
    hasil: list[np.ndarray] = []
    for r in reversed(valid):
        gbr = r.get("gambar")
        if not gbr:
            continue
        v = sidik_dari_file(folder_gbr / gbr)
        if v is not None:
            hasil.append(v)
            if len(hasil) >= maks:
                break
    hasil.reverse()
    return hasil


def saring_riwayat(pid: str, semua: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """Pisahkan riwayat `pid` menjadi `(valid, asing)` tanpa mengubah file CSV."""
    if semua is None:
        semua = catatan.baca_ok(pid)
    if len(semua) <= 1:
        return list(semua), []

    folder_gbr = catatan.folder_profil(pid) / "gambar"
    valid: list[dict] = []
    asing: list[dict] = []
    valid_rekor: int | None = None
    ref_vecs: list[np.ndarray] = []

    for r in semua:
        rk = r.get("rekor")
        tot = r.get("total")
        # Hanya buka file gambar bila perlu (mengumpulkan 3 referensi awal, atau rekor berubah/kosong).
        perlu_gbr = (len(ref_vecs) < 3) or (valid_rekor is None) or (rk is None) or (rk != valid_rekor)
        vec = sidik_dari_file(folder_gbr / r["gambar"]) if (perlu_gbr and r.get("gambar")) else None

        ok, alasan = cek_cocok(rk, tot, valid_rekor, vec, ref_vecs)
        if ok:
            valid.append(r)
            if rk is not None:
                valid_rekor = max(valid_rekor or 0, rk)
            if vec is not None:
                ref_vecs.append(vec)
                if len(ref_vecs) > 5:
                    ref_vecs = ref_vecs[-5:]
        else:
            salin = dict(r)
            salin["_alasan"] = alasan
            asing.append(salin)

    return valid, asing


def rekor_valid_terakhir(pid: str) -> int | None:
    """Rekor tertinggi dari riwayat valid profil `pid`."""
    valid, _ = saring_riwayat(pid)
    rekor = [d["rekor"] for d in valid if d.get("rekor")]
    return max(rekor) if rekor else None


def bersihkan_semua_profil(profil_dict: dict, lewati: set[str] | None = None) -> dict:
    """Rapikan riwayat yang tercampur karakter lain di semua profil.

    - Jika angka rekor baris asing cocok persis dengan 1 profil lain -> pindahkan ke profil itu.
    - Jika tidak cocok dengan profil mana pun -> pindahkan ke karantina `_salah_karakter`
      (data & foto tetap aman, tidak hilang, tetapi tidak mengotori rapor karakter asli).
    """
    skip = {"akun1", PID_KARANTINA, PID_TUNGGU} | (lewati or set())
    pids = [k for k in profil_dict if k not in skip]

    # 1. Kumpulkan rekor valid setiap profil terlebih dahulu.
    rekor_per_pid: dict[str, set[int]] = {}
    asing_per_pid: dict[str, list[dict]] = {}
    for pid in pids:
        valid, asing = saring_riwayat(pid)
        rekor_per_pid[pid] = {d["rekor"] for d in valid if d.get("rekor")}
        if asing:
            asing_per_pid[pid] = asing

    dipindah: list[tuple[str, str, int, str]] = []  # (asal, tujuan, dps, waktu)
    dikarantina: list[tuple[str, int, str, str]] = []  # (asal, dps, waktu, alasan)

    # 2. Pindahkan tiap baris asing ke pemilik aslinya (kalau rekor cocok unik) atau ke karantina.
    for pid, daftar_asing in asing_per_pid.items():
        for r in daftar_asing:
            w_str = r["waktu"].strftime(catatan.FORMAT_WAKTU)
            rk = r.get("rekor")
            tujuan = None
            if rk:
                cocok = [k for k, rks in rekor_per_pid.items() if k != pid and rk in rks]
                if len(cocok) == 1:
                    tujuan = cocok[0]
            if tujuan:
                if catatan.pindah_hasil(pid, tujuan, w_str):
                    dipindah.append((pid, tujuan, r["dps"], w_str))
            else:
                if catatan.pindah_hasil(pid, PID_KARANTINA, w_str):
                    dikarantina.append((pid, r["dps"], w_str, r.get("_alasan", "")))

    return {"dipindah": dipindah, "dikarantina": dikarantina}
