"""Penyusunan konten Berita Acara dari hasil pemeriksaan TERVALIDASI, serta ekspor DOCX/PDF."""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

from . import storage
from .db import get_db, loads
from .verification.engine import S_FINAL, S_PERBAIKAN, S_SELESAI, TL_TUNTAS, latest_results
from .verification.rules import BDV

HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]


class BANotAllowed(Exception):
    pass


def tanggal_teks(d: date) -> str:
    return f"{d.day} {BULAN[d.month]} {d.year}"


def can_create(session_id: int) -> tuple[bool, str]:
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id])
    if not s:
        return False, "Sesi verifikasi tidak ditemukan."
    if not s["terakhir_dijalankan"]:
        return False, "Pemeriksaan belum dilakukan."
    drafts = db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi = 'draft'", [session_id])
    if drafts:
        return False, f"Berita Acara belum dapat dibuat: {drafts} temuan belum divalidasi verifikator."
    if s["status"] not in (S_PERBAIKAN, S_SELESAI, S_FINAL):
        return False, "Berita Acara dapat dibuat setelah verifikator melakukan Finalisasi Pemeriksaan."
    return True, ""


def build_content(session_id: int, overrides: dict | None = None) -> dict:
    ok, why = can_create(session_id)
    if not ok:
        raise BANotAllowed(why)
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id])
    pd = db.one("SELECT * FROM perangkat_daerah WHERE id = ?", [s["pd_id"]])
    t = db.one("SELECT t.*, y.tahun FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id WHERE t.id = ?", [s["tahapan_id"]])
    tpl_row = db.one("SELECT * FROM document_templates WHERE jenis = 'berita_acara' AND is_active = 1 ORDER BY id LIMIT 1")
    tpl = loads(tpl_row["konten"], {}) if tpl_row else {}
    tim = [dict(r) for r in db.all(
        "SELECT u.nama_lengkap AS nama, u.nip, u.jabatan, p.peran_tim AS peran FROM penugasan_verifikator p JOIN users u ON u.id = p.user_id "
        "WHERE p.pd_id = ? AND p.tahun_id = ? AND p.is_active = 1 ORDER BY CASE WHEN p.peran_tim = 'ketua' THEN 0 ELSE 1 END, u.nama_lengkap",
        [s["pd_id"], t["tahun_id"]])]
    acuan = (loads(s["acuan_terpakai"], {}) or {}).get("terpakai", [])
    dasar = [f"{a['nama']} (versi {a['versi']}{', ' + a['status_penetapan'] if a.get('status_penetapan') else ''})" for a in acuan]
    jenis = db.all("SELECT * FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1 ORDER BY urutan")
    kel, ada = [], 0
    for j in jenis:
        v = db.one("SELECT v.* FROM dokumen_perangkat_daerah d JOIN versi_dokumen v ON v.id = d.versi_terkini_id "
                   "WHERE d.pd_id = ? AND d.tahapan_id = ? AND d.jenis_dokumen_id = ?", [s["pd_id"], s["tahapan_id"], j["id"]])
        if v:
            ada += 1
        kel.append({"berkas": j["nama"], "status": "Ada" if v else "Tidak ada", "versi": v["nomor_versi"] if v else None,
                    "nama_berkas": v["nama_berkas"] if v else None})
    fs = db.all("SELECT f.*, r.kode AS rule_kode FROM findings f LEFT JOIN verification_rules r ON r.id = f.rule_id "
                "WHERE f.session_id = ? AND f.status_validasi IN ('dikonfirmasi','dikoreksi') ORDER BY "
                "CASE f.keparahan WHEN 'kritis' THEN 0 WHEN 'mayor' THEN 1 ELSE 2 END, f.grup, f.id", [session_id])
    jn = {j["kode"]: j["nama"] for j in db.all("SELECT kode, nama FROM jenis_dokumen")}
    matriks = []
    for i, f in enumerate(fs, start=1):
        status = f["status_hasil"]
        if f["status_tindak_lanjut"] in TL_TUNTAS:
            status = f"{status} ({f['status_tindak_lanjut']})"
        aspek = jn.get(f["jenis_kode"] or "", f["jenis_kode"] or "Umum")
        matriks.append({"no": i, "kode": f["kode"], "aspek": f"{aspek} – {f['jenis_pemeriksaan'] or ''}".strip(" –"),
                        "uraian": f["uraian"] + (f" Lokasi: {f['lokasi']}." if f["lokasi"] else ""),
                        "rekomendasi": f["rekomendasi"] or "-", "status": status, "keparahan": f["keparahan"]})
    cnt = {k: sum(1 for f in fs if f["keparahan"] == k) for k in ("kritis", "mayor", "minor")}
    bdv = [r["rule_nama"] for r in latest_results(session_id) if r["status"] == BDV]
    now_dt = datetime.now(timezone(timedelta(hours=7)))  # WIB
    content = {
        "nomor": "", "tanggal": now_dt.date().isoformat(), "waktu": now_dt.strftime("%H.%M"), "tempat": "Kantor Bapperida Kabupaten Lumajang",
        "pd_nama": pd["nama"], "pd_kode": pd["kode"], "tahapan": t["nama"], "tahun": t["tahun"],
        "kop_baris": tpl.get("kop_baris", []), "kop_alamat": tpl.get("kop_alamat", ""),
        "judul": tpl.get("judul", "BERITA ACARA VERIFIKASI"), "pembuka_template": tpl.get("pembuka", ""),
        "dasar_pengantar": tpl.get("dasar_pengantar", ""), "tim": tim, "dasar": dasar,
        "kelengkapan": kel, "kelengkapan_ringkas": f"{ada} dari {len(jenis)} berkas wajib tersedia",
        "ringkasan": {**cnt, "total": len(fs), "skor": s["skor_kesesuaian"], "ketercakupan": s["ketercakupan"]},
        "ringkasan_teks": "", "matriks": matriks, "belum_diverifikasi": bdv,
        "kesimpulan": "", "opsi_kesimpulan": tpl.get("opsi_kesimpulan", []),
        "ketentuan_tindak_lanjut": tpl.get("ketentuan_tindak_lanjut", ""), "batas_waktu": "",
        "penutup": tpl.get("penutup", ""),
        "penandatangan": [
            {"pihak": f"Perwakilan {pd['nama']}", "nama": pd["kepala_nama"] or "", "nip": pd["kepala_nip"] or "", "jabatan": pd["kepala_jabatan"] or ""},
            *[{"pihak": "Tim Verifikator Bapperida" + (" (Ketua)" if m["peran"] == "ketua" else ""), "nama": m["nama"], "nip": m["nip"] or "",
               "jabatan": m["jabatan"] or ""} for m in tim[:3]],
        ],
        "lampiran": True,
    }
    content["ringkasan_teks"] = default_summary(content)
    if overrides:
        content.update({k: v for k, v in overrides.items() if v is not None})
    return content


def default_summary(c: dict) -> str:
    r = c["ringkasan"]
    s = (f"Berdasarkan hasil pemeriksaan yang telah divalidasi verifikator, terdapat {r['total']} temuan, terdiri atas "
         f"{r['kritis']} temuan kritis, {r['mayor']} temuan mayor, dan {r['minor']} temuan minor. "
         f"Kelengkapan berkas: {c['kelengkapan_ringkas']}.")
    if c.get("belum_diverifikasi"):
        s += f" Sebanyak {len(c['belum_diverifikasi'])} aspek pemeriksaan belum dapat diverifikasi karena dokumen/data pembanding belum tersedia."
    return s


def render_vars(c: dict) -> dict:
    try:
        d = date.fromisoformat(c["tanggal"])
        hari, tgl = HARI[d.weekday()], tanggal_teks(d)
    except Exception:
        hari, tgl = "-", c.get("tanggal") or "-"
    return {"hari": hari, "tanggal_teks": tgl, "waktu": c.get("waktu") or "-", "tempat": c.get("tempat") or "-",
            "nama_pd": c.get("pd_nama"), "tahapan": c.get("tahapan"), "tahapan_upper": (c.get("tahapan") or "").upper()}


def fill(text: str, c: dict) -> str:
    v = render_vars(c)
    out = text or ""
    for k, val in v.items():
        out = out.replace("{" + k + "}", str(val))
    return out


def batas_teks(c: dict) -> str:
    try:
        return tanggal_teks(date.fromisoformat(c["batas_waktu"]))
    except Exception:
        return c.get("batas_waktu") or "-"


def _logo_bytes() -> bytes | None:
    p = get_db().scalar("SELECT nilai FROM settings WHERE kunci = 'logo_path'")
    if not p:
        return None
    try:
        return storage.read(p)
    except Exception:
        return None


# ------------------------------------------------------------------ DOCX
def to_docx(c: dict) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin, sec.bottom_margin = Cm(1.8), Cm(2)
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(11)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")

    def para(text="", bold=False, size=None, align=None, space_after=4):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        if size:
            run.font.size = Pt(size)
        if align:
            p.alignment = align
        p.paragraph_format.space_after = Pt(space_after)
        return p

    # kop
    logo = _logo_bytes()
    kop = doc.add_table(rows=1, cols=2)
    kop.alignment = WD_TABLE_ALIGNMENT.CENTER
    kop.autofit = False
    kop.columns[0].width = Cm(2.6)
    kop.columns[1].width = Cm(14)
    c0, c1 = kop.rows[0].cells
    c0.width, c1.width = Cm(2.6), Cm(14)
    if logo:
        c0.paragraphs[0].add_run().add_picture(io.BytesIO(logo), width=Cm(2.1))
    for i, line in enumerate(c.get("kop_baris", [])):
        p = c1.paragraphs[0] if i == 0 else c1.add_paragraph()
        r = p.add_run(line)
        r.bold = True
        r.font.size = Pt(14 if i == 0 else 13)
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(0)
    if c.get("kop_alamat"):
        p = c1.add_paragraph(c["kop_alamat"])
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.runs[0].font.size = Pt(9)
    line = doc.add_paragraph()
    pPr = line._p.get_or_add_pPr()
    bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "double"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "000000")):
        bottom.set(qn(k), v)
    bdr.append(bottom)
    pPr.append(bdr)

    for ln in fill(c.get("judul", ""), c).split("\n"):
        para(ln, bold=True, size=12, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    para(f"Nomor: {c.get('nomor') or '.................'}", align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)
    para(fill(c.get("pembuka_template", ""), c), align=WD_ALIGN_PARAGRAPH.JUSTIFY)

    def heading(t):
        para(t, bold=True, space_after=2)

    def table(headers, rows, widths):
        tbl = doc.add_table(rows=1, cols=len(headers))
        tbl.style = "Table Grid"
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        hdr = tbl.rows[0]
        trPr = hdr._tr.get_or_add_trPr()
        th = OxmlElement("w:tblHeader")
        th.set(qn("w:val"), "true")
        trPr.append(th)  # header berulang di setiap halaman
        for i, h in enumerate(headers):
            cell = hdr.cells[i]
            cell.text = ""
            r = cell.paragraphs[0].add_run(h)
            r.bold = True
            r.font.size = Pt(10)
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:fill"), "D9E2EC")
            cell._tc.get_or_add_tcPr().append(shd)
        for row in rows:
            cells = tbl.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ""
                r = cells[i].paragraphs[0].add_run(str(v if v is not None else ""))
                r.font.size = Pt(10)
        for row in tbl.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
        doc.add_paragraph().paragraph_format.space_after = Pt(2)
        return tbl

    heading("A. Identitas")
    table(["Uraian", "Keterangan"], [["Perangkat Daerah", c["pd_nama"]], ["Tahapan Verifikasi", f"{c['tahapan']} Tahun {c['tahun']}"],
                                     ["Hari/Tanggal", f"{render_vars(c)['hari']}, {render_vars(c)['tanggal_teks']}"],
                                     ["Waktu/Tempat", f"{c.get('waktu')} WIB / {c.get('tempat')}"]], [5, 11.6])
    heading("B. Tim Verifikator")
    table(["No", "Nama", "NIP", "Jabatan", "Peran"],
          [[i, m["nama"], m.get("nip") or "-", m.get("jabatan") or "-", (m.get("peran") or "").capitalize()] for i, m in enumerate(c["tim"], 1)] or [["-", "Belum ada penugasan", "", "", ""]],
          [1, 5, 3.6, 4.6, 2.4])
    heading("C. Dasar dan Dokumen Acuan Pemeriksaan")
    para(c.get("dasar_pengantar") or "")
    for i, d in enumerate(c.get("dasar") or ["Belum ada dokumen acuan yang digunakan."], 1):
        para(f"{i}. {d}", space_after=1)
    heading("D. Kelengkapan Dokumen")
    table(["No", "Berkas", "Status", "Versi", "Nama Berkas"],
          [[i, k["berkas"], k["status"], k["versi"] or "-", k["nama_berkas"] or "-"] for i, k in enumerate(c["kelengkapan"], 1)],
          [1, 5.5, 2.2, 1.4, 6.5])
    para(c.get("kelengkapan_ringkas", ""))
    heading("E. Ringkasan Hasil Pemeriksaan")
    para(c.get("ringkasan_teks", ""), align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    heading("F. Matriks Temuan dan Rekomendasi")
    table(["No.", "Berkas/Aspek Pemeriksaan", "Uraian Hasil Pemeriksaan", "Rekomendasi Perbaikan", "Status"],
          [[m["no"], m["aspek"], m["uraian"], m["rekomendasi"], m["status"]] for m in c["matriks"]] or [["-", "-", "Tidak terdapat temuan terkonfirmasi.", "-", "-"]],
          [1, 3.6, 5.6, 4.2, 2.2])
    if c.get("belum_diverifikasi"):
        para("Aspek yang belum dapat diverifikasi (dokumen/data pembanding belum tersedia):", space_after=1)
        for b in c["belum_diverifikasi"]:
            para(f"• {b}", space_after=0)
    heading("G. Kesimpulan")
    para(c.get("kesimpulan") or "(belum ditetapkan verifikator)", align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    heading("H. Ketentuan Tindak Lanjut")
    para(c.get("ketentuan_tindak_lanjut", ""), align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    if c.get("batas_waktu"):
        para(f"Batas waktu penyampaian perbaikan: {batas_teks(c)}.", bold=True)
    para(c.get("penutup", ""), align=WD_ALIGN_PARAGRAPH.JUSTIFY, space_after=12)

    signs = c.get("penandatangan", [])
    if signs:
        cols = 2
        rows = (len(signs) + 1) // 2
        st_tbl = doc.add_table(rows=rows, cols=cols)
        for i, s in enumerate(signs):
            cell = st_tbl.rows[i // cols].cells[i % cols]
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run(s.get("pihak", "") + "\n" + (s.get("jabatan") or "") + "\n\n\n\n").bold = False
            r = p.add_run(s.get("nama") or "(.................................)")
            r.bold = True
            r.underline = True
            p.add_run("\nNIP. " + (s.get("nip") or "-"))

    # nomor halaman
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    def field(par, code):
        r = par.add_run()
        b = OxmlElement("w:fldChar"); b.set(qn("w:fldCharType"), "begin")
        ins = OxmlElement("w:instrText"); ins.set(qn("xml:space"), "preserve"); ins.text = code
        e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), "end")
        r._r.append(b); r._r.append(ins); r._r.append(e)
        r.font.size = Pt(9)

    footer.add_run("Halaman ").font.size = Pt(9)
    field(footer, "PAGE")
    footer.add_run(" dari ").font.size = Pt(9)
    field(footer, "NUMPAGES")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ PDF
def to_pdf(c: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    ss = getSampleStyleSheet()
    base = ParagraphStyle("b", parent=ss["Normal"], fontName="Helvetica", fontSize=10, leading=13)
    just = ParagraphStyle("j", parent=base, alignment=TA_JUSTIFY)
    center = ParagraphStyle("c", parent=base, alignment=TA_CENTER)
    title = ParagraphStyle("t", parent=center, fontName="Helvetica-Bold", fontSize=12, leading=15)
    head = ParagraphStyle("h", parent=base, fontName="Helvetica-Bold", spaceBefore=6, spaceAfter=3)
    cell = ParagraphStyle("cell", parent=base, fontSize=8.5, leading=10.5)
    cellb = ParagraphStyle("cellb", parent=cell, fontName="Helvetica-Bold", alignment=TA_CENTER)

    def P(t, s=base):
        return Paragraph(escape(str(t or "")).replace("\n", "<br/>"), s)

    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._states = []

        def showPage(self):
            self._states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self._states)
            for st in self._states:
                self.__dict__.update(st)
                self.setFont("Helvetica", 8)
                self.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Halaman {self._pageNumber} dari {n}")
                super().showPage()
            super().save()

    story = []
    kop_par = [Paragraph(f"<b>{escape(l)}</b>", ParagraphStyle("k", parent=center, fontSize=13 if i == 0 else 12, leading=16))
               for i, l in enumerate(c.get("kop_baris", []))]
    if c.get("kop_alamat"):
        kop_par.append(Paragraph(escape(c["kop_alamat"]), ParagraphStyle("ka", parent=center, fontSize=8)))
    logo = _logo_bytes()
    logo_cell = Image(io.BytesIO(logo), width=2 * cm, height=2 * cm, kind="proportional") if logo else ""
    kt = Table([[logo_cell, kop_par]], colWidths=[2.4 * cm, 14.2 * cm])
    kt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.5, colors.black)]))
    story += [kt, Spacer(1, 8)]
    for ln in fill(c.get("judul", ""), c).split("\n"):
        story.append(P(ln, title))
    story += [P(f"Nomor: {c.get('nomor') or '.................'}", center), Spacer(1, 8), P(fill(c.get("pembuka_template", ""), c), just)]

    def tbl(headers, rows, widths):
        data = [[P(h, cellb) for h in headers]] + [[P(v, cell) for v in r] for r in rows]
        t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)  # header berulang
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9E2EC")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    rv = render_vars(c)
    story += [P("A. Identitas", head), tbl(["Uraian", "Keterangan"], [["Perangkat Daerah", c["pd_nama"]],
              ["Tahapan Verifikasi", f"{c['tahapan']} Tahun {c['tahun']}"], ["Hari/Tanggal", f"{rv['hari']}, {rv['tanggal_teks']}"],
              ["Waktu/Tempat", f"{c.get('waktu')} WIB / {c.get('tempat')}"]], [5, 11.6])]
    story += [P("B. Tim Verifikator", head), tbl(["No", "Nama", "NIP", "Jabatan", "Peran"],
              [[i, m["nama"], m.get("nip") or "-", m.get("jabatan") or "-", (m.get("peran") or "").capitalize()] for i, m in enumerate(c["tim"], 1)] or [["-", "Belum ada penugasan", "", "", ""]],
              [1, 5, 3.6, 4.6, 2.4])]
    story += [P("C. Dasar dan Dokumen Acuan Pemeriksaan", head), P(c.get("dasar_pengantar"), just)]
    for i, d in enumerate(c.get("dasar") or ["Belum ada dokumen acuan yang digunakan."], 1):
        story.append(P(f"{i}. {d}"))
    story += [P("D. Kelengkapan Dokumen", head), tbl(["No", "Berkas", "Status", "Versi", "Nama Berkas"],
              [[i, k["berkas"], k["status"], k["versi"] or "-", k["nama_berkas"] or "-"] for i, k in enumerate(c["kelengkapan"], 1)],
              [1, 5.5, 2.2, 1.4, 6.5]), P(c.get("kelengkapan_ringkas"))]
    story += [P("E. Ringkasan Hasil Pemeriksaan", head), P(c.get("ringkasan_teks"), just)]
    story += [P("F. Matriks Temuan dan Rekomendasi", head), tbl(["No.", "Berkas/Aspek Pemeriksaan", "Uraian Hasil Pemeriksaan", "Rekomendasi Perbaikan", "Status"],
              [[m["no"], m["aspek"], m["uraian"], m["rekomendasi"], m["status"]] for m in c["matriks"]] or [["-", "-", "Tidak terdapat temuan terkonfirmasi.", "-", "-"]],
              [1, 3.6, 5.6, 4.2, 2.2])]
    if c.get("belum_diverifikasi"):
        story.append(P("Aspek yang belum dapat diverifikasi (dokumen/data pembanding belum tersedia):"))
        for b in c["belum_diverifikasi"]:
            story.append(P(f"• {b}"))
    story += [P("G. Kesimpulan", head), P(c.get("kesimpulan") or "(belum ditetapkan verifikator)", just),
              P("H. Ketentuan Tindak Lanjut", head), P(c.get("ketentuan_tindak_lanjut"), just)]
    if c.get("batas_waktu"):
        story.append(Paragraph(f"<b>Batas waktu penyampaian perbaikan: {escape(batas_teks(c))}.</b>", base))
    story += [Spacer(1, 6), P(c.get("penutup"), just), Spacer(1, 14)]
    signs = c.get("penandatangan", [])
    if signs:
        rows = []
        for i in range(0, len(signs), 2):
            pair = signs[i:i + 2]
            rows.append([P(f"{s.get('pihak', '')}\n{s.get('jabatan') or ''}\n\n\n\n{s.get('nama') or '(.................................)'}\nNIP. {s.get('nip') or '-'}", center) for s in pair]
                        + ([""] if len(pair) == 1 else []))
        t = Table(rows, colWidths=[8.3 * cm, 8.3 * cm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 14)]))
        story.append(t)
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=2.2 * cm, rightMargin=2.2 * cm, topMargin=1.8 * cm, bottomMargin=2 * cm,
                      title=f"Berita Acara {c.get('pd_nama')}", author="SIVERENJA").build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()
