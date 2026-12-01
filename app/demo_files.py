"""Pembuat berkas DEMONSTRASI/UJI berlabel [DATA UJI]. Bukan data resmi Kabupaten Lumajang.

Berkas memuat ketidaksesuaian yang disengaja untuk menguji mesin pemeriksaan:
- Target 2028 T-C.33 berbeda dengan Renstra (program 1.02.02).
- Pagu kegiatan 1.02.02.2.02 ≠ jumlah subkegiatan.
- Satuan indikator berbeda antara T-C.29 dan T-C.30.
- Total pendanaan tabel Pendanaan ≠ total pagu program T-C.33.
- Target 2027 T-C.30 berbeda dengan Renja 2027.
- Draft Renja menyebut "Renja Tahun 2027" pada bagian awal dan memiliki placeholder.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

LABEL = "[DATA UJI] "


def _wb_bytes(wb) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _header(ws, title: str, top: list[tuple], sub: dict[int, str], ncols: int):
    ws.cell(1, 1, LABEL + title)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    ws.cell(1, 1).font = Font(bold=True)
    for col, text, span in top:
        ws.cell(3, col, text)
        if span > 1:
            ws.merge_cells(start_row=3, start_column=col, end_row=3, end_column=col + span - 1)
        elif col not in sub:
            ws.merge_cells(start_row=3, start_column=col, end_row=4, end_column=col)
    for col, text in sub.items():
        ws.cell(4, col, text)
    for c in range(1, ncols + 1):
        ws.cell(5, c, c)
        for r in (3, 4):
            ws.cell(r, c).alignment = Alignment(wrap_text=True, vertical="center")


def tc33(fixed: bool = False) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "T-C.33"
    _header(ws, "Matriks T-C.33 Rumusan Rencana Program dan Kegiatan PD Tahun 2028",
            [(1, "Kode", 1), (2, "Urusan/Bidang Urusan Pemerintahan Daerah dan Program/Kegiatan/Sub Kegiatan", 1),
             (3, "Indikator Kinerja Program/Kegiatan/Sub Kegiatan", 1), (4, "Rencana Tahun 2028", 5), (9, "Kelompok Sasaran", 1),
             (10, "Prakiraan Maju Tahun 2029", 2)],
            {4: "Lokasi", 5: "Target Capaian Kinerja", 6: "Satuan", 7: "Pagu Indikatif (Rp)", 8: "Sumber Dana",
             10: "Target Capaian Kinerja", 11: "Pagu Indikatif (Rp)"}, 11)
    sub_b = 500_000_000 if fixed else 450_000_000
    rows = [
        ("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi",
         "Kabupaten Lumajang", 75 if fixed else 80, "%", 1_500_000_000, "DAU", "Masyarakat", 85, 1_600_000_000),
        ("1.02.02.2.01", "Penyediaan Fasilitas Pelayanan Kesehatan", "Jumlah fasilitas kesehatan yang ditingkatkan",
         "Kabupaten Lumajang", 4, "Unit", 1_000_000_000, "DAU", "Masyarakat", 4, 1_000_000_000),
        ("1.02.02.2.01.0001", "Pengembangan Puskesmas", "Jumlah puskesmas yang dikembangkan", "Kecamatan Contoh Satu", 2, "Unit",
         600_000_000, "DAU", "Masyarakat", 2, 600_000_000),
        ("1.02.02.2.01.0002", "Rehabilitasi Puskesmas", "Jumlah puskesmas yang direhabilitasi", "Desa Contoh Dua", 2, "Unit",
         400_000_000, "DAU", "Masyarakat", 2, 400_000_000),
        ("1.02.02.2.02", "Penyediaan Layanan Kesehatan", "Persentase layanan kesehatan sesuai standar", "Kabupaten Lumajang", 90, "%",
         500_000_000, "DAU", "Masyarakat", 92, 600_000_000),
        ("1.02.02.2.02.0001", "Pengelolaan Pelayanan Kesehatan Ibu Hamil", "Jumlah ibu hamil yang mendapatkan pelayanan",
         "Seluruh Kecamatan", 1200, "Orang", sub_b, "DAU", "Ibu hamil", 1250, 600_000_000),
    ]
    r = 6
    for row in rows:
        for c, v in enumerate(row, start=1):
            if c in (6,):
                ws.cell(r, 6, v)
            else:
                ws.cell(r, c, v)
        r += 1
    ws.cell(r, 2, "JUMLAH")
    ws.cell(r, 7, 1_500_000_000)
    return _wb_bytes(wb)


def renstra() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Renstra"
    ws.cell(1, 1, LABEL + "Rencana Program, Kegiatan, dan Pendanaan Renstra PD 2025-2029")
    heads = ["Kode", "Program/Kegiatan/Sub Kegiatan", "Indikator Kinerja", "Satuan", "Tujuan", "Sasaran"] + \
            [f"Target {y}" for y in range(2025, 2030)] + [f"Pagu {y} (Rp)" for y in range(2025, 2030)]
    for c, h in enumerate(heads, 1):
        ws.cell(3, c, h)
    data = [
        ("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi", "%",
         "Meningkatnya derajat kesehatan masyarakat", "Meningkatnya mutu layanan kesehatan", 60, 65, 70, 75, 80),
        ("1.02.02.2.01", "Penyediaan Fasilitas Pelayanan Kesehatan", "Jumlah fasilitas kesehatan yang ditingkatkan", "Unit", None, None, 4, 4, 4, 4, 4),
        ("1.02.02.2.01.0001", "Pengembangan Puskesmas", "Jumlah puskesmas yang dikembangkan", "Unit", None, None, 2, 2, 2, 2, 2),
        ("1.02.02.2.01.0002", "Rehabilitasi Puskesmas", "Jumlah puskesmas yang direhabilitasi", "Unit", None, None, 2, 2, 2, 2, 2),
        ("1.02.02.2.02", "Penyediaan Layanan Kesehatan", "Persentase layanan kesehatan sesuai standar", "%", None, None, 80, 85, 88, 90, 92),
        ("1.02.02.2.02.0001", "Pengelolaan Pelayanan Kesehatan Ibu Hamil", "Jumlah ibu hamil yang mendapatkan pelayanan", "Orang", None, None,
         1000, 1100, 1150, 1200, 1250),
    ]
    for r, row in enumerate(data, start=4):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
        for c in range(12, 17):
            ws.cell(r, c, 1_000_000_000 if len(row[0].split(".")) == 3 else 500_000_000)
    return _wb_bytes(wb)


def renja2027() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Renja 2027"
    ws.cell(1, 1, LABEL + "Renja PD Tahun 2027")
    for c, h in enumerate(["Kode", "Program/Kegiatan/Sub Kegiatan", "Indikator Kinerja", "Satuan", "Target 2027", "Pagu 2027 (Rp)"], 1):
        ws.cell(3, c, h)
    data = [("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi", "%", 70, 1_400_000_000),
            ("1.02.02.2.02", "Penyediaan Layanan Kesehatan", "Persentase layanan kesehatan sesuai standar", "%", 88, 500_000_000)]
    for r, row in enumerate(data, start=4):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return _wb_bytes(wb)


def rkpd() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "RKPD"
    ws.cell(1, 1, LABEL + "Rancangan RKPD 2028 (kutipan uji)")
    for c, h in enumerate(["Kode", "Program/Kegiatan/Sub Kegiatan", "Indikator Kinerja", "Satuan", "Target 2028", "Pagu Indikatif 2028 (Rp)", "Prioritas"], 1):
        ws.cell(3, c, h)
    data = [("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi", "%", 75, 1_500_000_000, "Prioritas 2")]
    for r, row in enumerate(data, start=4):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return _wb_bytes(wb)


def tc29() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "T-C.29"
    _header(ws, "Matriks T-C.29 Rekapitulasi Evaluasi Hasil Pelaksanaan Renja PD",
            [(1, "Kode", 1), (2, "Urusan/Bidang Urusan Pemerintahan Daerah dan Program/Kegiatan", 1), (3, "Indikator Kinerja Program/Kegiatan", 1),
             (4, "Satuan", 1), (5, "Target Renstra PD Tahun 2026", 1), (6, "Realisasi Capaian Kinerja Tahun 2026", 1),
             (7, "Tingkat Capaian Realisasi Target (%)", 1), (8, "Target Renja PD Tahun 2027", 1)], {}, 8)
    data = [("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi", "%", 65, 62, 95.38, 70),
            ("1.02.02.2.02", "Penyediaan Layanan Kesehatan", "Persentase layanan kesehatan sesuai standar", "Persen", 85, 80, 90, 88),
            ("1.02.02.2.01", "Penyediaan Fasilitas Pelayanan Kesehatan", "Jumlah fasilitas kesehatan yang ditingkatkan", "Buah", 4, 4, 100, 4)]
    for r, row in enumerate(data, start=6):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return _wb_bytes(wb)


def tc30() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "T-C.30"
    _header(ws, "Matriks T-C.30", [(1, "Kode", 1), (2, "Program/Kegiatan", 1), (3, "Indikator Kinerja", 1), (4, "Satuan", 1),
                                   (5, "Capaian Kinerja 2026", 1), (6, "Target Kinerja", 4), (10, "Pagu Indikatif 2028 (Rp)", 1)],
            {6: "2026", 7: "2027", 8: "2028", 9: "2029"}, 10)
    data = [("1.02.02", "PROGRAM PEMENUHAN UPAYA KESEHATAN PERORANGAN DAN UPAYA KESEHATAN MASYARAKAT", "Persentase fasilitas kesehatan terakreditasi", "%", 62, 65, 72, 80, 85, 1_500_000_000),
            ("1.02.02.2.02", "Penyediaan Layanan Kesehatan", "Persentase layanan kesehatan sesuai standar", "%", 80, 85, 88, 90, 92, 500_000_000),
            ("1.02.02.2.01", "Penyediaan Fasilitas Pelayanan Kesehatan", "Jumlah fasilitas kesehatan yang ditingkatkan", "Unit", 4, 4, 4, 4, 4, 1_000_000_000)]
    for r, row in enumerate(data, start=6):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return _wb_bytes(wb)


def simple_table(title: str, headers: list[str], rows: list[tuple]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:30]
    ws.cell(1, 1, LABEL + title)
    for c, h in enumerate(headers, 1):
        ws.cell(3, c, h)
    for r, row in enumerate(rows, start=4):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return _wb_bytes(wb)


def tc31() -> bytes:
    return simple_table("T-C.31", ["No", "Kode", "Permasalahan / Isu Strategis", "Keterangan"],
                        [(1, "1.02.02", "Belum meratanya akreditasi fasilitas kesehatan", "Data uji")])


def tc32() -> bytes:
    return simple_table("T-C.32", ["No", "Kode", "Usulan Program/Kegiatan", "Lokasi", "Keterangan"],
                        [(1, "1.02.02.2.01", "Rehabilitasi puskesmas", "Kecamatan Contoh Satu", "Data uji")])


def tujuan_sasaran() -> bytes:
    return simple_table("Tujuan dan Sasaran", ["Tujuan", "Sasaran", "Indikator Tujuan/Sasaran", "Satuan", "Target 2028"],
                        [("Meningkatnya derajat kesehatan masyarakat", "Meningkatnya mutu layanan kesehatan",
                          "Persentase fasilitas kesehatan terakreditasi", "%", 80)])


def pendanaan(total: int = 1_400_000_000) -> bytes:
    return simple_table("Pendanaan dan SDM", ["Uraian", "Pagu Anggaran 2028 (Rp)", "Jumlah Pegawai (orang)", "Keterangan"],
                        [("Belanja program 1.02.02", total, 45, "Data uji"), ("Jumlah", total, 45, "")])


def iku_iki() -> bytes:
    return simple_table("IKU-IKI", ["Jenis", "Indikator Kinerja", "Satuan", "Definisi Operasional", "Rumus Perhitungan", "Sumber Data", "Target 2028"],
                        [("IKU", "Persentase fasilitas kesehatan terakreditasi", "%", "Proporsi faskes terakreditasi", "Faskes terakreditasi / total × 100%", "Laporan dinas", 80),
                         ("IKI", "Persentase layanan kesehatan sesuai standar", "%", None, None, None, 90)])


def draft_renja(pd_nama: str = "Dinas Contoh Simulasi", salah_tahun: bool = True) -> bytes:
    import docx

    d = docx.Document()
    d.add_heading(f"{LABEL}RENCANA KERJA PERANGKAT DAERAH TAHUN {'2027' if salah_tahun else '2028'}", 0)
    d.add_paragraph(pd_nama.upper())
    d.add_heading("BAB I PENDAHULUAN", 1)
    d.add_paragraph(f"Rencana Kerja {pd_nama} disusun sebagai dokumen perencanaan tahunan. Indikator utama adalah "
                    "Persentase fasilitas kesehatan terakreditasi.")
    d.add_heading("BAB II HASIL EVALUASI RENJA PD TAHUN LALU", 1)
    d.add_paragraph("Evaluasi pelaksanaan Renja Tahun 2026 menunjukkan capaian sebagaimana Tabel T-C.29.")
    d.add_heading("BAB III TUJUAN DAN SASARAN PD", 1)
    d.add_paragraph("Uraian tujuan dan sasaran: ..........")
    d.add_heading("BAB IV RENCANA KERJA DAN PENDANAAN PD", 1)
    d.add_paragraph("Rencana program dan kegiatan tercantum dalam Tabel T-C.33 dengan total pagu indikatif Rp 1.500.000.000.")
    d.add_heading("BAB V PENUTUP", 1)
    d.add_paragraph("Demikian Renja ini disusun.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def blank_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()
    return buf.getvalue()


ALL_PD = {
    "TC29": ("TC29_uji.xlsx", tc29), "TC30": ("TC30_uji.xlsx", tc30), "TC31": ("TC31_uji.xlsx", tc31), "TC32": ("TC32_uji.xlsx", tc32),
    "TC33": ("TC33_uji.xlsx", tc33), "TUJUAN_SASARAN": ("Tujuan_Sasaran_uji.xlsx", tujuan_sasaran),
    "PENDANAAN_SDM": ("Pendanaan_SDM_uji.xlsx", pendanaan), "IKU_IKI": ("IKU_IKI_uji.xlsx", iku_iki),
    "DRAFT_RENJA": ("Draft_Renja_uji.docx", draft_renja),
}
