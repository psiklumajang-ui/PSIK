"""Unit test: klasifikasi nilai & mesin ekstraksi."""
import io

from openpyxl import Workbook

from app.extraction import values as V


def test_parse_number_indonesia():
    assert V.parse_number("1.234.567,89") == 1234567.89
    assert V.parse_number("Rp 1.500.000.000") == 1_500_000_000
    assert V.parse_number("85,5%") == 85.5
    assert V.parse_number("12,5") == 12.5
    assert V.parse_number("abc") is None


def test_classify_membedakan_status():
    assert V.classify(0) == (0.0, V.NOL)
    assert V.classify(None)[1] == V.KOSONG
    assert V.classify("  ")[1] == V.KOSONG
    assert V.classify("-")[1] == V.TIDAK_TERSEDIA
    assert V.classify("#REF!")[1] == V.TIDAK_TERBACA
    assert V.classify("tidak relevan")[1] == V.TIDAK_RELEVAN
    assert V.classify("75%") == (75.0, V.PERSEN)
    assert V.classify(None, formula_uncomputed=True)[1] == V.TIDAK_TERBACA


def test_level_dari_kode():
    assert V.level_from_kode("1.02.02") == "program"
    assert V.level_from_kode("1.02.02.2.01") == "kegiatan"
    assert V.level_from_kode("1.02.02.2.01.0001") == "subkegiatan"


def test_ekstraksi_header_bertingkat_merged(env, tmp_path):
    from app import demo_files as D
    from app.extraction.service import run_extraction

    p = tmp_path / "tc33.xlsx"
    p.write_bytes(D.tc33())
    res = run_extraction(p, "xlsx", "TC33")
    rows = [r for r in res["records"] if r.get("fields")]
    prog = next(r for r in rows if r["kode"] == "1.02.02")
    assert prog["level"] == "program"
    assert prog["fields"]["target_2028"]["v"] == 80
    assert prog["fields"]["target_2028"]["c"] == "E6"          # referensi sel
    assert prog["fields"]["pagu_2028"]["v"] == 1_500_000_000
    assert prog["sheet"] == "T-C.33" and prog["baris"] == 6
    assert any(r["level"] == "total" for r in rows)


def test_rumus_tanpa_nilai_tidak_dianggap_nol(env, tmp_path):
    from app.extraction.service import run_extraction

    wb = Workbook()
    ws = wb.active
    for c, h in enumerate(["Kode", "Program/Kegiatan", "Indikator", "Satuan", "Target 2028", "Pagu Indikatif 2028 (Rp)"], 1):
        ws.cell(1, c, h)
    ws.append(["1.02.02", "Program uji", "Indikator uji", "%", "=1/0", "=SUM(F3:F4)"])
    p = tmp_path / "f.xlsx"
    wb.save(p)
    res = run_extraction(p, "xlsx", "TC33")
    row = next(r for r in res["records"] if r.get("fields"))
    assert row["fields"]["target_2028"]["s"] == V.TIDAK_TERBACA
    assert row["fields"]["target_2028"]["v"] is None
    assert res["status"] == "sebagian"


def test_persen_format_excel(env, tmp_path):
    from app.extraction.service import run_extraction

    wb = Workbook()
    ws = wb.active
    for c, h in enumerate(["Kode", "Program/Kegiatan", "Indikator", "Satuan", "Target 2028"], 1):
        ws.cell(1, c, h)
    ws.append(["1.02.02", "Program", "Ind", "%", 0.85])
    ws["E2"].number_format = "0%"
    p = tmp_path / "p.xlsx"
    wb.save(p)
    row = next(r for r in run_extraction(p, "xlsx", "TC33")["records"] if r.get("fields"))
    assert row["fields"]["target_2028"]["v"] == 85.0
    assert row["fields"]["target_2028"]["s"] == V.PERSEN


def test_dokumen_tidak_dapat_dibaca(env, tmp_path):
    from app import demo_files as D
    from app.extraction.service import run_extraction

    p = tmp_path / "kosong.pdf"
    p.write_bytes(D.blank_pdf())
    res = run_extraction(p, "pdf", "DRAFT_RENJA")
    assert res["status"] == "tidak_terbaca"
    assert res["records"] == []


def test_docx_narasi_dan_bagian(env, tmp_path):
    from app import demo_files as D
    from app.extraction.service import run_extraction

    p = tmp_path / "d.docx"
    p.write_bytes(D.draft_renja())
    res = run_extraction(p, "docx", "DRAFT_RENJA")
    paras = [r for r in res["records"] if r["tipe"] == "paragraf"]
    assert any(r["bagian"] and r["bagian"].startswith("BAB IV") for r in paras)


def test_validasi_berkas_unggahan():
    import pytest

    from app import storage

    with pytest.raises(storage.FileRejected):
        storage.validate_upload("x.exe", b"MZ....")
    with pytest.raises(storage.FileRejected):
        storage.validate_upload("x.xlsx", b"bukan zip")
    with pytest.raises(storage.FileRejected):
        storage.validate_upload("x.pdf", b"%PDF-1.4 /JavaScript (app.alert(1))")
    buf = io.BytesIO()
    Workbook().save(buf)
    assert storage.validate_upload("ok.xlsx", buf.getvalue()) == "xlsx"
