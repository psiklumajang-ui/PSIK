"""Pembacaan Word (DOCX) dan PDF: narasi per bagian/halaman serta tabel; OCR untuk hasil pindaian."""
from __future__ import annotations

import re
from pathlib import Path

from . import values as V
from .excel import SheetData, parse_table

HEADING_RE = re.compile(r"^(BAB\s+[IVXLC]+\b.*|[IVX]+\.\s+[A-Z].*|\d+(\.\d+){0,3}\.?\s+[A-Z][^.]{3,120})$")


class UnreadableDocument(Exception):
    pass


def _table_to_sheet(name: str, rows: list[list[str | None]]) -> SheetData:
    sd = SheetData(name=name)
    for r, row in enumerate(rows, start=1):
        for c, val in enumerate(row, start=1):
            if val is not None and str(val).strip() != "":
                sd.cells[(r, c)] = str(val).strip()
    sd.max_row = len(rows)
    sd.max_col = max((len(r) for r in rows), default=0)
    return sd


def _is_heading(text: str, style: str = "") -> bool:
    if style.lower().startswith(("heading", "judul", "title")):
        return True
    return bool(HEADING_RE.match(text)) and len(text) <= 150


def _table_records(sd: SheetData, profile: dict, halaman: int | None, bagian: str | None) -> list[dict]:
    recs: list[dict] = []
    if profile.get("fields"):
        parsed, _ = parse_table(sd, profile)
        for p in parsed:
            p["tipe"] = "baris_tabel"
            p["halaman"] = halaman
            p["bagian"] = bagian
        recs.extend(parsed)
    if not recs:  # simpan baris tabel mentah agar tetap dapat ditelusuri
        for r in range(1, sd.max_row + 1):
            cells = [str(sd.cells.get((r, c), "")) for c in range(1, sd.max_col + 1)]
            if any(x.strip() for x in cells):
                recs.append({"tipe": "baris_tabel", "sheet": sd.name, "baris": r, "halaman": halaman,
                             "bagian": bagian, "fields": None, "teks": " | ".join(cells)[:2000]})
    return recs


def extract_docx(path: Path, profile: dict) -> tuple[list[dict], list[str]]:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise UnreadableDocument(f"Berkas Word tidak dapat dibuka: {e}") from e
    recs: list[dict] = []
    bagian = None
    t_idx = 0
    p_idx = 0
    body = d.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            text = V.norm_text(p.text)
            if not text:
                continue
            p_idx += 1
            style = p.style.name if p.style is not None else ""
            if _is_heading(text, style):
                bagian = text[:200]
            recs.append({"tipe": "paragraf", "baris": p_idx, "bagian": bagian, "halaman": None, "teks": text[:4000],
                         "is_heading": _is_heading(text, style)})
        elif tag == "tbl":
            t_idx += 1
            tbl = Table(child, d)
            rows = []
            for row in tbl.rows:
                cells, prev = [], None
                for cell in row.cells:
                    txt = V.norm_text(cell.text)
                    # sel gabungan horizontal dikembalikan berulang oleh python-docx
                    cells.append(txt if cell._tc is not prev else None)
                    prev = cell._tc
                rows.append(cells)
            sd = _table_to_sheet(f"Tabel {t_idx}", rows)
            recs.extend(_table_records(sd, profile, None, bagian))
    warns = []
    if not any(r["tipe"] == "paragraf" for r in recs) and not recs:
        raise UnreadableDocument("Dokumen Word tidak memuat teks yang dapat dibaca.")
    return recs, warns


def extract_pdf(path: Path, profile: dict, ocr_enabled: bool = True, ocr_lang: str = "ind+eng") -> tuple[list[dict], list[str]]:
    import pdfplumber

    recs: list[dict] = []
    warns: list[str] = []
    try:
        pdf = pdfplumber.open(str(path))
    except Exception as e:
        raise UnreadableDocument(f"PDF tidak dapat dibuka: {e}") from e
    bagian = None
    ocr_pages = []
    unreadable_pages = []
    with pdf:
        if len(pdf.pages) > 600:
            warns.append("PDF lebih dari 600 halaman; hanya 600 halaman pertama yang dibaca.")
        for pno, page in enumerate(pdf.pages[:600], start=1):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            if len(text.strip()) < 20 and ocr_enabled:
                text = _ocr_page(page, ocr_lang)
                if text.strip():
                    ocr_pages.append(pno)
            if not text.strip():
                unreadable_pages.append(pno)
                continue
            line_no = 0
            for line in text.splitlines():
                line = V.norm_text(line)
                if not line:
                    continue
                line_no += 1
                if _is_heading(line):
                    bagian = line[:200]
                recs.append({"tipe": "paragraf", "baris": line_no, "halaman": pno, "bagian": bagian, "teks": line[:4000],
                             "is_heading": _is_heading(line)})
            try:
                tables = page.extract_tables() or []
            except Exception:
                tables = []
            for ti, t in enumerate(tables, start=1):
                sd = _table_to_sheet(f"Hal {pno} Tabel {ti}", t)
                recs.extend(_table_records(sd, profile, pno, bagian))
    if ocr_pages:
        warns.append(f"OCR digunakan pada halaman: {', '.join(map(str, ocr_pages[:30]))}{'…' if len(ocr_pages) > 30 else ''}. Periksa akurasi hasil.")
    if unreadable_pages:
        warns.append(f"Halaman tidak terbaca: {', '.join(map(str, unreadable_pages[:30]))}{'…' if len(unreadable_pages) > 30 else ''}.")
    if not recs:
        raise UnreadableDocument("PDF tidak memuat teks yang dapat dibaca (kemungkinan hasil pindaian dan OCR tidak tersedia).")
    return recs, warns


def _ocr_page(page, lang: str) -> str:
    try:
        import pytesseract

        img = page.to_image(resolution=200).original
        return pytesseract.image_to_string(img, lang=lang) or ""
    except Exception:
        return ""
