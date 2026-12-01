"""Rute: dokumen acuan, unggah berkas PD (versi), preview, data ekstraksi & koreksi, perbandingan versi."""
from __future__ import annotations

import hashlib
import json

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import jobs, security, storage
from .db import dumps, get_db, loads, now
from .extraction import values as V
from .extraction.service import STATUS_LABEL, rows_for_acuan, rows_for_version
from .verification.diff import diff_narasi, diff_rows
from .verification.engine import ensure_session, on_revision_uploaded
from .web import NotFound, fget, file_response, get_or_404, page, paginate, redirect, render, client_ip, wants_json


def _tahapan_by_kode(kode: str) -> dict:
    from .stats import active_year

    y = active_year()
    t = get_db().one("SELECT t.*, y.tahun FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id "
                     "WHERE t.kode = ? AND t.tahun_id = ?", [kode.upper(), y["id"] if y else 0])
    if not t:
        raise NotFound("Tahapan tidak ditemukan.")
    return dict(t)


# ------------------------------------------------------------------ dokumen acuan
@page()
def acuan_list(request: Request, user, form):
    db = get_db()
    q = request.query_params
    sql = ("SELECT a.*, j.nama AS jenis_nama, p.nama AS pd_nama, t.nama AS tahapan_nama, u.nama_lengkap AS pengunggah "
           "FROM dokumen_acuan a JOIN jenis_dokumen j ON j.kode = a.jenis_kode LEFT JOIN perangkat_daerah p ON p.id = a.pd_id "
           "LEFT JOIN tahapan_verifikasi t ON t.id = a.tahapan_id LEFT JOIN users u ON u.id = a.diunggah_oleh WHERE 1=1")
    params = []
    if q.get("jenis"):
        sql += " AND a.jenis_kode = ?"
        params.append(q["jenis"])
    if q.get("pd"):
        sql += " AND a.pd_id = ?"
        params.append(int(q["pd"]))
    if q.get("berlaku") in ("berlaku", "tidak_berlaku"):
        sql += " AND a.status_keberlakuan = ?"
        params.append(q["berlaku"])
    ids = security.assigned_pd_ids(user)
    if ids is not None:
        sql += f" AND (a.pd_id IS NULL OR a.pd_id IN ({','.join(str(int(i)) for i in ids) or '0'}))"
    sql += " ORDER BY a.jenis_kode, a.pd_id, a.versi DESC"
    rows = db.all(sql, params)
    return render(request, "acuan_list.html", {
        "pg": paginate(rows, request), "q": dict(q), "STATUS_LABEL_BACA": STATUS_LABEL,
        "jenis": db.all("SELECT kode, nama FROM jenis_dokumen WHERE kategori = 'acuan' AND is_active = 1 ORDER BY urutan"),
        "pds": db.all("SELECT id, nama FROM perangkat_daerah WHERE is_active = 1 ORDER BY nama"),
        "tahapan": db.all("SELECT t.id, t.nama, y.tahun FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id ORDER BY y.tahun, t.urutan")})


@page(roles=["admin"])
def acuan_upload(request: Request, user, form):
    db = get_db()
    files = request.state.files.get("berkas") or []
    jenis = fget(form, "jenis_kode")
    j = db.one("SELECT * FROM jenis_dokumen WHERE kode = ? AND kategori = 'acuan'", [jenis])
    if not j:
        return redirect("/acuan", "Jenis dokumen acuan tidak valid.", "err")
    if not files:
        return redirect("/acuan", "Pilih berkas untuk diunggah.", "err")
    pd_id = int(fget(form, "pd_id") or 0) or None
    tahapan_id = int(fget(form, "tahapan_id") or 0) or None
    nama = fget(form, "nama") or j["nama"]
    allowed = set(x.strip() for x in j["ekstensi"].split(",")) & storage.ALLOWED_EXT
    msgs, ok = [], 0
    for fname, data in files:
        try:
            ext = storage.validate_upload(fname, data, allowed)
        except storage.FileRejected as e:
            msgs.append(f"{fname}: {e}")
            continue
        rel, sha = storage.store(data, ext, "acuan")
        prev = db.scalar("SELECT MAX(versi) FROM dokumen_acuan WHERE jenis_kode = ? AND COALESCE(pd_id, 0) = ? AND nama = ?",
                         [jenis, pd_id or 0, nama]) or 0
        aid = db.insert("dokumen_acuan", {
            "jenis_kode": jenis, "nama": nama, "pd_id": pd_id, "tahun": fget(form, "tahun") or None, "tahapan_id": tahapan_id,
            "versi": prev + 1, "status_penetapan": fget(form, "status_penetapan") or None, "status_keberlakuan": "berlaku",
            "keterangan": fget(form, "keterangan") or None, "nama_berkas": storage.safe_filename(fname), "path_berkas": rel,
            "ekstensi": ext, "ukuran": len(data), "sha256": sha, "status_baca": "menunggu", "diunggah_oleh": user["id"], "diunggah_pada": now()})
        if fget(form, "ganti_lama") == "1" and prev:
            db.execute("UPDATE dokumen_acuan SET status_keberlakuan = 'tidak_berlaku', updated_at = ? WHERE jenis_kode = ? "
                       "AND COALESCE(pd_id, 0) = ? AND nama = ? AND id <> ?", [now(), jenis, pd_id or 0, nama, aid])
        jobs.enqueue("ekstraksi_acuan", aid, user["id"])
        security.log_activity(user["id"], "unggah_acuan", "dokumen_acuan", aid, {"berkas": fname, "jenis": jenis, "versi": prev + 1}, client_ip(request))
        ok += 1
    msg = f"{ok} dokumen acuan diunggah dan sedang diproses."
    if msgs:
        msg += " Ditolak: " + " | ".join(msgs)
    return redirect("/acuan", msg, "warn" if msgs else "ok")


@page()
def acuan_detail(request: Request, user, form):
    db = get_db()
    a = get_or_404("SELECT a.*, j.nama AS jenis_nama, p.nama AS pd_nama FROM dokumen_acuan a JOIN jenis_dokumen j ON j.kode = a.jenis_kode "
                   "LEFT JOIN perangkat_daerah p ON p.id = a.pd_id WHERE a.id = ?", [request.path_params["aid"]])
    if a["pd_id"]:
        security.require_pd(user, a["pd_id"])
    if request.method == "POST":
        security.require_role(user, "admin")
        data = {"nama": fget(form, "nama") or a["nama"], "status_penetapan": fget(form, "status_penetapan") or None,
                "status_keberlakuan": fget(form, "status_keberlakuan") if fget(form, "status_keberlakuan") in ("berlaku", "tidak_berlaku") else a["status_keberlakuan"],
                "tahun": fget(form, "tahun") or None, "keterangan": fget(form, "keterangan") or None, "updated_at": now()}
        db.update("dokumen_acuan", a["id"], data)
        security.log_activity(user["id"], "ubah_acuan", "dokumen_acuan", a["id"], data, client_ip(request))
        return redirect(f"/acuan/{a['id']}", "Metadata dokumen acuan diperbarui.")
    rows = rows_for_acuan(a["id"], structured_only=False)
    return render(request, "acuan_detail.html", {"a": a, "pesan": loads(a["pesan_baca"], {}) or {}, "pg": paginate(rows, request, 50),
                                                 "STATUS_LABEL_BACA": STATUS_LABEL, "fields_of": _field_names(rows)})


@page(roles=["admin"])
def acuan_reprocess(request: Request, user, form):
    a = get_or_404("SELECT * FROM dokumen_acuan WHERE id = ?", [request.path_params["aid"]])
    get_db().update("dokumen_acuan", a["id"], {"status_baca": "menunggu"})
    jobs.enqueue("ekstraksi_acuan", a["id"], user["id"])
    return redirect(f"/acuan/{a['id']}", "Dokumen dijadwalkan untuk dibaca ulang.")


@page()
def acuan_download(request: Request, user, form):
    a = get_or_404("SELECT * FROM dokumen_acuan WHERE id = ?", [request.path_params["aid"]])
    if a["pd_id"]:
        security.require_pd(user, a["pd_id"])
    security.log_activity(user["id"], "unduh_acuan", "dokumen_acuan", a["id"], None, client_ip(request))
    return file_response(storage.read(a["path_berkas"]), a["nama_berkas"], inline=request.query_params.get("inline") == "1" and a["ekstensi"] == "pdf")


@page()
def acuan_preview(request: Request, user, form):
    a = get_or_404("SELECT * FROM dokumen_acuan WHERE id = ?", [request.path_params["aid"]])
    if a["pd_id"]:
        security.require_pd(user, a["pd_id"])
    pv = preview_data(a["path_berkas"], a["ekstensi"], lambda: rows_for_acuan(a["id"], False)[:3000])
    return render(request, "_preview.html", {"pv": pv, "pdf_url": f"/acuan/{a['id']}/unduh?inline=1"})


def _field_names(rows):
    names = []
    for r in rows:
        for k in (r.get("fields") or {}):
            if k not in names:
                names.append(k)
    return names


# ------------------------------------------------------------------ verifikasi: daftar PD per tahapan
@page()
def verif_list(request: Request, user, form):
    from .stats import monitoring_rows

    t = _tahapan_by_kode(request.path_params["tahapan"])
    rows = monitoring_rows(user, t)
    q = request.query_params.get("q", "").lower()
    if q:
        rows = [r for r in rows if q in r["pd"]["nama"].lower()]
    st = request.query_params.get("status", "")
    if st:
        rows = [r for r in rows if r["status"] == st]
    return render(request, "verif_list.html", {"t": t, "rows": rows, "q": q, "st": st})


def _slots(pd_id: int, tahapan_id: int) -> list[dict]:
    db = get_db()
    out = []
    for j in db.all("SELECT * FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1 ORDER BY urutan"):
        d = db.one("SELECT * FROM dokumen_perangkat_daerah WHERE pd_id = ? AND tahapan_id = ? AND jenis_dokumen_id = ?", [pd_id, tahapan_id, j["id"]])
        versions = []
        if d:
            versions = [dict(v) for v in db.all(
                "SELECT v.*, u.nama_lengkap AS pengunggah FROM versi_dokumen v LEFT JOIN users u ON u.id = v.diunggah_oleh "
                "WHERE v.dokumen_id = ? ORDER BY v.nomor_versi DESC", [d["id"]])]
        cur = versions[0] if versions else None
        out.append({"jenis": dict(j), "dok": dict(d) if d else None, "versions": versions, "cur": cur,
                    "pesan": loads(cur["pesan_baca"], {}) if cur else None})
    return out


@page()
def berkas_page(request: Request, user, form):
    t = _tahapan_by_kode(request.path_params["tahapan"])
    pd = get_or_404("SELECT * FROM perangkat_daerah WHERE id = ?", [request.path_params["pd_id"]])
    security.require_pd(user, pd["id"], t["tahun_id"])
    s = ensure_session(pd["id"], t["id"])
    slots = _slots(pd["id"], t["id"])
    lengkap = sum(1 for x in slots if x["cur"] and x["jenis"]["is_wajib"])
    wajib = sum(1 for x in slots if x["jenis"]["is_wajib"])
    pending = get_db().scalar("SELECT COUNT(*) FROM processing_jobs j JOIN versi_dokumen v ON v.id = j.ref_id JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id "
                              "WHERE j.tipe = 'ekstraksi_versi' AND j.status IN ('antri','proses') AND d.pd_id = ? AND d.tahapan_id = ?", [pd["id"], t["id"]])
    return render(request, "berkas.html", {"t": t, "pd": pd, "s": s, "slots": slots, "lengkap": lengkap, "wajib": wajib,
                                           "STATUS_LABEL_BACA": STATUS_LABEL, "pending": pending,
                                           "slot_opts": json.dumps([[x["jenis"]["kode"], x["jenis"]["nama"]] for x in slots]),
                                           "can_upload": security.has_role(user, "admin", "verifikator") and not s["terkunci"]})


@page(roles=["admin", "verifikator"])
def berkas_upload(request: Request, user, form):
    db = get_db()
    t = _tahapan_by_kode(request.path_params["tahapan"])
    pd = get_or_404("SELECT * FROM perangkat_daerah WHERE id = ?", [request.path_params["pd_id"]])
    security.require_pd(user, pd["id"], t["tahun_id"])
    s = ensure_session(pd["id"], t["id"])
    if s["terkunci"]:
        return _upload_resp(request, t, pd, False, "Hasil verifikasi terkunci; unggahan revisi tidak diizinkan.")
    if t["status"] == "ditutup" and not security.has_role(user, "admin"):
        return _upload_resp(request, t, pd, False, "Tahapan telah ditutup.")
    jenis = {j["kode"]: dict(j) for j in db.all("SELECT * FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1")}
    results = []
    revised = False
    # pasangan berkas -> slot: field "berkas_<KODE>" atau "berkas" + "slot" (unggah beberapa sekaligus)
    pairs = []
    for key, flist in request.state.files.items():
        if key.startswith("berkas_"):
            pairs += [(key[7:], f) for f in flist]
        elif key == "berkas":
            slots = form.getlist("slot")
            for i, f in enumerate(flist):
                pairs.append(((slots[i] if i < len(slots) else (slots[0] if slots else "")), f))
    if not pairs:
        return _upload_resp(request, t, pd, False, "Tidak ada berkas yang dipilih.")
    catatan = fget(form, "catatan") or None
    for kode, (fname, data) in pairs:
        j = jenis.get(kode)
        if not j:
            results.append(f"{fname}: slot berkas tidak valid.")
            continue
        allowed = set(x.strip().lower() for x in j["ekstensi"].split(",")) & storage.ALLOWED_EXT
        try:
            ext = storage.validate_upload(fname, data, allowed)
        except storage.FileRejected as e:
            results.append(f"{fname}: {e}")
            continue
        with db.transaction():
            d = db.one("SELECT * FROM dokumen_perangkat_daerah WHERE pd_id = ? AND tahapan_id = ? AND jenis_dokumen_id = ?", [pd["id"], t["id"], j["id"]])
            did = d["id"] if d else db.insert("dokumen_perangkat_daerah", {"pd_id": pd["id"], "tahapan_id": t["id"], "jenis_dokumen_id": j["id"], "created_at": now()})
            sha_dup = db.one("SELECT nomor_versi FROM versi_dokumen WHERE dokumen_id = ? AND sha256 = ?", [did, hashlib.sha256(data).hexdigest()])
            if sha_dup:
                results.append(f"{fname}: isi berkas identik dengan versi {sha_dup['nomor_versi']}; tidak disimpan ulang.")
                continue
            rel, sha = storage.store(data, ext, f"pd/{pd['id']}/{t['id']}")
            nv = (db.scalar("SELECT MAX(nomor_versi) FROM versi_dokumen WHERE dokumen_id = ?", [did]) or 0) + 1
            vid = db.insert("versi_dokumen", {"dokumen_id": did, "nomor_versi": nv, "nama_berkas": storage.safe_filename(fname), "path_berkas": rel,
                                              "ekstensi": ext, "ukuran": len(data), "sha256": sha, "catatan": catatan, "status_baca": "menunggu",
                                              "diunggah_oleh": user["id"], "diunggah_pada": now()})
            db.update("dokumen_perangkat_daerah", did, {"versi_terkini_id": vid, "updated_at": now()})
        if nv > 1:
            revised = True
        jobs.enqueue("ekstraksi_versi", vid, user["id"])
        security.log_activity(user["id"], "unggah_berkas", "versi_dokumen", vid, {"pd": pd["nama"], "tahapan": t["kode"], "jenis": kode, "versi": nv, "berkas": fname}, client_ip(request))
        results.append(f"{j['nama']}: versi {nv} tersimpan ({fname}).")
    if revised:
        on_revision_uploaded(pd["id"], t["id"])
    bad = [r for r in results if "tersimpan" not in r]
    return _upload_resp(request, t, pd, not bad, " | ".join(results))


def _upload_resp(request, t, pd, ok, msg):
    if wants_json(request):
        return JSONResponse({"ok": ok, "pesan": msg}, status_code=200 if ok else 400)
    return redirect(f"/verifikasi/{t['kode'].lower()}/{pd['id']}", msg, "ok" if ok else "warn")


def _versi(user, vid) -> dict:
    v = get_or_404("SELECT v.*, d.pd_id, d.tahapan_id, j.kode AS jenis_kode, j.nama AS jenis_nama, t.kode AS tahapan_kode, t.tahun_id, p.nama AS pd_nama "
                   "FROM versi_dokumen v JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id "
                   "JOIN tahapan_verifikasi t ON t.id = d.tahapan_id JOIN perangkat_daerah p ON p.id = d.pd_id WHERE v.id = ?", [vid])
    security.require_pd(user, v["pd_id"], v["tahun_id"])
    return v


@page()
def versi_download(request: Request, user, form):
    v = _versi(user, request.path_params["vid"])
    security.log_activity(user["id"], "unduh_berkas", "versi_dokumen", v["id"], None, client_ip(request))
    inline = request.query_params.get("inline") == "1" and v["ekstensi"] == "pdf"
    return file_response(storage.read(v["path_berkas"]), v["nama_berkas"], inline=inline)


def preview_data(path_rel: str, ext: str, records_fn) -> dict:
    if ext in ("xlsx", "xls"):
        from .extraction.excel import UnreadableWorkbook, preview

        try:
            return {"mode": "excel", "sheets": preview(storage.abspath(path_rel), ext)}
        except UnreadableWorkbook as e:
            return {"mode": "error", "error": str(e)}
    if ext == "pdf":
        return {"mode": "pdf", "records": records_fn()}
    return {"mode": "docx", "records": records_fn()}


@page()
def versi_preview(request: Request, user, form):
    v = _versi(user, request.path_params["vid"])
    pv = preview_data(v["path_berkas"], v["ekstensi"], lambda: rows_for_version(v["id"], False)[:3000])
    if request.query_params.get("partial") == "1":
        return render(request, "_preview.html", {"pv": pv, "v": v, "pdf_url": f"/versi/{v['id']}/unduh?inline=1"})
    return render(request, "preview.html", {"pv": pv, "v": v, "pdf_url": f"/versi/{v['id']}/unduh?inline=1"})


@page()
def versi_extraction(request: Request, user, form):
    v = _versi(user, request.path_params["vid"])
    rows = rows_for_version(v["id"], structured_only=request.query_params.get("semua") != "1")
    q = request.query_params.get("q", "").lower()
    if q:
        rows = [r for r in rows if q in (r.get("teks_sumber") or "").lower() or q in (r.get("kode") or "")]
    return render(request, "ekstraksi.html", {"v": v, "pg": paginate(rows, request, 50), "fields_of": _field_names(rows), "q": q,
                                              "pesan": loads(v["pesan_baca"], {}) or {}, "STATUS_LABEL_BACA": STATUS_LABEL,
                                              "VALUE_STATUS": V.STATUS_LABEL, "semua": request.query_params.get("semua") == "1"})


@page(roles=["admin", "verifikator"])
def extraction_correct(request: Request, user, form):
    db = get_db()
    e = get_or_404("SELECT * FROM extracted_data WHERE id = ?", [request.path_params["eid"]])
    if e["versi_id"]:
        _versi(user, e["versi_id"])
    else:
        security.require_role(user, "admin")
    fields = loads(e["fields"], {}) or {}
    before = json.loads(json.dumps(fields))
    changes = {}
    for k in list(fields.keys()):
        raw = form.get(f"f_{k}")
        if raw is None:
            continue
        raw = raw.strip()
        old = fields[k]
        if raw == (V.display(old) if old.get("s") not in (V.KOSONG,) else ""):
            continue
        val, st = V.classify(raw)
        fields[k] = {**old, "v": val, "s": st, "r": raw, "koreksi": True}
        changes[k] = {"dari": V.display(old), "ke": raw}
    upd = {"fields": dumps(fields), "dikoreksi_oleh": user["id"], "dikoreksi_pada": now()}
    for col in ("kode", "uraian", "indikator", "satuan"):
        if col in changes:
            nv = fields[col]["v"]
            upd[col] = (V.norm_kode(nv) or None) if col == "kode" else (V.norm_text(nv) or None)
    if changes:
        db.update("extracted_data", e["id"], upd)
        security.log_activity(user["id"], "koreksi_ekstraksi", "extracted_data", e["id"], {"perubahan": changes, "sebelum": {k: before[k] for k in changes}}, client_ip(request))
    return redirect(f"/versi/{e['versi_id']}/data" if e["versi_id"] else f"/acuan/{e['acuan_id']}",
                    f"{len(changes)} nilai dikoreksi." if changes else "Tidak ada perubahan.")


@page()
def versi_compare(request: Request, user, form):
    v = _versi(user, request.path_params["vid"])
    db = get_db()
    others = db.all("SELECT id, nomor_versi, nama_berkas, diunggah_pada FROM versi_dokumen WHERE dokumen_id = ? AND id <> ? ORDER BY nomor_versi DESC",
                    [v["dokumen_id"], v["id"]])
    # pembanding antartahapan: versi terkini jenis yang sama pada tahapan sebelumnya
    prev_stage = db.one(
        "SELECT v.id, v.nomor_versi, v.nama_berkas, t.nama AS tahapan_nama FROM tahapan_verifikasi t "
        "JOIN dokumen_perangkat_daerah d ON d.tahapan_id = t.id JOIN versi_dokumen v ON v.id = d.versi_terkini_id "
        "JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id "
        "WHERE d.pd_id = ? AND j.kode = ? AND t.tahun_id = ? AND t.urutan < (SELECT urutan FROM tahapan_verifikasi WHERE id = ?) ORDER BY t.urutan DESC",
        [v["pd_id"], v["jenis_kode"], v["tahun_id"], v["tahapan_id"]])
    try:
        other_id = int(request.query_params.get("dengan") or 0)
    except ValueError:
        other_id = 0
    if not other_id and others:
        other_id = others[0]["id"]
    res, other = None, None
    if other_id:
        other = _versi(user, other_id)
        if other["jenis_kode"] != v["jenis_kode"]:
            raise NotFound("Versi pembanding harus berjenis sama.")
        old_rows, new_rows = rows_for_version(other["id"]), rows_for_version(v["id"])
        if old_rows or new_rows:
            res = {"mode": "tabel", **diff_rows(old_rows, new_rows)}
        else:
            res = {"mode": "narasi", **diff_narasi(rows_for_version(other["id"], False), rows_for_version(v["id"], False))}
    return render(request, "diff.html", {"v": v, "other": other, "others": others, "prev_stage": prev_stage, "res": res})


routes = [
    Route("/acuan", acuan_list),
    Route("/acuan/unggah", acuan_upload, methods=["POST"]),
    Route("/acuan/{aid:int}", acuan_detail, methods=["GET", "POST"]),
    Route("/acuan/{aid:int}/proses-ulang", acuan_reprocess, methods=["POST"]),
    Route("/acuan/{aid:int}/unduh", acuan_download),
    Route("/acuan/{aid:int}/preview", acuan_preview),
    Route("/verifikasi/{tahapan}", verif_list),
    Route("/verifikasi/{tahapan}/{pd_id:int}", berkas_page),
    Route("/verifikasi/{tahapan}/{pd_id:int}/unggah", berkas_upload, methods=["POST"]),
    Route("/versi/{vid:int}/unduh", versi_download),
    Route("/versi/{vid:int}/preview", versi_preview),
    Route("/versi/{vid:int}/data", versi_extraction),
    Route("/versi/{vid:int}/banding", versi_compare),
    Route("/ekstraksi/{eid:int}/koreksi", extraction_correct, methods=["POST"]),
]
