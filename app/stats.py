"""Perhitungan dashboard & rekapitulasi langsung dari database (data aktual)."""
from __future__ import annotations

from .db import get_db
from .security import assigned_pd_ids
from .verification.engine import S_FINAL, S_PERBAIKAN, S_PROSES_PERBAIKAN, S_SEDANG, S_SELESAI, S_ULANG, TL_BELUM, TL_BELUM_MEMENUHI


def active_year() -> dict | None:
    db = get_db()
    t = db.scalar("SELECT nilai FROM settings WHERE kunci = 'tahun_aktif'")
    row = db.one("SELECT * FROM tahun_perencanaan WHERE tahun = ?", [int(t or 2028)])
    return dict(row) if row else None


def tahapan_list(tahun_id: int) -> list[dict]:
    return [dict(r) for r in get_db().all("SELECT * FROM tahapan_verifikasi WHERE tahun_id = ? AND is_active = 1 ORDER BY urutan", [tahun_id])]


def pd_scope(user: dict, tahun_id: int) -> list[dict]:
    ids = assigned_pd_ids(user, tahun_id)
    rows = get_db().all("SELECT * FROM perangkat_daerah WHERE is_active = 1 ORDER BY nama")
    return [dict(r) for r in rows if ids is None or r["id"] in ids]


def monitoring_rows(user: dict, tahapan: dict) -> list[dict]:
    db = get_db()
    pds = pd_scope(user, tahapan["tahun_id"])
    wajib = db.scalar("SELECT COUNT(*) FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1 AND is_wajib = 1") or 0
    out = []
    for pd in pds:
        n_docs = db.scalar(
            "SELECT COUNT(*) FROM dokumen_perangkat_daerah d JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id "
            "WHERE d.pd_id = ? AND d.tahapan_id = ? AND d.versi_terkini_id IS NOT NULL AND j.is_wajib = 1 AND j.is_active = 1",
            [pd["id"], tahapan["id"]]) or 0
        s = db.one("SELECT * FROM verification_sessions WHERE pd_id = ? AND tahapan_id = ?", [pd["id"], tahapan["id"]])
        verif = [r["nama_lengkap"] for r in db.all(
            "SELECT u.nama_lengkap FROM penugasan_verifikator p JOIN users u ON u.id = p.user_id WHERE p.pd_id = ? AND p.tahun_id = ? AND p.is_active = 1",
            [pd["id"], tahapan["tahun_id"]])]
        f_total = f_valid = f_open = 0
        sev = {"kritis": 0, "mayor": 0, "minor": 0}
        ba = None
        if s:
            fs = db.all("SELECT status_validasi, keparahan, status_tindak_lanjut, status_hasil FROM findings WHERE session_id = ? AND status_validasi <> 'kedaluwarsa'", [s["id"]])
            f_total = len(fs)
            f_valid = sum(1 for f in fs if f["status_validasi"] != "draft")
            for f in fs:
                if f["status_validasi"] in ("dikonfirmasi", "dikoreksi") and f["status_hasil"] != "Sesuai":
                    sev[f["keparahan"]] = sev.get(f["keparahan"], 0) + 1
                    if f["status_tindak_lanjut"] in (TL_BELUM, TL_BELUM_MEMENUHI):
                        f_open += 1
            ba = db.one("SELECT * FROM berita_acara WHERE session_id = ? ORDER BY id DESC", [s["id"]])
        progres = 0
        if s and s["terakhir_dijalankan"]:
            progres = 40 + (int(50 * f_valid / f_total) if f_total else 50)
            if s["status"] in (S_SELESAI, S_FINAL, S_PERBAIKAN):
                progres = 100
        out.append({"pd": pd, "verifikator": verif, "dok": n_docs, "wajib": wajib, "session": dict(s) if s else None,
                    "status": s["status"] if s else "Belum Diperiksa", "progres": progres, "temuan": f_total,
                    "temuan_valid": f_valid, "terbuka": f_open, "sev": sev,
                    "ba": dict(ba) if ba else None})
    return out


def dashboard(user: dict, tahapan_id: int | None = None) -> dict:
    db = get_db()
    year = active_year()
    if not year:
        return {"year": None}
    tl = tahapan_list(year["id"])
    sel = next((t for t in tl if t["id"] == tahapan_id), tl[0] if tl else None)
    rows = monitoring_rows(user, sel) if sel else []
    per_tahapan = []
    for t in tl:
        rs = rows if sel and t["id"] == sel["id"] else monitoring_rows(user, t)
        per_tahapan.append({"tahapan": t, "total": len(rs),
                            "kumpul": sum(1 for r in rs if r["dok"] > 0),
                            "lengkap": sum(1 for r in rs if r["wajib"] and r["dok"] >= r["wajib"]),
                            "sedang": sum(1 for r in rs if r["status"] in (S_SEDANG, S_ULANG)),
                            "perbaikan": sum(1 for r in rs if r["status"] in (S_PERBAIKAN, S_PROSES_PERBAIKAN)),
                            "selesai": sum(1 for r in rs if r["status"] in (S_SELESAI, S_FINAL))})
    cur = next((p for p in per_tahapan if sel and p["tahapan"]["id"] == sel["id"]), None)
    sess_ids = [r["session"]["id"] for r in rows if r["session"]]
    kat = []
    ba_count = 0
    if sess_ids:
        marks = ",".join("?" for _ in sess_ids)
        kat = [dict(r) for r in db.all(
            f"SELECT COALESCE(k.nama, r.kategori_kode, 'Manual') AS kategori, COUNT(*) AS n FROM findings f "
            f"LEFT JOIN verification_rules r ON r.id = f.rule_id LEFT JOIN kategori_temuan k ON k.kode = r.kategori_kode "
            f"WHERE f.session_id IN ({marks}) AND f.status_validasi IN ('dikonfirmasi','dikoreksi') AND f.status_hasil <> 'Sesuai' "
            f"GROUP BY COALESCE(k.nama, r.kategori_kode, 'Manual') ORDER BY n DESC", sess_ids)][:8]
        ba_count = db.scalar(f"SELECT COUNT(*) FROM berita_acara WHERE session_id IN ({marks}) AND status = 'disetujui'", sess_ids) or 0
    sev = {k: sum(r["sev"][k] for r in rows) for k in ("kritis", "mayor", "minor")}
    return {"year": year, "tahapan": tl, "sel": sel, "rows": rows, "per_tahapan": per_tahapan, "cur": cur, "kategori": kat,
            "sev": sev, "terbuka": sum(r["terbuka"] for r in rows), "ba_terbit": ba_count,
            "draft": sum(r["temuan"] - r["temuan_valid"] for r in rows)}
