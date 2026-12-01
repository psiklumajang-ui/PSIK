"""Mesin pemeriksaan: menjalankan aturan aktif, menyimpan hasil, dan menyinkronkan temuan antarputaran."""
from __future__ import annotations

import hashlib
import traceback

from ..db import dumps, get_db, loads, now
from ..security import log_activity
from .context import Context
from .rules import BDV, HANDLERS, PERLU_KLARIFIKASI, SESUAI, TIDAK_RELEVAN, TIDAK_SESUAI, Item, Outcome

# Status sesi (pengendalian tindak lanjut)
S_BELUM = "Belum Diperiksa"
S_SEDANG = "Sedang Diperiksa"
S_PERBAIKAN = "Memerlukan Perbaikan"
S_PROSES_PERBAIKAN = "Dalam Proses Perbaikan"
S_ULANG = "Pemeriksaan Ulang"
S_SELESAI = "Selesai Diverifikasi"
S_FINAL = "Difinalisasi"
SESSION_STATUSES = [S_BELUM, S_SEDANG, S_PERBAIKAN, S_PROSES_PERBAIKAN, S_ULANG, S_SELESAI, S_FINAL]

# Status tindak lanjut temuan
TL_BELUM = "Belum Ditindaklanjuti"
TL_SUDAH = "Sudah Ditindaklanjuti"
TL_BELUM_MEMENUHI = "Belum Memenuhi Rekomendasi"
TL_SELESAI = "Selesai"
TL_JUSTIFIKASI = "Disetujui dengan Justifikasi"
TL_STATUSES = [TL_BELUM, TL_SUDAH, TL_BELUM_MEMENUHI, TL_SELESAI, TL_JUSTIFIKASI]
TL_TUNTAS = (TL_SELESAI, TL_JUSTIFIKASI)

VALIDASI_LABEL = {"draft": "Belum divalidasi", "dikonfirmasi": "Dikonfirmasi", "dikoreksi": "Dikoreksi",
                  "ditolak": "Ditolak", "kedaluwarsa": "Tidak terdeteksi lagi"}


class SessionLocked(Exception):
    pass


def ensure_session(pd_id: int, tahapan_id: int) -> dict:
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE pd_id = ? AND tahapan_id = ?", [pd_id, tahapan_id])
    if s:
        return dict(s)
    try:
        sid = db.insert("verification_sessions", {"pd_id": pd_id, "tahapan_id": tahapan_id, "status": S_BELUM, "created_at": now()})
    except Exception:
        db.conn().rollback()
        s = db.one("SELECT * FROM verification_sessions WHERE pd_id = ? AND tahapan_id = ?", [pd_id, tahapan_id])
        return dict(s)
    carry_forward(sid)
    return dict(db.one("SELECT * FROM verification_sessions WHERE id = ?", [sid]))


def carry_forward(session_id: int) -> int:
    """Teruskan temuan terkonfirmasi yang belum tuntas dari tahapan sebelumnya (sebagai draft untuk ditelaah ulang)."""
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id])
    t = db.one("SELECT * FROM tahapan_verifikasi WHERE id = ?", [s["tahapan_id"]])
    prev_t = db.one("SELECT id, nama FROM tahapan_verifikasi WHERE tahun_id = ? AND urutan < ? ORDER BY urutan DESC",
                    [t["tahun_id"], t["urutan"]])
    if not prev_t:
        return 0
    prev_s = db.one("SELECT id FROM verification_sessions WHERE pd_id = ? AND tahapan_id = ?", [s["pd_id"], prev_t["id"]])
    if not prev_s:
        return 0
    rows = db.all(
        "SELECT * FROM findings WHERE session_id = ? AND status_validasi IN ('dikonfirmasi','dikoreksi') "
        "AND status_hasil <> ? AND status_tindak_lanjut NOT IN (?, ?)", [prev_s["id"], SESUAI, *TL_TUNTAS])
    n = 0
    for f in rows:
        if db.one("SELECT id FROM findings WHERE session_id = ? AND diteruskan_dari = ?", [session_id, f["id"]]):
            continue
        data = {k: f[k] for k in ("pd_id", "rule_id", "jenis_pemeriksaan", "grup", "jenis_kode", "nama_berkas", "lokasi",
                                  "dokumen_acuan", "nilai_berkas", "nilai_acuan", "selisih", "uraian", "rekomendasi",
                                  "status_hasil", "keparahan", "keyakinan", "sidik_jari")}
        data.update({"session_id": session_id, "tahapan_id": s["tahapan_id"], "sumber": "terusan",
                     "kode": _next_kode(session_id), "status_validasi": "draft", "status_tindak_lanjut": f["status_tindak_lanjut"],
                     "diteruskan_dari": f["id"], "catatan_verifikator": f"Diteruskan dari {prev_t['nama']} ({f['kode']}).",
                     "terdeteksi_ulang": 0, "created_at": now()})
        fid = db.insert("findings", data)
        for e in db.all("SELECT * FROM finding_evidence WHERE finding_id = ?", [f["id"]]):
            ev = {k: e[k] for k in ("peran", "extracted_id", "nama_berkas", "nomor_versi", "sheet", "sel", "nomor_baris", "nomor_halaman", "bagian", "teks")}
            db.insert("finding_evidence", {**ev, "finding_id": fid})
        n += 1
    return n


def _next_kode(session_id: int) -> str:
    db = get_db()
    s = db.one("SELECT s.id, t.kode AS tkode, y.tahun FROM verification_sessions s JOIN tahapan_verifikasi t ON t.id = s.tahapan_id "
               "JOIN tahun_perencanaan y ON y.id = t.tahun_id WHERE s.id = ?", [session_id])
    n = db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ?", [session_id]) or 0
    while True:
        n += 1
        kode = f"T{s['tahun']}-{s['tkode'][:3]}-{session_id:03d}-{n:04d}"
        if not db.one("SELECT id FROM findings WHERE kode = ?", [kode]):
            return kode


def _fingerprint(rule_kode: str, it: Item) -> str:
    base = f"{rule_kode}|{it.doc.jenis if it.doc else ''}|{it.kunci}|{it.field}"
    return hashlib.sha1(base.encode()).hexdigest()[:40]


def _evidence(it: Item) -> list[dict]:
    ev = []

    def add(peran, doc, row, field=None, teks=None):
        if not doc and not teks:
            return
        sel = None
        if row and field and (row.get("fields") or {}).get(field):
            sel = row["fields"][field]["c"]
        ev.append({"peran": peran, "extracted_id": row.get("id") if row else None,
                   "nama_berkas": doc.nama_berkas if doc else None, "nomor_versi": doc.versi if doc else None,
                   "sheet": row.get("sheet") if row else None, "sel": sel,
                   "nomor_baris": row.get("nomor_baris") if row else None,
                   "nomor_halaman": row.get("nomor_halaman") if row else None,
                   "bagian": row.get("bagian") if row else None,
                   "teks": (teks or (row.get("teks_sumber") if row else None) or "")[:2000]})

    add("diperiksa", it.doc, it.row, it.field)
    if it.ref_doc:
        add("acuan" if it.ref_doc.kind == "acuan" else "pembanding", it.ref_doc, it.ref_row, it.field)
    for x in it.extra_evidence:
        if x.get("row"):
            add("diperiksa", x.get("doc") or it.doc, x["row"], it.field)
        elif x.get("teks"):
            add("diperiksa", it.doc, it.row, None, x["teks"])
    return ev


def run_session(session_id: int, user_id: int | None = None, only_groups: list[str] | None = None) -> dict:
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id])
    if s["terkunci"]:
        raise SessionLocked("Hasil verifikasi telah dikunci. Minta Supervisor membuka kunci untuk memeriksa ulang.")
    ctx = Context(session_id)
    run_no = (db.scalar("SELECT MAX(run_no) FROM verification_results WHERE session_id = ?", [session_id]) or 0) + 1
    rules = db.all("SELECT * FROM verification_rules WHERE is_active = 1 ORDER BY urutan, id")
    if only_groups:
        rules = [r for r in rules if r["grup"] in only_groups]
    detected: set[str] = set()
    tally = {SESUAI: 0, TIDAK_SESUAI: 0, PERLU_KLARIFIKASI: 0, BDV: 0, TIDAK_RELEVAN: 0}
    ts = now()
    for rule in rules:
        fn = HANDLERS.get(rule["tipe"])
        params = loads(rule["parameter"], {}) or {}
        if not fn:
            out = Outcome(BDV, 0, [], f"Tipe aturan '{rule['tipe']}' tidak dikenal.")
        else:
            try:
                out = fn(ctx, params, dict(rule))
            except Exception as e:
                out = Outcome(BDV, 0, [], f"Kesalahan saat menjalankan aturan: {e}")
                traceback.print_exc()
        tally[out.status] = tally.get(out.status, 0) + 1
        n_bad = sum(1 for i in out.items if i.status in (TIDAK_SESUAI, PERLU_KLARIFIKASI))
        db.insert("verification_results", {"session_id": session_id, "rule_id": rule["id"], "run_no": run_no, "grup": rule["grup"],
                                           "status": out.status, "jumlah_diperiksa": out.checked, "jumlah_tidak_sesuai": n_bad,
                                           "pesan": out.pesan[:2000] if out.pesan else None, "created_at": ts})
        for it in out.items:
            if it.status in (SESUAI, TIDAK_RELEVAN):
                continue
            fp = _fingerprint(rule["kode"], it)
            detected.add(fp)
            _upsert_finding(session_id, ctx, rule, it, fp, run_no, user_id)
    _sync_missing(session_id, detected, run_no, user_id, [r["id"] for r in rules])
    evaluable = tally[SESUAI] + tally[TIDAK_SESUAI] + tally[PERLU_KLARIFIKASI]
    applicable = len(rules) - tally[TIDAK_RELEVAN]
    skor = round((tally[SESUAI] + 0.5 * tally[PERLU_KLARIFIKASI]) / evaluable * 100, 1) if evaluable else None
    cakup = round(evaluable / applicable * 100, 1) if applicable else None
    status = s["status"]
    if status == S_BELUM:
        status = S_SEDANG
    elif status in (S_PERBAIKAN, S_PROSES_PERBAIKAN):
        status = S_ULANG
    db.update("verification_sessions", session_id, {
        "status": status, "skor_kesesuaian": skor, "ketercakupan": cakup, "terakhir_dijalankan": ts, "dijalankan_oleh": user_id,
        "acuan_terpakai": dumps({**(loads(s["acuan_terpakai"], {}) or {}), "terpakai": ctx.acuan_used, "run_no": run_no}),
        "updated_at": ts})
    log_activity(user_id, "jalankan_pemeriksaan", "verification_sessions", session_id,
                 {"run_no": run_no, "ringkasan": tally, "skor": skor, "ketercakupan": cakup})
    return {"run_no": run_no, "ringkasan": tally, "skor": skor, "ketercakupan": cakup}


def _upsert_finding(session_id: int, ctx: Context, rule, it: Item, fp: str, run_no: int, user_id) -> None:
    db = get_db()
    keparahan = it.keparahan or rule["keparahan"]
    if it.status == BDV:
        keparahan = "minor"
    acuan_txt = it.ref_doc.ref() if it.ref_doc else None
    data = {
        "jenis_pemeriksaan": rule["nama"], "grup": rule["grup"], "jenis_kode": it.doc.jenis if it.doc else rule["grup"],
        "versi_id": it.doc.id if it.doc and it.doc.kind == "pd" else None,
        "nama_berkas": it.doc.ref() if it.doc else None, "lokasi": it.lokasi, "dokumen_acuan": acuan_txt,
        "nilai_berkas": (it.nilai_berkas or None) and str(it.nilai_berkas)[:1000],
        "nilai_acuan": (it.nilai_acuan or None) and str(it.nilai_acuan)[:1000], "selisih": it.selisih,
        "uraian": it.uraian[:4000], "status_hasil": it.status, "keparahan": keparahan,
        "keyakinan": round(float(it.keyakinan), 3), "terdeteksi_ulang": 1, "run_no": run_no, "updated_at": now(),
    }
    rek = it.rekomendasi or rule["rekomendasi"]
    existing = db.one("SELECT * FROM findings WHERE session_id = ? AND sidik_jari = ? AND sumber IN ('otomatis','ai') ORDER BY id DESC",
                      [session_id, fp])
    if existing:
        upd = dict(data)
        if existing["status_validasi"] == "dikoreksi":
            # pertahankan koreksi verifikator atas uraian/rekomendasi/status
            for k in ("uraian", "status_hasil", "keparahan"):
                upd.pop(k, None)
        else:
            upd["rekomendasi"] = rek
        if existing["status_validasi"] == "kedaluwarsa":
            upd["status_validasi"] = "draft"
        if existing["status_validasi"] in ("dikonfirmasi", "dikoreksi") and existing["status_tindak_lanjut"] in (TL_SUDAH, TL_BELUM) \
                and existing["run_no"] and existing["run_no"] < run_no and _revised_since(existing):
            upd["status_tindak_lanjut"] = TL_BELUM_MEMENUHI
            db.insert("tindak_lanjut", {"finding_id": existing["id"], "status": TL_BELUM_MEMENUHI, "otomatis": 1,
                                        "catatan": "Temuan masih terdeteksi pada pemeriksaan ulang setelah berkas revisi diunggah.",
                                        "versi_id": data["versi_id"], "user_id": user_id, "created_at": now()})
        db.update("findings", existing["id"], upd)
        db.execute("DELETE FROM finding_evidence WHERE finding_id = ?", [existing["id"]])
        fid = existing["id"]
    else:
        data.update({"kode": _next_kode(session_id), "session_id": session_id, "pd_id": ctx.pd["id"], "tahapan_id": ctx.tahapan["id"],
                     "rule_id": rule["id"], "sumber": "ai" if rule["tipe"] == "ai_substansi" else "otomatis",
                     "rekomendasi": rek, "status_validasi": "draft", "status_tindak_lanjut": TL_BELUM,
                     "sidik_jari": fp, "created_at": now()})
        fid = db.insert("findings", data)
    for ev in _evidence(it):
        db.insert("finding_evidence", {**ev, "finding_id": fid})


def _revised_since(f) -> bool:
    """True bila ada berkas revisi pada sesi ini yang diunggah setelah temuan divalidasi."""
    if f["status_tindak_lanjut"] == TL_SUDAH:
        return True
    if not f["divalidasi_pada"]:
        return False
    n = get_db().scalar(
        "SELECT COUNT(*) FROM versi_dokumen v JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id "
        "WHERE d.pd_id = ? AND d.tahapan_id = ? AND v.nomor_versi > 1 AND v.diunggah_pada >= ?",
        [f["pd_id"], f["tahapan_id"], f["divalidasi_pada"]])
    return bool(n)


def _sync_missing(session_id: int, detected: set[str], run_no: int, user_id, rule_ids: list[int]) -> None:
    """Temuan otomatis yang tidak terdeteksi lagi: draft -> kedaluwarsa; terkonfirmasi -> Sudah Ditindaklanjuti (perlu konfirmasi Selesai)."""
    db = get_db()
    if not rule_ids:
        return
    marks = ",".join("?" for _ in rule_ids)
    rows = db.all(f"SELECT * FROM findings WHERE session_id = ? AND sumber IN ('otomatis','ai') AND rule_id IN ({marks})",
                  [session_id, *rule_ids])
    for f in rows:
        if f["sidik_jari"] in detected:
            continue
        if not f["terdeteksi_ulang"] and f["status_validasi"] == "kedaluwarsa":
            continue
        upd = {"terdeteksi_ulang": 0, "updated_at": now()}
        if f["status_validasi"] == "draft":
            upd["status_validasi"] = "kedaluwarsa"
        elif f["status_validasi"] in ("dikonfirmasi", "dikoreksi") and f["status_tindak_lanjut"] not in TL_TUNTAS \
                and f["status_tindak_lanjut"] != TL_SUDAH:
            upd["status_tindak_lanjut"] = TL_SUDAH
            db.insert("tindak_lanjut", {"finding_id": f["id"], "status": TL_SUDAH, "otomatis": 1,
                                        "catatan": f"Tidak terdeteksi lagi pada pemeriksaan ke-{run_no}. Verifikator perlu menandai Selesai.",
                                        "user_id": user_id, "created_at": now()})
        db.update("findings", f["id"], upd)


def latest_results(session_id: int) -> list[dict]:
    db = get_db()
    run = db.scalar("SELECT MAX(run_no) FROM verification_results WHERE session_id = ?", [session_id])
    if not run:
        return []
    return [dict(r) for r in db.all(
        "SELECT vr.*, r.kode AS rule_kode, r.nama AS rule_nama, r.keparahan AS rule_keparahan FROM verification_results vr "
        "LEFT JOIN verification_rules r ON r.id = vr.rule_id WHERE vr.session_id = ? AND vr.run_no = ? ORDER BY r.urutan, vr.id",
        [session_id, run])]


def on_revision_uploaded(pd_id: int, tahapan_id: int) -> None:
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE pd_id = ? AND tahapan_id = ?", [pd_id, tahapan_id])
    if s and s["status"] == S_PERBAIKAN:
        db.update("verification_sessions", s["id"], {"status": S_PROSES_PERBAIKAN, "updated_at": now()})


def finalize_check(session_id: int, user_id: int) -> tuple[bool, str]:
    """Finalisasi pemeriksaan oleh verifikator: semua temuan harus sudah divalidasi."""
    db = get_db()
    s = db.one("SELECT * FROM verification_sessions WHERE id = ?", [session_id])
    if s["terkunci"]:
        return False, "Sesi telah dikunci."
    if not s["terakhir_dijalankan"]:
        return False, "Pemeriksaan otomatis belum pernah dijalankan."
    drafts = db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi = 'draft'", [session_id])
    if drafts:
        return False, f"Masih ada {drafts} temuan yang belum divalidasi (konfirmasi/tolak/koreksi)."
    open_ = db.scalar(
        "SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi IN ('dikonfirmasi','dikoreksi') "
        "AND status_hasil IN (?, ?) AND status_tindak_lanjut NOT IN (?, ?)",
        [session_id, TIDAK_SESUAI, PERLU_KLARIFIKASI, *TL_TUNTAS])
    new_status = S_PERBAIKAN if open_ else S_SELESAI
    db.update("verification_sessions", session_id, {"status": new_status, "difinalisasi_oleh": user_id, "difinalisasi_pada": now(), "updated_at": now()})
    log_activity(user_id, "finalisasi_pemeriksaan", "verification_sessions", session_id, {"status": new_status, "temuan_terbuka": open_})
    return True, new_status
