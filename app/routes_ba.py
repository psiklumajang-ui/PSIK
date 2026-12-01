"""Rute Berita Acara: buat dari hasil tervalidasi, edit redaksional (versi), ajukan, setujui & kunci, ekspor."""
from __future__ import annotations

import re

from starlette.requests import Request
from starlette.routing import Route

from . import berita_acara as BA
from . import security
from .db import dumps, get_db, loads, now
from .web import fget, file_response, get_or_404, page, paginate, redirect, render, client_ip


def _ba(user, bid) -> tuple[dict, dict, dict]:
    b = get_or_404("SELECT * FROM berita_acara WHERE id = ?", [bid])
    s = get_or_404("SELECT s.*, t.tahun_id, p.nama AS pd_nama, t.nama AS tahapan_nama FROM verification_sessions s "
                   "JOIN tahapan_verifikasi t ON t.id = s.tahapan_id JOIN perangkat_daerah p ON p.id = s.pd_id WHERE s.id = ?", [b["session_id"]])
    security.require_pd(user, s["pd_id"], s["tahun_id"])
    v = get_db().one("SELECT * FROM berita_acara_versions WHERE ba_id = ? AND nomor_versi = ?", [b["id"], b["versi_terkini"]])
    content = loads(v["konten"], {}) if v else {}
    return b, s, content


@page()
def ba_list(request: Request, user, form):
    db = get_db()
    ids = security.assigned_pd_ids(user)
    rows = db.all("SELECT b.*, p.nama AS pd_nama, t.nama AS tahapan_nama, s.pd_id, u.nama_lengkap AS pembuat FROM berita_acara b "
                  "JOIN verification_sessions s ON s.id = b.session_id JOIN perangkat_daerah p ON p.id = s.pd_id "
                  "JOIN tahapan_verifikasi t ON t.id = s.tahapan_id LEFT JOIN users u ON u.id = b.dibuat_oleh ORDER BY b.updated_at DESC, b.id DESC")
    rows = [r for r in rows if ids is None or r["pd_id"] in ids]
    st = request.query_params.get("status")
    if st:
        rows = [r for r in rows if r["status"] == st]
    return render(request, "ba_list.html", {"pg": paginate(rows, request), "st": st})


@page(roles=["admin", "verifikator"])
def ba_create(request: Request, user, form):
    db = get_db()
    s = get_or_404("SELECT s.*, t.tahun_id FROM verification_sessions s JOIN tahapan_verifikasi t ON t.id = s.tahapan_id WHERE s.id = ?",
                   [request.path_params["sid"]])
    security.require_pd(user, s["pd_id"], s["tahun_id"])
    existing = db.one("SELECT * FROM berita_acara WHERE session_id = ? AND status <> 'disetujui' ORDER BY id DESC", [s["id"]])
    if existing:
        return redirect(f"/ba/{existing['id']}", "Draft Berita Acara untuk sesi ini sudah ada.", "warn")
    try:
        content = BA.build_content(s["id"])
    except BA.BANotAllowed as e:
        security.log_activity(user["id"], "ba_ditolak", "verification_sessions", s["id"], {"alasan": str(e)}, client_ip(request))
        return redirect(f"/sesi/{s['id']}", str(e), "err")
    tpl = db.one("SELECT id FROM document_templates WHERE jenis = 'berita_acara' AND is_active = 1 ORDER BY id LIMIT 1")
    with db.transaction():
        bid = db.insert("berita_acara", {"session_id": s["id"], "status": "draft", "versi_terkini": 1, "template_id": tpl["id"] if tpl else None,
                                         "dibuat_oleh": user["id"], "created_at": now(), "updated_at": now()})
        db.insert("berita_acara_versions", {"ba_id": bid, "nomor_versi": 1, "konten": dumps(content), "catatan": "Dibuat otomatis dari hasil pemeriksaan tervalidasi",
                                            "dibuat_oleh": user["id"], "created_at": now()})
    security.log_activity(user["id"], "buat_ba", "berita_acara", bid, {"session": s["id"], "temuan": len(content["matriks"])}, client_ip(request))
    return redirect(f"/ba/{bid}", "Draft Berita Acara dibuat. Lengkapi nomor, kesimpulan, dan penandatangan.")


@page()
def ba_edit(request: Request, user, form):
    db = get_db()
    b, s, c = _ba(user, request.path_params["bid"])
    if request.method == "POST":
        security.require_role(user, "admin", "verifikator")
        if b["terkunci"]:
            return redirect(f"/ba/{b['id']}", "Berita Acara telah disetujui dan dikunci.", "err")
        new = dict(c)
        for k in ("nomor", "tanggal", "waktu", "tempat", "ringkasan_teks", "kesimpulan", "ketentuan_tindak_lanjut", "batas_waktu", "penutup",
                  "pembuka_template", "dasar_pengantar", "kop_alamat"):
            if form.get(k) is not None:
                new[k] = fget(form, k)
        new["dasar"] = [x.strip() for x in (form.get("dasar") or "").splitlines() if x.strip()]
        new["lampiran"] = bool(form.get("lampiran"))
        signs = []
        for i in range(8):
            nama, pihak = fget(form, f"ttd_nama_{i}"), fget(form, f"ttd_pihak_{i}")
            if nama or pihak:
                signs.append({"pihak": pihak, "nama": nama, "nip": fget(form, f"ttd_nip_{i}"), "jabatan": fget(form, f"ttd_jabatan_{i}")})
        new["penandatangan"] = signs
        for m in new.get("matriks", []):
            for fld in ("uraian", "rekomendasi"):
                val = form.get(f"m_{m['no']}_{fld}")
                if val is not None:
                    m[fld] = val.strip()
        errs = []
        if new.get("tanggal") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", new["tanggal"]):
            errs.append("Format tanggal tidak valid.")
        if new.get("batas_waktu") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", new["batas_waktu"]):
            errs.append("Format batas waktu tidak valid.")
        if new.get("nomor") and db.one("SELECT b.id FROM berita_acara b JOIN berita_acara_versions v ON v.ba_id = b.id AND v.nomor_versi = b.versi_terkini "
                                       "WHERE b.id <> ? AND b.nomor = ?", [b["id"], new["nomor"]]):
            errs.append("Nomor Berita Acara sudah digunakan.")
        if errs:
            return redirect(f"/ba/{b['id']}", " ".join(errs), "err")
        if fget(form, "segarkan") == "1":
            try:
                fresh = BA.build_content(s["id"])
                for k in ("matriks", "ringkasan", "kelengkapan", "kelengkapan_ringkas", "belum_diverifikasi", "dasar", "tim"):
                    new[k] = fresh[k]
                new["ringkasan_teks"] = BA.default_summary(new)
            except BA.BANotAllowed as e:
                return redirect(f"/ba/{b['id']}", str(e), "err")
        nv = b["versi_terkini"] + 1
        with db.transaction():
            db.insert("berita_acara_versions", {"ba_id": b["id"], "nomor_versi": nv, "konten": dumps(new), "catatan": fget(form, "catatan_versi") or "Edit redaksional",
                                                "dibuat_oleh": user["id"], "created_at": now()})
            db.update("berita_acara", b["id"], {"versi_terkini": nv, "nomor": new.get("nomor") or None, "status": "draft" if b["status"] == "diajukan" else b["status"], "updated_at": now()})
        security.log_activity(user["id"], "ubah_ba", "berita_acara", b["id"], {"versi": nv}, client_ip(request))
        return redirect(f"/ba/{b['id']}", f"Berita Acara tersimpan sebagai versi {nv}.")
    versions = db.all("SELECT v.nomor_versi, v.catatan, v.created_at, u.nama_lengkap FROM berita_acara_versions v LEFT JOIN users u ON u.id = v.dibuat_oleh "
                      "WHERE v.ba_id = ? ORDER BY v.nomor_versi DESC", [b["id"]])
    return render(request, "ba_edit.html", {"b": b, "s": s, "c": c, "versions": versions, "vars": BA.render_vars(c), "fill": BA.fill,
                                            "batas": BA.batas_teks(c), "can_edit": security.has_role(user, "admin", "verifikator") and not b["terkunci"]})


@page(roles=["admin", "verifikator"])
def ba_submit(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    if b["terkunci"]:
        return redirect(f"/ba/{b['id']}", "Berita Acara sudah terkunci.", "err")
    errs = []
    if not c.get("nomor"):
        errs.append("Nomor Berita Acara belum diisi.")
    if not c.get("kesimpulan"):
        errs.append("Kesimpulan wajib ditetapkan oleh verifikator.")
    if not c.get("penandatangan"):
        errs.append("Penandatangan belum diatur.")
    if errs:
        return redirect(f"/ba/{b['id']}", " ".join(errs), "err")
    get_db().update("berita_acara", b["id"], {"status": "diajukan", "updated_at": now()})
    security.log_activity(user["id"], "ajukan_ba", "berita_acara", b["id"], None, client_ip(request))
    return redirect(f"/ba/{b['id']}", "Berita Acara diajukan untuk persetujuan Supervisor.")


@page(roles=["supervisor"])
def ba_approve(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    if b["status"] != "diajukan":
        return redirect(f"/ba/{b['id']}", "Hanya Berita Acara berstatus diajukan yang dapat disetujui.", "err")
    get_db().update("berita_acara", b["id"], {"status": "disetujui", "terkunci": 1, "disetujui_oleh": user["id"], "disetujui_pada": now(), "updated_at": now()})
    security.log_activity(user["id"], "setujui_ba", "berita_acara", b["id"], {"versi": b["versi_terkini"]}, client_ip(request))
    return redirect(f"/ba/{b['id']}", "Berita Acara disetujui dan dikunci.")


@page(roles=["supervisor"])
def ba_unlock(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    alasan = fget(form, "alasan")
    if not alasan:
        return redirect(f"/ba/{b['id']}", "Alasan pembukaan kunci wajib diisi.", "err")
    if not b["terkunci"]:
        return redirect(f"/ba/{b['id']}", "Berita Acara tidak terkunci.", "warn")
    get_db().update("berita_acara", b["id"], {"status": "draft", "terkunci": 0, "updated_at": now()})
    security.log_activity(user["id"], "buka_kunci_ba", "berita_acara", b["id"], {"alasan": alasan}, client_ip(request))
    return redirect(f"/ba/{b['id']}", "Kunci Berita Acara dibuka untuk revisi.")


def _version_content(b, request):
    vn = request.query_params.get("versi")
    if vn and vn.isdigit():
        v = get_db().one("SELECT konten FROM berita_acara_versions WHERE ba_id = ? AND nomor_versi = ?", [b["id"], int(vn)])
        if v:
            return loads(v["konten"], {})
    return None


def _fname(c, ext):
    base = re.sub(r"[^\w]+", "_", f"BA_{c.get('pd_nama', '')}_{c.get('tahapan', '')}").strip("_")[:120]
    return f"{base}.{ext}"


@page()
def ba_docx(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    c = _version_content(b, request) or c
    security.log_activity(user["id"], "ekspor_ba_docx", "berita_acara", b["id"], None, client_ip(request))
    return file_response(BA.to_docx(c), _fname(c, "docx"))


@page()
def ba_pdf(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    c = _version_content(b, request) or c
    security.log_activity(user["id"], "ekspor_ba_pdf", "berita_acara", b["id"], None, client_ip(request))
    return file_response(BA.to_pdf(c), _fname(c, "pdf"), inline=request.query_params.get("inline") == "1")


@page()
def ba_print(request: Request, user, form):
    b, s, c = _ba(user, request.path_params["bid"])
    c = _version_content(b, request) or c
    return render(request, "ba_print.html", {"b": b, "c": c, "vars": BA.render_vars(c), "fill": BA.fill, "batas": BA.batas_teks(c)})


routes = [
    Route("/ba", ba_list),
    Route("/sesi/{sid:int}/ba", ba_create, methods=["POST"]),
    Route("/ba/{bid:int}", ba_edit, methods=["GET", "POST"]),
    Route("/ba/{bid:int}/ajukan", ba_submit, methods=["POST"]),
    Route("/ba/{bid:int}/setujui", ba_approve, methods=["POST"]),
    Route("/ba/{bid:int}/buka", ba_unlock, methods=["POST"]),
    Route("/ba/{bid:int}/docx", ba_docx),
    Route("/ba/{bid:int}/pdf", ba_pdf),
    Route("/ba/{bid:int}/cetak", ba_print),
]
