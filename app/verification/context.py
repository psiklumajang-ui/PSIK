"""Konteks pemeriksaan: berkas PD versi terkini, dokumen acuan terpilih, dan master data."""
from __future__ import annotations

from functools import cached_property

from ..db import get_db, loads
from ..extraction import service as X


class Doc:
    """Berkas PD (versi terkini) atau dokumen acuan beserta hasil ekstraksinya."""

    def __init__(self, kind: str, row: dict):
        self.kind = kind  # 'pd' | 'acuan'
        self.row = row
        self.id = row["id"]
        self.jenis = row["jenis_kode"]
        self.nama_berkas = row["nama_berkas"]
        self.versi = row.get("nomor_versi") if kind == "pd" else row.get("versi")
        self.status_baca = row["status_baca"]
        self.label = row.get("label") or self.nama_berkas

    @property
    def readable(self) -> bool:
        return self.status_baca in ("terbaca", "sebagian")

    @cached_property
    def rows(self) -> list[dict]:
        return X.rows_for_version(self.id) if self.kind == "pd" else X.rows_for_acuan(self.id)

    @cached_property
    def all_records(self) -> list[dict]:
        return X.rows_for_version(self.id, False) if self.kind == "pd" else X.rows_for_acuan(self.id, False)

    @cached_property
    def paragraphs(self) -> list[dict]:
        return [r for r in self.all_records if r["tipe_rekaman"] in ("paragraf", "baris_tabel")]

    def has_field(self, f: str) -> bool:
        return any(f in r["fields"] for r in self.rows)

    def ref(self) -> str:
        v = f" (versi {self.versi})" if self.versi else ""
        return f"{self.nama_berkas}{v}"


class Context:
    def __init__(self, session_id: int):
        db = get_db()
        self.db = db
        self.session = dict(db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id]))
        self.pd = dict(db.one("SELECT * FROM perangkat_daerah WHERE id = ?", [self.session["pd_id"]]))
        self.tahapan = dict(db.one(
            "SELECT t.*, y.tahun FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id WHERE t.id = ?",
            [self.session["tahapan_id"]]))
        self.jenis_pd = [dict(r) for r in db.all(
            "SELECT * FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1 ORDER BY urutan")]
        self.docs: dict[str, Doc] = {}
        for r in db.all(
            "SELECT v.*, j.kode AS jenis_kode, j.nama AS label FROM dokumen_perangkat_daerah d "
            "JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id JOIN versi_dokumen v ON v.id = d.versi_terkini_id "
            "WHERE d.pd_id = ? AND d.tahapan_id = ?", [self.pd["id"], self.tahapan["id"]]):
            self.docs[r["jenis_kode"]] = Doc("pd", dict(r))
        self.acuan: dict[str, Doc] = {}
        self.acuan_used: list[dict] = []
        pilihan = (loads(self.session.get("acuan_terpakai"), {}) or {}).get("pilihan", {})
        for j in db.all("SELECT kode, nama FROM jenis_dokumen WHERE kategori = 'acuan' AND is_active = 1"):
            row = None
            if pilihan.get(j["kode"]):
                row = db.one("SELECT * FROM dokumen_acuan WHERE id = ? AND jenis_kode = ?", [pilihan[j["kode"]], j["kode"]])
            if not row:
                row = select_acuan(j["kode"], self.pd["id"], self.tahapan["id"])
            if row:
                d = dict(row)
                d["label"] = d["nama"]
                self.acuan[j["kode"]] = Doc("acuan", d)
                self.acuan_used.append({"id": d["id"], "jenis": j["kode"], "jenis_nama": j["nama"], "nama": d["nama"],
                                        "versi": d["versi"], "status_penetapan": d["status_penetapan"],
                                        "status_baca": d["status_baca"]})

    # -- tahapan sebelumnya
    @cached_property
    def prev_docs(self) -> dict[str, Doc]:
        prev = self.db.one("SELECT id FROM tahapan_verifikasi WHERE tahun_id = ? AND urutan < ? ORDER BY urutan DESC",
                           [self.tahapan["tahun_id"], self.tahapan["urutan"]])
        out: dict[str, Doc] = {}
        if not prev:
            return out
        for r in self.db.all(
            "SELECT v.*, j.kode AS jenis_kode, j.nama AS label FROM dokumen_perangkat_daerah d "
            "JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id JOIN versi_dokumen v ON v.id = d.versi_terkini_id "
            "WHERE d.pd_id = ? AND d.tahapan_id = ?", [self.pd["id"], prev["id"]]):
            out[r["jenis_kode"]] = Doc("pd", dict(r))
        return out

    @cached_property
    def prev_tahapan_nama(self) -> str | None:
        r = self.db.one("SELECT nama FROM tahapan_verifikasi WHERE tahun_id = ? AND urutan < ? ORDER BY urutan DESC",
                        [self.tahapan["tahun_id"], self.tahapan["urutan"]])
        return r["nama"] if r else None

    # -- master
    @cached_property
    def nomenklatur(self) -> dict[str, str]:
        rows = self.db.all("SELECT kode, nama FROM nomenklatur WHERE is_active = 1")
        return {r["kode"]: r["nama"] for r in rows}

    @cached_property
    def wilayah(self) -> set[str]:
        from ..extraction.values import norm_key

        names = {norm_key(r["nama"]) for r in self.db.all("SELECT nama FROM kecamatan WHERE is_active = 1")}
        names |= {norm_key(r["nama"]) for r in self.db.all("SELECT nama FROM desa WHERE is_active = 1")}
        return names

    @cached_property
    def other_pd_names(self) -> list[str]:
        return [r["nama"] for r in self.db.all("SELECT nama FROM perangkat_daerah WHERE id <> ? AND is_active = 1", [self.pd["id"]])]

    @cached_property
    def similarity_threshold(self) -> float:
        v = self.db.scalar("SELECT nilai FROM settings WHERE kunci = 'ambang_kemiripan'")
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.82


def select_acuan(jenis_kode: str, pd_id: int, tahapan_id: int):
    """Pilih dokumen acuan berlaku: utamakan milik PD & tahapan yang sama, lalu versi tertinggi."""
    db = get_db()
    rows = db.all(
        "SELECT * FROM dokumen_acuan WHERE jenis_kode = ? AND status_keberlakuan = 'berlaku' "
        "AND (pd_id = ? OR pd_id IS NULL) AND (tahapan_id = ? OR tahapan_id IS NULL)",
        [jenis_kode, pd_id, tahapan_id])
    if not rows:
        return None
    rows.sort(key=lambda r: (r["pd_id"] is None, r["tahapan_id"] is None, -(r["versi"] or 0), -(r["id"])))
    return rows[0]
