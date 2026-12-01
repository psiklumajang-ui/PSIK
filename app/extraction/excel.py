"""Pembacaan Excel (XLSX/XLS): seluruh sheet, header bertingkat, merged cells, referensi sel."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openpyxl.utils import get_column_letter

from . import values as V

MAX_ROWS = 6000
MAX_COLS = 80

# kata kunci umum header tabel perencanaan (untuk deteksi baris header)
HEADER_WORDS = re.compile(
    r"\b(no|kode|program|kegiatan|sub ?kegiatan|indikator|satuan|target|tahun|pagu|lokasi|lokus|sumber|"
    r"capaian|realisasi|sasaran|tujuan|uraian|urusan|kinerja|dana|rp|kelompok|keterangan|iku|iki|definisi|rumus|"
    r"jumlah|pendanaan|sdm|pegawai|bidang|nomenklatur|permasalahan|isu|usulan)\b",
    re.I,
)


@dataclass
class SheetData:
    name: str
    cells: dict[tuple[int, int], Any] = field(default_factory=dict)
    uncomputed: set[tuple[int, int]] = field(default_factory=set)
    percent: set[tuple[int, int]] = field(default_factory=set)
    merged: list[tuple[int, int, int, int]] = field(default_factory=list)  # r1,c1,r2,c2 (1-based, inklusif)
    max_row: int = 0
    max_col: int = 0
    hidden: bool = False

    def merged_origin(self) -> dict[tuple[int, int], tuple[int, int]]:
        m = {}
        for r1, c1, r2, c2 in self.merged:
            for r in range(r1, r2 + 1):
                for c in range(c1, c2 + 1):
                    m[(r, c)] = (r1, c1)
        return m


class UnreadableWorkbook(Exception):
    pass


def load_workbook_any(path: Path, ext: str) -> list[SheetData]:
    if ext == "xlsx":
        return _load_xlsx(path)
    if ext == "xls":
        return _load_xls(path)
    raise UnreadableWorkbook(f"Ekstensi {ext} bukan Excel")


def _load_xlsx(path: Path) -> list[SheetData]:
    import openpyxl

    try:
        wb_v = openpyxl.load_workbook(path, data_only=True)
        wb_f = openpyxl.load_workbook(path, data_only=False)
    except Exception as e:  # berkas rusak/terenkripsi
        raise UnreadableWorkbook(f"Berkas Excel tidak dapat dibuka: {e}") from e
    out = []
    for ws in wb_v.worksheets:
        wsf = wb_f[ws.title]
        sd = SheetData(name=ws.title, hidden=ws.sheet_state != "visible")
        sd.max_row = min(ws.max_row or 0, MAX_ROWS)
        sd.max_col = min(ws.max_column or 0, MAX_COLS)
        for row in ws.iter_rows(min_row=1, max_row=sd.max_row, max_col=sd.max_col):
            for cell in row:
                if cell.value is not None:
                    sd.cells[(cell.row, cell.column)] = cell.value
                    if isinstance(cell.value, (int, float)) and "%" in str(cell.number_format or ""):
                        sd.percent.add((cell.row, cell.column))
        for row in wsf.iter_rows(min_row=1, max_row=sd.max_row, max_col=sd.max_col):
            for cell in row:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and sd.cells.get((cell.row, cell.column)) is None:
                    sd.uncomputed.add((cell.row, cell.column))
        for rng in ws.merged_cells.ranges:
            sd.merged.append((rng.min_row, rng.min_col, rng.max_row, rng.max_col))
        out.append(sd)
    return out


def _load_xls(path: Path) -> list[SheetData]:
    import xlrd

    try:
        book = xlrd.open_workbook(str(path), formatting_info=True)
    except Exception:
        try:
            book = xlrd.open_workbook(str(path))
        except Exception as e:
            raise UnreadableWorkbook(f"Berkas XLS tidak dapat dibuka: {e}") from e
    out = []
    for sh in book.sheets():
        sd = SheetData(name=sh.name, hidden=bool(getattr(sh, "visibility", 0)))
        sd.max_row = min(sh.nrows, MAX_ROWS)
        sd.max_col = min(sh.ncols, MAX_COLS)
        for r in range(sd.max_row):
            for c in range(sd.max_col):
                cell = sh.cell(r, c)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                if cell.ctype == xlrd.XL_CELL_ERROR:
                    v = xlrd.error_text_from_code.get(cell.value, "#ERR")
                elif cell.ctype == xlrd.XL_CELL_DATE:
                    v = xlrd.xldate_as_datetime(cell.value, book.datemode).date().isoformat()
                else:
                    v = cell.value
                sd.cells[(r + 1, c + 1)] = v
        for (rlo, rhi, clo, chi) in getattr(sh, "merged_cells", []):
            sd.merged.append((rlo + 1, clo + 1, rhi, chi))
        out.append(sd)
    return out


def cell_ref(r: int, c: int) -> str:
    return f"{get_column_letter(c)}{r}"


# ------------------------------------------------------------------ preview
def preview(path: Path, ext: str, max_rows: int = 200) -> list[dict]:
    sheets = load_workbook_any(path, ext)
    out = []
    for sd in sheets:
        origin = sd.merged_origin()
        spans = {(r1, c1): (r2 - r1 + 1, c2 - c1 + 1) for r1, c1, r2, c2 in sd.merged}
        rows = []
        for r in range(1, min(sd.max_row, max_rows) + 1):
            cells = []
            for c in range(1, sd.max_col + 1):
                o = origin.get((r, c))
                if o and o != (r, c):
                    continue  # tertutup merged cell
                rs, cs = spans.get((r, c), (1, 1))
                raw = sd.cells.get((r, c))
                _, st = V.classify(raw, (r, c) in sd.uncomputed)
                cells.append({"v": "" if raw is None else (V.fmt_num(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else str(raw)),
                              "rs": rs, "cs": cs, "ref": cell_ref(r, c), "st": st})
            rows.append({"r": r, "cells": cells})
        out.append({"name": sd.name, "hidden": sd.hidden, "rows": rows, "total_rows": sd.max_row, "cols": sd.max_col})
    return out


# ------------------------------------------------------------------ parsing tabel
def _header_text(sd: SheetData, r: int, c: int, origin) -> str:
    o = origin.get((r, c), (r, c))
    v = sd.cells.get(o)
    return V.norm_text(v) if v is not None else ""


def _row_hits(sd: SheetData, r: int, origin) -> int:
    """Jumlah sel header berbeda pada baris r (sel gabungan dihitung sekali; judul selebar tabel diabaikan)."""
    hits = 0
    for c in range(1, sd.max_col + 1):
        o = origin.get((r, c), (r, c))
        if o != (r, c):
            continue
        span = next((c2 - c1 + 1 for r1, c1, r2, c2 in sd.merged if (r1, c1) == o), 1)
        if span >= max(4, sd.max_col - 1):
            continue
        v = sd.cells.get(o)
        t = V.norm_text(v) if v is not None else ""
        if t and not isinstance(v, (int, float)) and HEADER_WORDS.search(t):
            hits += 1
    return hits


def _is_numbering_row(sd: SheetData, r: int) -> bool:
    vals = [sd.cells.get((r, c)) for c in range(1, sd.max_col + 1)]
    vals = [v for v in vals if v is not None and str(v).strip() != ""]
    if len(vals) < 3:
        return False
    nums = []
    for v in vals:
        s = str(v).strip().rstrip(".")
        if re.fullmatch(r"\(?\d{1,2}\)?(\s*=\s*.*)?", s) or re.fullmatch(r"\d{1,2}(\.0)?", s):
            nums.append(s)
    return len(nums) >= 0.8 * len(vals)


def find_header(sd: SheetData, scan_rows: int = 30) -> tuple[int, int] | None:
    origin = sd.merged_origin()
    best_r, best_h = None, 0
    for r in range(1, min(sd.max_row, scan_rows) + 1):
        h = _row_hits(sd, r, origin)
        if h > best_h:
            best_r, best_h = r, h
    if best_r is None or best_h < 2:
        return None
    start = best_r
    end = best_r
    # perluas ke atas: baris induk header bertingkat (merged yang menjangkau baris terpilih atau baris ber-kata kunci)
    while start > 1 and best_r - start < 3:
        up = start - 1
        spans_down = any(r1 <= up and r2 >= start and (c2 - c1 + 1) < max(4, sd.max_col - 1) for r1, c1, r2, c2 in sd.merged)
        if spans_down or _row_hits(sd, up, origin) >= 2:
            start = up
        else:
            break
    # perluas ke bawah selama merged header atau baris sub-header (K, Rp, tahun) tanpa kode data
    for r1, c1, r2, c2 in sd.merged:
        if start <= r1 <= best_r and r2 > end and r2 - best_r <= 3:
            end = r2
    r = end + 1
    while r <= min(sd.max_row, best_r + 4):
        if _is_numbering_row(sd, r):
            break
        vals = [sd.cells.get((r, c)) for c in range(1, sd.max_col + 1)]
        vals = [v for v in vals if v is not None and str(v).strip()]
        if not vals:
            break
        if any(V.norm_kode(v) and len(str(v).split(".")) >= 2 for v in vals):
            break
        textual = all(isinstance(v, str) or (isinstance(v, (int, float)) and 2000 <= v <= 2100) for v in vals)
        short = all(len(str(v)) <= 40 for v in vals)
        if textual and short:
            end = r
            r += 1
        else:
            break
    return start, end


def composite_headers(sd: SheetData, start: int, end: int) -> dict[int, str]:
    origin = sd.merged_origin()
    heads = {}
    for c in range(1, sd.max_col + 1):
        parts = []
        for r in range(start, end + 1):
            t = _header_text(sd, r, c, origin)
            v = sd.cells.get(origin.get((r, c), (r, c)))
            if isinstance(v, float) and v.is_integer():
                t = str(int(v))
            if t and (not parts or parts[-1] != t):
                parts.append(t)
        if parts:
            heads[c] = " > ".join(parts)
    return heads


def map_columns(heads: dict[int, str], profile: dict) -> dict[str, int | list[int]]:
    """Memetakan field profil ke kolom berdasarkan regex terhadap header komposit."""
    mapping: dict[str, Any] = {}
    used: set[int] = set()
    fields = profile.get("fields", {})
    for fname, spec in fields.items():
        pats = [re.compile(p, re.I) for p in spec.get("cari", [])]
        excl = [re.compile(p, re.I) for p in spec.get("kecuali", [])]
        excl_last = [re.compile(p, re.I) for p in spec.get("kecuali_akhir", [])]
        multi = spec.get("multi", False)
        found = []
        for c, h in sorted(heads.items()):
            if c in used and not spec.get("boleh_dipakai_ulang"):
                continue
            hl = h.lower()
            last = hl.split(" > ")[-1]
            if (any(p.search(hl) for p in pats) and not any(p.search(hl) for p in excl)
                    and not (len(hl.split(" > ")) > 1 and any(p.search(last) for p in excl_last))
                    and not (len(hl.split(" > ")) == 1 and any(p.search(hl) for p in excl_last))):
                found.append(c)
                if not multi:
                    break
        if found:
            mapping[fname] = found if multi else found[0]
            used.update(found)
    return mapping


def _merged_value(sd: SheetData, r: int, c: int, origin):
    o = origin.get((r, c), (r, c))
    return sd.cells.get(o), o


def parse_table(sd: SheetData, profile: dict) -> tuple[list[dict], dict]:
    """Mengurai satu sheet menjadi rekaman baris terstruktur dengan referensi sel."""
    hdr = find_header(sd, profile.get("baris_pindai_header", 30))
    info: dict[str, Any] = {"sheet": sd.name}
    if not hdr:
        info["catatan"] = "Header tabel tidak dikenali"
        return [], info
    start, end = hdr
    heads = composite_headers(sd, start, end)
    mapping = map_columns(heads, profile)
    info.update({"header_baris": [start, end], "header": {V.norm_text(k): v for k, v in heads.items()},
                 "pemetaan": {k: (v if isinstance(v, list) else v) for k, v in mapping.items()}})
    min_fields = profile.get("min_field_terpetakan", 2)
    if len(mapping) < min_fields:
        info["catatan"] = f"Hanya {len(mapping)} kolom yang dapat dipetakan"
        return [], info

    origin = sd.merged_origin()
    level_map = profile.get("level_segmen")
    default_level = profile.get("level_bawaan")
    records = []
    empty_streak = 0
    r = end + 1
    if _is_numbering_row(sd, r):
        r += 1
    while r <= sd.max_row:
        row_vals = {}
        any_val = False
        for fname, col in mapping.items():
            cols = col if isinstance(col, list) else [col]
            parts = []
            for c in cols:
                raw, o = _merged_value(sd, r, c, origin)
                # merged vertikal: nilai hanya dipakai untuk field teks pengelompokan
                if o != (r, c) and o[0] != r and fname not in profile.get("isi_turun", ["kode", "uraian", "tujuan", "sasaran", "program", "kegiatan"]):
                    raw = None
                if fname == "kode" or fname.startswith("kode_"):
                    txt = V.norm_text(raw) if raw is not None else ""
                    if isinstance(raw, float) and raw.is_integer():
                        txt = str(int(raw))
                    val, st = (txt or None), (V.TEKS if txt else V.KOSONG)
                else:
                    val, st = V.classify(raw, (r, c) in sd.uncomputed)
                if o in sd.percent and st in (V.ANGKA, V.NOL):
                    val, st = round(val * 100, 6), V.PERSEN
                parts.append((val, st, cell_ref(r, c), raw))
                if st not in (V.KOSONG,) and o == (r, c):
                    any_val = True
            if len(parts) == 1:
                val, st, ref, raw = parts[0]
            else:  # kode tersebar di beberapa kolom -> gabung
                segs = [str(int(p[0])) if isinstance(p[0], float) and p[0].is_integer() else str(p[0]) for p in parts if p[1] not in (V.KOSONG,)]
                val = ".".join(s.strip(" .") for s in segs) if segs else None
                st = V.TEKS if val else V.KOSONG
                ref = f"{parts[0][2]}:{parts[-1][2]}"
                raw = val
            row_vals[fname] = {"v": val, "s": st, "c": ref, "r": None if raw is None else str(raw)[:500]}
        if not any_val:
            empty_streak += 1
            if empty_streak >= 30:
                break
            r += 1
            continue
        empty_streak = 0
        kode = ""
        if "kode" in row_vals:
            kode = V.norm_kode(row_vals["kode"]["v"]) if row_vals["kode"]["s"] != V.KOSONG else ""
        uraian = V.norm_text(row_vals.get("uraian", {}).get("v")) if row_vals.get("uraian", {}).get("s") == V.TEKS else ""
        indikator = V.norm_text(row_vals.get("indikator", {}).get("v")) if row_vals.get("indikator", {}).get("s") == V.TEKS else ""
        satuan = V.norm_text(row_vals.get("satuan", {}).get("v")) if row_vals.get("satuan", {}).get("s") not in (V.KOSONG, None) else ""
        level = V.level_from_kode(kode, level_map) if kode else None
        if not level and "level" in row_vals and row_vals["level"]["s"] == V.TEKS:
            level = V.norm_key(row_vals["level"]["v"])
        if not level:
            low = (uraian or "").lower()
            if re.match(r"^(jumlah|total|sub ?total)\b", low):
                level = "total"
            elif "sasaran" in row_vals and row_vals["sasaran"]["s"] == V.TEKS:
                level = "sasaran"
            elif "tujuan" in row_vals and row_vals["tujuan"]["s"] == V.TEKS:
                level = "tujuan"
            else:
                level = default_level
        sumber = " | ".join(
            f"{k}={d['r']}" for k, d in row_vals.items() if d["r"] not in (None, "")
        )[:2000]
        records.append({
            "tipe": "baris",
            "sheet": sd.name,
            "baris": r,
            "kode": kode or None,
            "level": level,
            "uraian": uraian or None,
            "indikator": indikator or None,
            "satuan": satuan or None,
            "fields": row_vals,
            "teks": sumber,
        })
        r += 1
    info["jumlah_baris"] = len(records)
    return records, info


def extract(path: Path, ext: str, profile: dict) -> tuple[list[dict], list[dict], list[str]]:
    """Ekstraksi seluruh sheet relevan. Mengembalikan (records, info_per_sheet, peringatan)."""
    sheets = load_workbook_any(path, ext)
    include = [re.compile(p, re.I) for p in profile.get("sheet_cocok", [])]
    records, infos, warns = [], [], []
    for sd in sheets:
        if not sd.cells:
            infos.append({"sheet": sd.name, "catatan": "Sheet kosong"})
            continue
        if include and not any(p.search(sd.name) for p in include):
            # tetap coba bila tidak ada sheet yang cocok sama sekali
            if any(any(p.search(s.name) for p in include) for s in sheets):
                infos.append({"sheet": sd.name, "catatan": "Dilewati (tidak cocok pola sheet)"})
                continue
        recs, info = parse_table(sd, profile)
        records.extend(recs)
        infos.append(info)
        if sd.uncomputed:
            warns.append(f"Sheet '{sd.name}': {len(sd.uncomputed)} sel berisi rumus tanpa nilai tersimpan (ditandai tidak terbaca). Buka dan simpan ulang berkas di Excel agar nilai terhitung.")
    return records, infos, warns
