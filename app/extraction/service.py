"""Menjalankan ekstraksi untuk versi dokumen PD / dokumen acuan dan menyimpannya ke extracted_data."""
from __future__ import annotations

import traceback

from .. import config, storage
from ..db import dumps, get_db, loads, now
from . import values as V
from .docs import UnreadableDocument, extract_docx, extract_pdf
from .excel import UnreadableWorkbook
from .excel import extract as extract_excel

STATUS_LABEL = {
    "menunggu": "Menunggu diproses",
    "proses": "Sedang diproses",
    "terbaca": "Terbaca",
    "sebagian": "Terbaca sebagian",
    "tidak_terbaca": "Tidak dapat dibaca",
    "gagal": "Gagal diproses",
}


def profile_for(jenis_kode: str) -> dict:
    row = get_db().one("SELECT profil_parser FROM jenis_dokumen WHERE kode = ?", [jenis_kode])
    return loads(row["profil_parser"] if row else None, {}) or {}


def _make_key(rec: dict) -> str | None:
    if rec.get("kode"):
        k = rec["kode"]
        if rec.get("indikator"):
            k += "|" + V.norm_key(rec["indikator"])
        return k[:250]
    if rec.get("indikator"):
        return ("|" + V.norm_key(rec["indikator"]))[:250]
    if rec.get("uraian"):
        return ("#" + V.norm_key(rec["uraian"]))[:250]
    return None


def run_extraction(path, ext: str, jenis_kode: str) -> dict:
    profile = profile_for(jenis_kode)
    warns: list[str] = []
    infos: list[dict] = []
    try:
        if ext in ("xlsx", "xls"):
            records, infos, warns = extract_excel(path, ext, profile)
        elif ext == "docx":
            records, warns = extract_docx(path, profile)
        elif ext == "pdf":
            records, warns = extract_pdf(path, profile, config.settings.ocr_enabled, config.settings.ocr_lang)
        else:
            return {"status": "tidak_terbaca", "pesan": f"Format .{ext} tidak didukung", "records": []}
    except (UnreadableWorkbook, UnreadableDocument) as e:
        return {"status": "tidak_terbaca", "pesan": str(e), "records": []}
    except Exception as e:  # jangan pernah menganggap gagal baca sebagai data kosong/nol
        return {"status": "gagal", "pesan": f"Kesalahan pemrosesan: {e}", "records": [], "trace": traceback.format_exc()[-2000:]}

    struct = [r for r in records if r.get("fields")]
    status = "terbaca"
    expects_table = bool(profile.get("fields")) and profile.get("mode", "tabel") == "tabel"
    if expects_table and not struct:
        status = "sebagian" if records else "tidak_terbaca"
        warns.insert(0, "Struktur tabel tidak dikenali sesuai profil jenis dokumen. Periksa header atau sesuaikan profil parser di Master Data > Jenis Dokumen.")
    if not records:
        status = "tidak_terbaca"
    unreadable_cells = sum(1 for r in struct for f in r["fields"].values() if f.get("s") == V.TIDAK_TERBACA)
    if unreadable_cells and status == "terbaca":
        status = "sebagian"
        warns.append(f"{unreadable_cells} sel tidak terbaca (rumus rusak/tanpa nilai). Nilai tersebut TIDAK dianggap nol.")
    pesan = {"peringatan": warns, "sheet": infos, "jumlah_rekaman": len(records), "jumlah_baris_terstruktur": len(struct)}
    return {"status": status, "pesan": pesan, "records": records}


def _store_records(records: list[dict], sumber: str, jenis_kode: str, nama_berkas: str, nomor_versi: int | None,
                   versi_id: int | None = None, acuan_id: int | None = None) -> None:
    db = get_db()
    ts = now()
    with db.transaction():
        if versi_id:
            db.execute("DELETE FROM extracted_data WHERE versi_id = ?", [versi_id])
        if acuan_id:
            db.execute("DELETE FROM extracted_data WHERE acuan_id = ?", [acuan_id])
        for r in records:
            db.execute(
                "INSERT INTO extracted_data (sumber, versi_id, acuan_id, jenis_kode, tipe_rekaman, nama_berkas, nomor_versi, "
                "sheet, nomor_baris, nomor_halaman, bagian, kode, level, uraian, indikator, satuan, kunci, fields, teks_sumber, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [sumber, versi_id, acuan_id, jenis_kode, r.get("tipe", "baris"), nama_berkas, nomor_versi,
                 r.get("sheet"), r.get("baris"), r.get("halaman"), r.get("bagian"), r.get("kode"), r.get("level"),
                 r.get("uraian"), r.get("indikator"), r.get("satuan"), _make_key(r),
                 dumps(r["fields"]) if r.get("fields") else None, (r.get("teks") or "")[:4000], ts],
            )


def extract_version(versi_id: int) -> dict:
    db = get_db()
    v = db.one(
        "SELECT v.*, j.kode AS jenis_kode FROM versi_dokumen v JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id "
        "JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id WHERE v.id = ?", [versi_id])
    if not v:
        raise ValueError("Versi dokumen tidak ditemukan")
    db.update("versi_dokumen", versi_id, {"status_baca": "proses"})
    res = run_extraction(storage.abspath(v["path_berkas"]), v["ekstensi"], v["jenis_kode"])
    _store_records(res["records"], "pd", v["jenis_kode"], v["nama_berkas"], v["nomor_versi"], versi_id=versi_id)
    db.update("versi_dokumen", versi_id, {"status_baca": res["status"], "pesan_baca": dumps(res["pesan"])})
    return res


def extract_acuan(acuan_id: int) -> dict:
    db = get_db()
    a = db.one("SELECT * FROM dokumen_acuan WHERE id = ?", [acuan_id])
    if not a:
        raise ValueError("Dokumen acuan tidak ditemukan")
    db.update("dokumen_acuan", acuan_id, {"status_baca": "proses"})
    res = run_extraction(storage.abspath(a["path_berkas"]), a["ekstensi"], a["jenis_kode"])
    _store_records(res["records"], "acuan", a["jenis_kode"], a["nama_berkas"], a["versi"], acuan_id=acuan_id)
    db.update("dokumen_acuan", acuan_id, {"status_baca": res["status"], "pesan_baca": dumps(res["pesan"])})
    return res


def rows_for_version(versi_id: int, structured_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM extracted_data WHERE versi_id = ?"
    if structured_only:
        sql += " AND fields IS NOT NULL"
    sql += " ORDER BY id"
    out = []
    for r in get_db().all(sql, [versi_id]):
        d = dict(r)
        d["fields"] = loads(r["fields"], {}) or {}
        out.append(d)
    return out


def rows_for_acuan(acuan_id: int, structured_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM extracted_data WHERE acuan_id = ?"
    if structured_only:
        sql += " AND fields IS NOT NULL"
    sql += " ORDER BY id"
    out = []
    for r in get_db().all(sql, [acuan_id]):
        d = dict(r)
        d["fields"] = loads(r["fields"], {}) or {}
        out.append(d)
    return out
