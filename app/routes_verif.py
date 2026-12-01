"""Rute: workspace pemeriksaan, pekerjaan latar, temuan & validasi, persandingan, hasil, tindak lanjut, finalisasi."""
from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import jobs, security
from .db import dumps, get_db, loads, now
from .verification import engine as E
from .verification.context import Context
from .verification.rules import STATUS_HASIL, PERLU_KLARIFIKASI, SESUAI, TIDAK_SESUAI, comparison_table
from .web import NotFound, fget, get_or_404, page, paginate, redirect, render, client_ip, wants_json


def _session(user, sid, need_write=False) -> dict:
    s = get_or_404("SELECT s.*, p.nama AS pd_nama, t.nama AS tahapan_nama, t.kode AS tahapan_kode, t.tahun_id, t.urutan, y.tahun "
                   "FROM verification_sessions s JOIN perangkat_daerah p ON p.id = s.pd_id JOIN tahapan_verifikasi t ON t.id = s.tahapan_id "
                   "JOIN tahun_perencanaan y ON y.id = t.tahun_id WHERE s.id = ?", [sid])
    security.require_pd(user, s["pd_id"], s["tahun_id"])
    if need_write:
        security.require_role(user, "admin", "verifikator")
    return s


def _findings(session_id: int, q) -> list[dict]:
    sql = ("SELECT f.*, r.kode AS rule_kode, r.kategori_kode, k.nama AS kategori_nama, u.nama_lengkap AS validator "
           "FROM findings f LEFT JOIN verification_rules r ON r.id = f.rule_id LEFT JOIN kategori_temuan k ON k.kode = r.kategori_kode "
           "LEFT JOIN users u ON u.id = f.divalidasi_oleh WHERE f.session_id = ?")
    params: list = [session_id]
    if not q.get("tampil_kedaluwarsa"):
        sql += " AND f.status_validasi <> 'kedaluwarsa'"
    for key, col in (("berkas", "f.jenis_kode"), ("kategori", "r.kategori_kode"), ("keparahan", "f.keparahan"), ("status", "f.status_hasil"),
                     ("tl", "f.status_tindak_lanjut"), ("validasi", "f.status_validasi"), ("sumber", "f.sumber"), ("grup", "f.grup")):
        if q.get(key):
            sql += f" AND {col} = ?"
            params.append(q[key])
    sql += " ORDER BY CASE f.status_validasi WHEN 'draft' THEN 0 ELSE 1 END, CASE f.keparahan WHEN 'kritis' THEN 0 WHEN 'mayor' THEN 1 ELSE 2 END, f.id"
    return [dict(r) for r in get_db().all(sql, params)]


@page()
def workspace(request: Request, user, form):
    db = get_db()
    s = _session(user, request.path_params["sid"])
    q = dict(request.query_params)
    slots = []
    for j in db.all("SELECT * FROM jenis_dokumen WHERE kategori = 'pd' AND is_active = 1 ORDER BY urutan"):
        v = db.one("SELECT v.* FROM dokumen_perangkat_daerah d JOIN versi_dokumen v ON v.id = d.versi_terkini_id "
                   "WHERE d.pd_id = ? AND d.tahapan_id = ? AND d.jenis_dokumen_id = ?", [s["pd_id"], s["tahapan_id"], j["id"]])
        n = db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND jenis_kode = ? AND status_validasi NOT IN ('kedaluwarsa','ditolak')",
                      [s["id"], j["kode"]])
        slots.append({"jenis": dict(j), "v": dict(v) if v else None, "n": n})
    results = E.latest_results(s["id"])
    groups: dict[str, dict] = {}
    for r in results:
        g = groups.setdefault(r["grup"], {"grup": r["grup"], "n": 0, "bad": 0, "status": {}})
        g["n"] += 1
        g["status"][r["status"]] = g["status"].get(r["status"], 0) + 1
        if r["status"] in (TIDAK_SESUAI, PERLU_KLARIFIKASI):
            g["bad"] += 1
    fs = _findings(s["id"], q)
    sel = None
    if q.get("temuan"):
        sel = db.one("SELECT f.*, r.kode AS rule_kode FROM findings f LEFT JOIN verification_rules r ON r.id = f.rule_id WHERE f.id = ? AND f.session_id = ?",
                     [int(q["temuan"]), s["id"]])
        if sel:
            sel = dict(sel)
            sel["evidence"] = [dict(e) for e in db.all("SELECT * FROM finding_evidence WHERE finding_id = ? ORDER BY id", [sel["id"]])]
            sel["history"] = [dict(h) for h in db.all("SELECT h.*, u.nama_lengkap FROM finding_responses h LEFT JOIN users u ON u.id = h.user_id WHERE finding_id = ? ORDER BY h.id DESC", [sel["id"]])]
            sel["tl"] = [dict(h) for h in db.all("SELECT h.*, u.nama_lengkap FROM tindak_lanjut h LEFT JOIN users u ON u.id = h.user_id WHERE finding_id = ? ORDER BY h.id DESC", [sel["id"]])]
            if sel["diteruskan_dari"]:
                sel["asal"] = db.one("SELECT kode, tahapan_id FROM findings WHERE id = ?", [sel["diteruskan_dari"]])
    # panel tengah
    center_doc = q.get("doc") or (sel["jenis_kode"] if sel and sel.get("jenis_kode") else None)
    center_v = next((x["v"] for x in slots if x["jenis"]["kode"] == center_doc and x["v"]), None)
    acuan_used = (loads(s["acuan_terpakai"], {}) or {}).get("terpakai", [])
    acuan_opts = {}
    for j in db.all("SELECT kode, nama FROM jenis_dokumen WHERE kategori = 'acuan' AND is_active = 1 ORDER BY urutan"):
        acuan_opts[j["kode"]] = {"nama": j["nama"], "docs": [dict(a) for a in db.all(
            "SELECT id, nama, versi, status_keberlakuan, status_baca FROM dokumen_acuan WHERE jenis_kode = ? AND (pd_id = ? OR pd_id IS NULL) ORDER BY versi DESC",
            [j["kode"], s["pd_id"]])]}
    pilihan = (loads(s["acuan_terpakai"], {}) or {}).get("pilihan", {})
    job = db.one("SELECT * FROM processing_jobs WHERE tipe = 'pemeriksaan' AND ref_id = ? ORDER BY id DESC", [s["id"]])
    counts = {
        "draft": db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi = 'draft'", [s["id"]]),
        "valid": db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi IN ('dikonfirmasi','dikoreksi')", [s["id"]]),
        "tolak": db.scalar("SELECT COUNT(*) FROM findings WHERE session_id = ? AND status_validasi = 'ditolak'", [s["id"]]),
    }
    ba = db.one("SELECT * FROM berita_acara WHERE session_id = ? ORDER BY id DESC", [s["id"]])
    can_write = security.has_role(user, "admin", "verifikator") and not s["terkunci"]

    def qurl(**kw):
        from urllib.parse import urlencode

        d = {k: v for k, v in q.items() if k not in ("job",)}
        for k, v in kw.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        return "?" + urlencode(d)

    job_done = None
    if q.get("job", "").isdigit():
        job_done = db.one("SELECT * FROM processing_jobs WHERE id = ?", [int(q["job"])])
    return render(request, "workspace.html", {"qurl": qurl, "job_done": job_done,
        "s": s, "slots": slots, "groups": list(groups.values()), "results": results, "fs": fs, "sel": sel, "q": q,
        "center_doc": center_doc, "center_v": center_v, "acuan_used": acuan_used, "acuan_opts": acuan_opts, "pilihan": pilihan,
        "job": dict(job) if job else None, "counts": counts, "ba": ba, "can_write": can_write,
        "kategori": db.all("SELECT kode, nama FROM kategori_temuan WHERE is_active = 1 ORDER BY nama"),
        "STATUS_HASIL": STATUS_HASIL, "TL": E.TL_STATUSES, "VALIDASI": E.VALIDASI_LABEL,
        "grup_rules": [r for r in results if not q.get("grup") or r["grup"] == q.get("grup")]})


@page(roles=["admin", "verifikator"])
def run_check(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    if s["terkunci"]:
        return _resp(request, s, False, "Hasil verifikasi terkunci.")
    db = get_db()
    pending = db.one("SELECT id FROM processing_jobs WHERE tipe = 'pemeriksaan' AND ref_id = ? AND status IN ('antri','proses')", [s["id"]])
    if pending:
        return _resp(request, s, True, "Pemeriksaan sedang berjalan.", pending["id"])
    waiting = db.scalar("SELECT COUNT(*) FROM processing_jobs j JOIN versi_dokumen v ON v.id = j.ref_id JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id "
                        "WHERE j.tipe = 'ekstraksi_versi' AND j.status IN ('antri','proses') AND d.pd_id = ? AND d.tahapan_id = ?", [s["pd_id"], s["tahapan_id"]])
    grup = [g for g in form.getlist("grup") if g] if form else []
    jid = jobs.enqueue("pemeriksaan", s["id"], user["id"], {"grup": grup or None})
    security.log_activity(user["id"], "antri_pemeriksaan", "verification_sessions", s["id"], {"grup": grup}, client_ip(request))
    msg = "Pemeriksaan otomatis dijadwalkan." + (f" Catatan: {waiting} berkas masih dibaca; hasil akan memakai data yang sudah tersedia." if waiting else "")
    return _resp(request, s, True, msg, jid)


def _resp(request, s, ok, msg, job_id=None):
    if wants_json(request):
        return JSONResponse({"ok": ok, "pesan": msg, "job_id": job_id}, status_code=200 if ok else 400)
    return redirect(f"/sesi/{s['id']}", msg, "ok" if ok else "err")


@page()
def job_status(request: Request, user, form):
    j = get_db().one("SELECT id, tipe, ref_id, status, progres, pesan, created_at, finished_at FROM processing_jobs WHERE id = ?", [request.path_params["jid"]])
    if not j:
        return JSONResponse({"error": "tidak ditemukan"}, status_code=404)
    return JSONResponse(dict(j))


@page(roles=["admin", "verifikator"])
def save_draft(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    if s["terkunci"]:
        return redirect(f"/sesi/{s['id']}", "Sesi terkunci.", "err")
    get_db().update("verification_sessions", s["id"], {"catatan": fget(form, "catatan")[:10000], "updated_at": now()})
    security.log_activity(user["id"], "simpan_draft_pemeriksaan", "verification_sessions", s["id"], None, client_ip(request))
    return redirect(f"/sesi/{s['id']}", "Draft pemeriksaan tersimpan.")


@page(roles=["admin", "verifikator"])
def set_acuan(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    db = get_db()
    data = loads(s["acuan_terpakai"], {}) or {}
    pilihan = {}
    for k, v in form.items():
        if k.startswith("acuan_") and v:
            a = db.one("SELECT id, jenis_kode, pd_id FROM dokumen_acuan WHERE id = ?", [int(v)])
            if a and a["jenis_kode"] == k[6:] and (a["pd_id"] in (None, s["pd_id"])):
                pilihan[k[6:]] = a["id"]
    data["pilihan"] = pilihan
    db.update("verification_sessions", s["id"], {"acuan_terpakai": dumps(data), "updated_at": now()})
    security.log_activity(user["id"], "atur_acuan_sesi", "verification_sessions", s["id"], pilihan, client_ip(request))
    return redirect(f"/sesi/{s['id']}", "Pilihan dokumen acuan disimpan. Jalankan pemeriksaan ulang agar diterapkan.")


@page(roles=["admin", "verifikator"])
def finalize(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    ok, msg = E.finalize_check(s["id"], user["id"])
    return redirect(f"/sesi/{s['id']}", f"Pemeriksaan difinalisasi. Status: {msg}." if ok else msg, "ok" if ok else "err")


@page(roles=["supervisor", "admin"])
def approve(request: Request, user, form):
    s = _session(user, request.path_params["sid"])
    if not security.has_role(user, "supervisor"):
        return redirect(f"/sesi/{s['id']}", "Persetujuan finalisasi hanya oleh Supervisor.", "err")
    if s["status"] != E.S_SELESAI:
        return redirect(f"/sesi/{s['id']}", "Persetujuan finalisasi hanya untuk sesi berstatus Selesai Diverifikasi.", "err")
    get_db().update("verification_sessions", s["id"], {"status": E.S_FINAL, "terkunci": 1, "disetujui_oleh": user["id"], "disetujui_pada": now(), "updated_at": now()})
    security.log_activity(user["id"], "setujui_finalisasi", "verification_sessions", s["id"], None, client_ip(request))
    return redirect(f"/sesi/{s['id']}", "Finalisasi disetujui; hasil verifikasi dikunci.")


@page(roles=["supervisor", "admin"])
def lock_toggle(request: Request, user, form):
    s = _session(user, request.path_params["sid"])
    if not security.has_role(user, "supervisor"):
        return redirect(f"/sesi/{s['id']}", "Penguncian hanya oleh Supervisor.", "err")
    alasan = fget(form, "alasan")
    if not alasan:
        return redirect(f"/sesi/{s['id']}", "Alasan wajib diisi.", "err")
    upd = {"terkunci": 0 if s["terkunci"] else 1, "updated_at": now()}
    if s["terkunci"] and s["status"] == E.S_FINAL:
        upd["status"] = E.S_SELESAI
    get_db().update("verification_sessions", s["id"], upd)
    security.log_activity(user["id"], "buka_kunci_sesi" if s["terkunci"] else "kunci_sesi", "verification_sessions", s["id"], {"alasan": alasan}, client_ip(request))
    return redirect(f"/sesi/{s['id']}", "Kunci hasil verifikasi dibuka." if s["terkunci"] else "Hasil verifikasi dikunci.")


# ------------------------------------------------------------------ temuan
def _finding(user, fid, write=True) -> tuple[dict, dict]:
    f = get_or_404("SELECT * FROM findings WHERE id = ?", [fid])
    s = _session(user, f["session_id"], write)
    if write and s["terkunci"]:
        raise security.AccessDenied("Hasil verifikasi terkunci; temuan tidak dapat diubah.")
    return f, s


def _respond(f, user, aksi, catatan, before, after, ip):
    get_db().insert("finding_responses", {"finding_id": f["id"], "user_id": user["id"], "aksi": aksi, "catatan": catatan or None,
                                          "sebelum": dumps(before), "sesudah": dumps(after), "created_at": now()})
    security.log_activity(user["id"], f"temuan_{aksi}", "findings", f["id"], {"kode": f["kode"], "sebelum": before, "sesudah": after, "catatan": catatan}, ip)


def apply_action(user, f: dict, aksi: str, form, ip) -> str | None:
    """Mengembalikan pesan galat atau None bila berhasil."""
    db = get_db()
    cat = fget(form, "catatan")
    keys = ("status_hasil", "status_validasi", "status_tindak_lanjut", "uraian", "rekomendasi", "keparahan", "nilai_berkas", "nilai_acuan", "selisih")
    before = {k: f[k] for k in keys}
    upd: dict = {}
    if aksi == "konfirmasi":
        upd = {"status_validasi": "dikonfirmasi"}
    elif aksi == "tolak":
        if not cat:
            return "Alasan penolakan wajib diisi."
        upd = {"status_validasi": "ditolak"}
    elif aksi == "tandai_sesuai":
        upd = {"status_validasi": "dikoreksi", "status_hasil": SESUAI}
    elif aksi == "minta_klarifikasi":
        upd = {"status_validasi": "dikonfirmasi", "status_hasil": PERLU_KLARIFIKASI}
    elif aksi == "koreksi":
        st, kp = fget(form, "status_hasil"), fget(form, "keparahan")
        if st not in STATUS_HASIL or kp not in ("kritis", "mayor", "minor"):
            return "Status atau tingkat keparahan tidak valid."
        if not fget(form, "uraian"):
            return "Uraian temuan wajib diisi."
        upd = {"status_validasi": "dikoreksi", "status_hasil": st, "keparahan": kp, "uraian": fget(form, "uraian"),
               "rekomendasi": fget(form, "rekomendasi") or None, "nilai_berkas": fget(form, "nilai_berkas") or None,
               "nilai_acuan": fget(form, "nilai_acuan") or None, "selisih": fget(form, "selisih") or None}
    elif aksi == "tindak_lanjut":
        tl = fget(form, "status_tindak_lanjut")
        if tl not in E.TL_STATUSES:
            return "Status tindak lanjut tidak valid."
        if f["status_validasi"] not in ("dikonfirmasi", "dikoreksi"):
            return "Tindak lanjut hanya untuk temuan yang telah dikonfirmasi."
        if tl == E.TL_JUSTIFIKASI and not cat:
            return "Justifikasi wajib diisi."
        upd = {"status_tindak_lanjut": tl}
        db.insert("tindak_lanjut", {"finding_id": f["id"], "status": tl, "catatan": cat or None, "user_id": user["id"], "otomatis": 0, "created_at": now()})
    else:
        return "Aksi tidak dikenal."
    if aksi != "tindak_lanjut":
        upd.update({"divalidasi_oleh": user["id"], "divalidasi_pada": now()})
        if cat:
            upd["catatan_verifikator"] = cat
    upd["updated_at"] = now()
    db.update("findings", f["id"], upd)
    _respond(f, user, aksi, cat, before, {k: upd[k] for k in upd if k in keys}, ip)
    return None


@page(roles=["admin", "verifikator"])
def finding_action(request: Request, user, form):
    f, s = _finding(user, request.path_params["fid"])
    err = apply_action(user, f, request.path_params["aksi"], form, client_ip(request))
    nxt = fget(form, "next") or f"/sesi/{s['id']}?temuan={f['id']}"
    if not nxt.startswith("/"):
        nxt = f"/sesi/{s['id']}"
    return redirect(nxt, err or "Temuan diperbarui.", "err" if err else "ok")


@page(roles=["admin", "verifikator"])
def finding_bulk(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    if s["terkunci"]:
        return redirect(f"/sesi/{s['id']}", "Sesi terkunci.", "err")
    aksi = fget(form, "aksi")
    if aksi not in ("konfirmasi", "tolak"):
        return redirect(f"/sesi/{s['id']}", "Aksi massal tidak valid.", "err")
    ids = [int(x) for x in form.getlist("ids") if str(x).isdigit()]
    n, errs = 0, []
    for fid in ids:
        f = get_db().one("SELECT * FROM findings WHERE id = ? AND session_id = ?", [fid, s["id"]])
        if not f:
            continue
        e = apply_action(user, dict(f), aksi, form, client_ip(request))
        if e:
            errs.append(e)
        else:
            n += 1
    return redirect(fget(form, "next") or f"/sesi/{s['id']}", f"{n} temuan diproses." + (f" {errs[0]}" if errs else ""), "warn" if errs else "ok")


@page(roles=["admin", "verifikator"])
def finding_add(request: Request, user, form):
    s = _session(user, request.path_params["sid"], True)
    if s["terkunci"]:
        return redirect(f"/sesi/{s['id']}", "Sesi terkunci.", "err")
    st, kp = fget(form, "status_hasil"), fget(form, "keparahan")
    if st not in STATUS_HASIL or kp not in ("kritis", "mayor", "minor") or not fget(form, "uraian"):
        return redirect(f"/sesi/{s['id']}", "Lengkapi uraian, status, dan tingkat keparahan temuan manual.", "err")
    db = get_db()
    jenis = fget(form, "jenis_kode") or None
    v = None
    if jenis:
        v = db.one("SELECT v.id, v.nama_berkas, v.nomor_versi FROM dokumen_perangkat_daerah d JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id "
                   "JOIN versi_dokumen v ON v.id = d.versi_terkini_id WHERE d.pd_id = ? AND d.tahapan_id = ? AND j.kode = ?", [s["pd_id"], s["tahapan_id"], jenis])
    fid = db.insert("findings", {
        "kode": E._next_kode(s["id"]), "session_id": s["id"], "pd_id": s["pd_id"], "tahapan_id": s["tahapan_id"], "sumber": "manual",
        "jenis_pemeriksaan": fget(form, "jenis_pemeriksaan") or "Pemeriksaan manual", "grup": jenis or "UMUM", "jenis_kode": jenis,
        "versi_id": v["id"] if v else None, "nama_berkas": f"{v['nama_berkas']} (versi {v['nomor_versi']})" if v else None,
        "lokasi": fget(form, "lokasi") or None, "dokumen_acuan": fget(form, "dokumen_acuan") or None,
        "nilai_berkas": fget(form, "nilai_berkas") or None, "nilai_acuan": fget(form, "nilai_acuan") or None, "selisih": fget(form, "selisih") or None,
        "uraian": fget(form, "uraian"), "rekomendasi": fget(form, "rekomendasi") or None, "status_hasil": st, "keparahan": kp, "keyakinan": 1.0,
        "status_validasi": "dikonfirmasi", "status_tindak_lanjut": E.TL_BELUM, "catatan_verifikator": fget(form, "catatan") or None,
        "divalidasi_oleh": user["id"], "divalidasi_pada": now(), "dibuat_oleh": user["id"], "created_at": now()})
    if fget(form, "bukti"):
        db.insert("finding_evidence", {"finding_id": fid, "peran": "diperiksa", "nama_berkas": v["nama_berkas"] if v else None,
                                       "nomor_versi": v["nomor_versi"] if v else None, "teks": fget(form, "bukti")[:2000],
                                       "bagian": fget(form, "lokasi") or None})
    security.log_activity(user["id"], "tambah_temuan_manual", "findings", fid, {"uraian": fget(form, "uraian")[:200]}, client_ip(request))
    return redirect(f"/sesi/{s['id']}?temuan={fid}", "Temuan manual ditambahkan.")


# ------------------------------------------------------------------ persandingan
REL_TYPES = ("banding_acuan", "banding_antarberkas", "konsistensi_satuan", "total_antarberkas", "keberadaan_acuan",
             "keterakomodasian", "banding_teks_acuan", "indikator_di_narasi", "narasi_angka", "perubahan_antartahapan")


@page()
def persandingan(request: Request, user, form):
    db = get_db()
    s = _session(user, request.path_params["sid"])
    results = {r["rule_id"]: r for r in E.latest_results(s["id"])}
    rules = [dict(r) for r in db.all("SELECT * FROM verification_rules WHERE is_active = 1 AND tipe IN (%s) ORDER BY urutan" % ",".join("?" * len(REL_TYPES)), list(REL_TYPES))]
    names = {j["kode"]: j["nama"] for j in db.all("SELECT kode, nama FROM jenis_dokumen")}
    rels = {}
    for r in rules:
        p = loads(r["parameter"], {}) or {}
        a = p.get("dokumen")
        b = p.get("pembanding") or p.get("acuan") or p.get("narasi") or (a + "@SEBELUMNYA" if r["tipe"] == "perubahan_antartahapan" else None)
        if not a or not b:
            continue
        res = results.get(r["id"])
        rel = rels.setdefault((a, b), {"a": a, "b": b, "rules": [], "status": None})
        rel["rules"].append({**r, "res": res})
    order = [TIDAK_SESUAI, PERLU_KLARIFIKASI, "Belum Dapat Diverifikasi", SESUAI, "Tidak Relevan"]
    for rel in rels.values():
        sts = [x["res"]["status"] for x in rel["rules"] if x["res"]]
        rel["status"] = min(sts, key=order.index) if sts else None
    nodes_a = []
    for k in [x["a"] for x in rels.values()] + [x["b"] for x in rels.values()]:
        if k not in nodes_a:
            nodes_a.append(k)
    pd_kinds = {j["kode"] for j in db.all("SELECT kode FROM jenis_dokumen WHERE kategori = 'pd'")}
    left = [k for k in nodes_a if k in pd_kinds]
    right = [k for k in nodes_a if k not in pd_kinds]
    rows_n = max(len(left), len(right), 1)
    diag_h = rows_n * 52 + 30
    pos = {}
    for col_x, items in ((150, left), (610, right)):
        gap = (diag_h - 30) / max(len(items), 1)
        for i, k in enumerate(items):
            pos[k] = (col_x, round(15 + gap * (i + 0.5), 1))
    table = None
    rid = request.query_params.get("aturan")
    if rid:
        rule = next((r for r in rules if str(r["id"]) == rid), None)
        if rule:
            table = {"rule": rule, **comparison_table(Context(s["id"]), rule)}
    return render(request, "persandingan.html", {"s": s, "rels": list(rels.values()), "nodes": nodes_a, "names": names,
                                                 "table": table, "rules": rules, "pos": pos, "diag_h": diag_h, "pd_kinds": pd_kinds})


# ------------------------------------------------------------------ hasil & tindak lanjut
def _scoped_findings(user, q, confirmed: bool | None):
    db = get_db()
    sql = ("SELECT f.*, p.nama AS pd_nama, t.nama AS tahapan_nama, r.kategori_kode FROM findings f JOIN perangkat_daerah p ON p.id = f.pd_id "
           "JOIN tahapan_verifikasi t ON t.id = f.tahapan_id LEFT JOIN verification_rules r ON r.id = f.rule_id WHERE f.status_validasi <> 'kedaluwarsa'")
    params: list = []
    if confirmed is True:
        sql += " AND f.status_validasi IN ('dikonfirmasi','dikoreksi')"
    elif confirmed is False:
        sql += " AND f.status_validasi = 'draft'"
    ids = security.assigned_pd_ids(user)
    if ids is not None:
        sql += f" AND f.pd_id IN ({','.join(str(int(i)) for i in ids) or '0'})"
    for key, col in (("pd", "f.pd_id"), ("tahapan", "f.tahapan_id"), ("keparahan", "f.keparahan"), ("status", "f.status_hasil"),
                     ("tl", "f.status_tindak_lanjut"), ("sumber", "f.sumber"), ("berkas", "f.jenis_kode"), ("kategori", "r.kategori_kode")):
        if q.get(key):
            sql += f" AND {col} = ?"
            params.append(int(q[key]) if key in ("pd", "tahapan") and str(q[key]).isdigit() else q[key])
    if q.get("cari"):
        sql += " AND (LOWER(f.uraian) LIKE ? OR LOWER(f.kode) LIKE ?)"
        params += [f"%{q['cari'].lower()}%"] * 2
    sql += " ORDER BY f.updated_at DESC, f.id DESC"
    return db.all(sql, params)


def _filter_opts(user):
    db = get_db()
    ids = security.assigned_pd_ids(user)
    pds = [r for r in db.all("SELECT id, nama FROM perangkat_daerah WHERE is_active = 1 ORDER BY nama") if ids is None or r["id"] in ids]
    return {"pds": pds, "tahapan": db.all("SELECT id, nama FROM tahapan_verifikasi WHERE is_active = 1 ORDER BY tahun_id, urutan"),
            "jenis": db.all("SELECT kode, nama FROM jenis_dokumen WHERE kategori = 'pd' ORDER BY urutan"),
            "kategori": db.all("SELECT kode, nama FROM kategori_temuan ORDER BY nama"), "STATUS_HASIL": STATUS_HASIL, "TL": E.TL_STATUSES}


@page()
def hasil(request: Request, user, form):
    q = dict(request.query_params)
    tab = q.get("tab", "terkonfirmasi")
    rows = _scoped_findings(user, q, {"terkonfirmasi": True, "sistem": False}.get(tab))
    if q.get("ekspor") == "xlsx":
        return _export_findings(rows)
    return render(request, "hasil.html", {"pg": paginate(rows, request, 30), "q": q, "tab": tab, **_filter_opts(user)})


def _export_findings(rows):
    import io

    from openpyxl import Workbook

    from .web import file_response

    wb = Workbook()
    ws = wb.active
    ws.title = "Temuan"
    cols = ["kode", "pd_nama", "tahapan_nama", "jenis_pemeriksaan", "nama_berkas", "lokasi", "dokumen_acuan", "nilai_berkas", "nilai_acuan",
            "selisih", "uraian", "rekomendasi", "status_hasil", "keparahan", "keyakinan", "sumber", "status_validasi", "status_tindak_lanjut", "catatan_verifikator"]
    ws.append(cols)
    for r in rows:
        ws.append([r[c] for c in cols])
    buf = io.BytesIO()
    wb.save(buf)
    return file_response(buf.getvalue(), "hasil_pemeriksaan.xlsx")


@page()
def tindak_lanjut(request: Request, user, form):
    from .stats import active_year, monitoring_rows, tahapan_list

    q = dict(request.query_params)
    y = active_year()
    sessions = []
    if y:
        for t in tahapan_list(y["id"]):
            if q.get("tahapan") and str(t["id"]) != q["tahapan"]:
                continue
            for r in monitoring_rows(user, t):
                if r["session"]:
                    sessions.append({**r, "tahapan": t})
    if q.get("status"):
        sessions = [x for x in sessions if x["status"] == q["status"]]
    rows = [r for r in _scoped_findings(user, q, True) if r["status_hasil"] != SESUAI]
    if not q.get("tl"):
        rows = [r for r in rows if r["status_tindak_lanjut"] not in E.TL_TUNTAS]
    return render(request, "tindak_lanjut.html", {"sessions": sessions, "pg": paginate(rows, request, 30), "q": q,
                                                  "SESSION_STATUSES": E.SESSION_STATUSES, **_filter_opts(user)})


@page()
def open_session(request: Request, user, form):
    """/sesi/buka?pd=..&tahapan=.. -> pastikan sesi ada lalu arahkan ke workspace."""
    pd_id = int(request.query_params.get("pd", "0") or 0)
    t = get_or_404("SELECT * FROM tahapan_verifikasi WHERE id = ?", [int(request.query_params.get("tahapan", "0") or 0)])
    security.require_pd(user, pd_id, t["tahun_id"])
    get_or_404("SELECT id FROM perangkat_daerah WHERE id = ?", [pd_id])
    s = E.ensure_session(pd_id, t["id"])
    return redirect(f"/sesi/{s['id']}")


routes = [
    Route("/sesi/buka", open_session),
    Route("/sesi/{sid:int}", workspace),
    Route("/sesi/{sid:int}/jalankan", run_check, methods=["POST"]),
    Route("/sesi/{sid:int}/draft", save_draft, methods=["POST"]),
    Route("/sesi/{sid:int}/acuan", set_acuan, methods=["POST"]),
    Route("/sesi/{sid:int}/finalisasi", finalize, methods=["POST"]),
    Route("/sesi/{sid:int}/setujui", approve, methods=["POST"]),
    Route("/sesi/{sid:int}/kunci", lock_toggle, methods=["POST"]),
    Route("/sesi/{sid:int}/temuan", finding_add, methods=["POST"]),
    Route("/sesi/{sid:int}/temuan-massal", finding_bulk, methods=["POST"]),
    Route("/sesi/{sid:int}/persandingan", persandingan),
    Route("/temuan/{fid:int}/{aksi}", finding_action, methods=["POST"]),
    Route("/api/jobs/{jid:int}", job_status),
    Route("/hasil", hasil),
    Route("/tindak-lanjut", tindak_lanjut),
]
