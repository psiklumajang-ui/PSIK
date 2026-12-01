"""Klasifikasi nilai sel: membedakan nol, kosong, tidak tersedia, tidak terbaca, dan tidak relevan."""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# Status nilai
ANGKA = "angka"
NOL = "nol"
PERSEN = "persen"
TEKS = "teks"
KOSONG = "kosong"
TIDAK_TERSEDIA = "tidak_tersedia"
TIDAK_TERBACA = "tidak_terbaca"
TIDAK_RELEVAN = "tidak_relevan"

STATUS_LABEL = {
    ANGKA: "Angka",
    NOL: "Nol",
    PERSEN: "Persentase",
    TEKS: "Teks",
    KOSONG: "Kosong",
    TIDAK_TERSEDIA: "Tidak tersedia",
    TIDAK_TERBACA: "Tidak terbaca",
    TIDAK_RELEVAN: "Tidak relevan",
}
NUMERIC_STATUSES = {ANGKA, NOL, PERSEN}

_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#N/A", "#NAME?", "#NUM!", "#NULL!", "#SPILL!", "#CALC!"}
_NA = {"-", "–", "—", "n/a", "na", "n.a", "n.a.", "tidak tersedia", "belum tersedia", "t.a", "ta", "tdk tersedia", "--"}
_NR = {"tidak relevan", "tdk relevan", "tidak berlaku", "n.r", "nr"}

_NUM_RE = re.compile(r"^[-+]?(rp\.?\s*)?[-+]?[\d.,\s]+(\s*%)?$", re.I)


def norm_text(s: Any) -> str:
    if s is None:
        return ""
    s = unicodedata.normalize("NFKC", str(s))
    s = s.replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_key(s: Any) -> str:
    """Normalisasi untuk pencocokan: huruf kecil, tanpa tanda baca berlebih."""
    s = norm_text(s).lower()
    s = re.sub(r"[\"'`“”‘’]", "", s)
    s = re.sub(r"[^\w%./ -]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_number(text: str) -> float | None:
    """Mengurai angka format Indonesia/Inggris: '1.234.567,89', '1,234.5', 'Rp 1.000', '85,5%'."""
    t = norm_text(text).lower().replace(" ", "")
    t = t.replace("rp.", "").replace("rp", "").replace("%", "")
    if not t or not re.fullmatch(r"[-+]?[\d.,]+", t):
        return None
    neg = t.startswith("-")
    t = t.lstrip("+-")
    if "," in t and "." in t:
        if t.rfind(",") > t.rfind("."):  # 1.234,5 (Indonesia)
            t = t.replace(".", "").replace(",", ".")
        else:  # 1,234.5
            t = t.replace(",", "")
    elif "," in t:
        # Konvensi Indonesia: koma tunggal = desimal; koma ganda = pemisah ribuan
        t = t.replace(",", "") if t.count(",") > 1 else t.replace(",", ".")
    elif "." in t:
        parts = t.split(".")
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3 and parts[0] not in ("0", "")):
            t = t.replace(".", "")  # 1.234 atau 1.234.567 (ribuan)
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def classify(raw: Any, formula_uncomputed: bool = False) -> tuple[Any, str]:
    """Mengembalikan (nilai, status)."""
    if formula_uncomputed:
        return None, TIDAK_TERBACA
    if raw is None:
        return None, KOSONG
    if isinstance(raw, bool):
        return str(raw), TEKS
    if isinstance(raw, (int, float)):
        if raw != raw:  # NaN
            return None, TIDAK_TERBACA
        v = float(raw)
        return (v, NOL if v == 0 else ANGKA)
    s = norm_text(raw)
    if s == "":
        return None, KOSONG
    if s.upper() in _ERRORS:
        return s, TIDAK_TERBACA
    low = s.lower()
    if low in _NA:
        return s, TIDAK_TERSEDIA
    if low in _NR:
        return s, TIDAK_RELEVAN
    if _NUM_RE.match(s) and re.search(r"\d", s):
        v = parse_number(s)
        if v is not None:
            if s.endswith("%"):
                return v, PERSEN
            return v, (NOL if v == 0 else ANGKA)
    return s, TEKS


def is_numeric(f: dict | None) -> bool:
    return bool(f) and f.get("s") in NUMERIC_STATUSES


def display(f: dict | None) -> str:
    if not f:
        return "(tidak ada kolom)"
    s = f.get("s")
    v = f.get("v")
    if s in (KOSONG,):
        return "(kosong)"
    if s == TIDAK_TERBACA:
        return f"(tidak terbaca{': ' + str(v) if v else ''})"
    if s in NUMERIC_STATUSES:
        return fmt_num(v) + ("%" if s == PERSEN else "")
    return str(v)


def fmt_num(v: Any) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", ".")
    s = f"{x:,.2f}".rstrip("0").rstrip(".")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


KODE_RE = re.compile(r"^\s*[A-Z]?\d{1,2}(\s*\.\s*[0-9A-Za-z]{1,5}){0,7}\s*$")


def norm_kode(s: Any) -> str:
    t = norm_text(s)
    if not t:
        return ""
    if isinstance(s, float) and s.is_integer():
        t = str(int(s))
    t = re.sub(r"\s*\.\s*", ".", t).strip(" .")
    return t if KODE_RE.match(t) else ""


def level_from_kode(kode: str, mapping: dict[str, str] | None = None) -> str | None:
    if not kode:
        return None
    mapping = mapping or {"1": "urusan", "2": "bidang", "3": "program", "5": "kegiatan", "6": "subkegiatan"}
    return mapping.get(str(len(kode.split("."))))


def similarity(a: str, b: str) -> float:
    """Kemiripan token (Jaccard + rasio urutan) untuk semantic matching sederhana tanpa layanan eksternal."""
    from difflib import SequenceMatcher

    a, b = norm_key(a), norm_key(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    stop = {"dan", "yang", "di", "ke", "dari", "pada", "untuk", "dalam", "atau", "the", "of"}
    ta = {w for w in a.split() if w not in stop}
    tb = {w for w in b.split() if w not in stop}
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0
    seq = SequenceMatcher(None, a, b).ratio()
    return round(0.5 * jac + 0.5 * seq, 3)
