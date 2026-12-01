"""Rute: autentikasi, dashboard, pengguna, pengaturan, log aktivitas, rekapitulasi & laporan."""
from __future__ import annotations

import io
import secrets
from urllib.parse import urlparse

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from . import config, security, stats, storage
from .db import get_db, now
from .web import NotFound, file_response, fget, get_or_404, page, paginate, redirect, render, client_ip


# ------------------------------------------------------------------ login
async def login(request: Request):
    nxt = request.query_params.get("next", "/")
    if request.method == "GET":
        sid = request.cookies.get(security.SESSION_COOKIE)
        if await run_in_threadpool(security.load_session, sid):
            return redirect("/")
        return render(request, "login.html", {"next": nxt})
    form = await request.form(max_fields=20)
    u, p = (form.get("username") or "").strip(), form.get("password") or ""
    nxt = form.get("next") or "/"
    if not u or not p:
        return render(request, "login.html", {"error": "Nama pengguna dan kata sandi wajib diisi.", "next": nxt, "username": u}, 400)
    user, err = await run_in_threadpool(security.authenticate, u, p, client_ip(request))
    if not user:
        return render(request, "login.html", {"error": err, "next": nxt, "username": u}, 401)
    sid = await run_in_threadpool(security.create_session, user["id"], client_ip(request), request.headers.get("user-agent"))
    target = nxt if nxt.startswith("/") and not nxt.startswith("//") and not urlparse(nxt).netloc else "/"
    resp = redirect(target)
    resp.set_cookie(security.SESSION_COOKIE, sid, httponly=True, samesite="lax", secure=config.settings.cookie_secure,
                    max_age=config.settings.session_hours * 3600, path="/")
    return resp


@page(allow_must_change=True)
def logout(request: Request, user, form):
    security.destroy_session(request.state.sid)
    security.log_activity(user["id"], "logout", "users", user["id"], None, client_ip(request))
    resp = redirect("/login", "Anda telah keluar.")
    resp.delete_cookie(security.SESSION_COOKIE, path="/")
    return resp


@page(allow_must_change=True)
def change_password(request: Request, user, form):
    if request.method == "GET":
        return render(request, "password.html", {})
    db = get_db()
    row = db.one("SELECT password_hash FROM users WHERE id = ?", [user["id"]])
    old, new, new2 = form.get("lama") or "", form.get("baru") or "", form.get("ulang") or ""
    errs = []
    if not security.verify_password(old, row["password_hash"]):
        errs.append("Kata sandi lama salah.")
    if new != new2:
        errs.append("Konfirmasi kata sandi baru tidak sama.")
    if new == old:
        errs.append("Kata sandi baru harus berbeda dari kata sandi lama.")
    errs += security.password_problems(new)
    if errs:
        return render(request, "password.html", {"errors": errs}, 400)
    db.update("users", user["id"], {"password_hash": security.hash_password(new), "must_change_password": 0, "updated_at": now()})
    security.destroy_user_sessions(user["id"], except_sid=request.state.sid)
    security.log_activity(user["id"], "ganti_kata_sandi", "users", user["id"], None, client_ip(request))
    return redirect("/", "Kata sandi berhasil diganti.")


# ------------------------------------------------------------------ dashboard
@page()
def dashboard(request: Request, user, form):
    try:
        tid = int(request.query_params.get("tahapan", "0")) or None
    except ValueError:
        tid = None
    d = stats.dashboard(user, tid)
    return render(request, "dashboard.html", d)


# ------------------------------------------------------------------ pengguna
@page(roles=["admin"])
def users_list(request: Request, user, form):
    db = get_db()
    q = request.query_params.get("q", "").strip().lower()
    rows = []
    for u in db.all("SELECT * FROM users ORDER BY nama_lengkap"):
        d = dict(u)
        d["roles"] = security.user_roles(u["id"])
        d["pd"] = [r["nama"] for r in db.all("SELECT p.nama FROM penugasan_verifikator t JOIN perangkat_daerah p ON p.id = t.pd_id WHERE t.user_id = ? AND t.is_active = 1", [u["id"]])]
        if q and q not in (d["username"] + " " + d["nama_lengkap"] + " " + (d["nip"] or "")).lower():
            continue
        rows.append(d)
    return render(request, "users.html", {"pg": paginate(rows, request), "q": q})


@page(roles=["admin"])
def user_form(request: Request, user, form):
    db = get_db()
    uid = request.path_params.get("uid")
    target = get_or_404("SELECT * FROM users WHERE id = ?", [uid]) if uid else None
    if target:
        target["roles"] = security.user_roles(target["id"])
    if request.method == "GET":
        return render(request, "user_form.html", {"u": target})
    data = {k: fget(form, k) or None for k in ("username", "nama_lengkap", "nip", "jabatan", "email")}
    roles = [r for r in form.getlist("roles") if r in security.ROLE_LABELS]
    errs = []
    if not data["username"] or not data["nama_lengkap"]:
        errs.append("Nama pengguna dan nama lengkap wajib diisi.")
    if data["username"] and not __import__("re").fullmatch(r"[A-Za-z0-9_.-]{3,60}", data["username"]):
        errs.append("Nama pengguna hanya boleh huruf, angka, titik, garis bawah, atau tanda hubung (3–60 karakter).")
    if not roles:
        errs.append("Pilih minimal satu peran.")
    dup = db.one("SELECT id FROM users WHERE LOWER(username) = LOWER(?) AND id <> ?", [data["username"] or "", uid or 0])
    if dup:
        errs.append("Nama pengguna sudah digunakan.")
    pw = form.get("password") or ""
    if not target and not pw:
        errs.append("Kata sandi awal wajib diisi untuk pengguna baru.")
    if pw:
        errs += security.password_problems(pw)
    if target and target["id"] == user["id"] and "admin" not in roles:
        errs.append("Anda tidak dapat mencabut peran administrator dari akun sendiri.")
    if errs:
        return render(request, "user_form.html", {"u": {**(target or {}), **data, "roles": roles}, "errors": errs}, 400)
    with db.transaction():
        if target:
            db.update("users", target["id"], {**data, "updated_at": now()})
            new_id = target["id"]
            if pw:
                db.update("users", new_id, {"password_hash": security.hash_password(pw), "must_change_password": 1})
                security.destroy_user_sessions(new_id)
        else:
            new_id = db.insert("users", {**data, "password_hash": security.hash_password(pw), "must_change_password": 1, "created_at": now()})
        db.execute("DELETE FROM user_roles WHERE user_id = ?", [new_id])
        for r in roles:
            db.execute("INSERT INTO user_roles (user_id, role_id) VALUES (?, (SELECT id FROM roles WHERE kode = ?))", [new_id, r])
    security.log_activity(user["id"], "ubah_pengguna" if target else "tambah_pengguna", "users", new_id,
                          {"username": data["username"], "peran": roles, "reset_sandi": bool(pw)}, client_ip(request))
    return redirect("/pengguna", "Data pengguna tersimpan.")


@page(roles=["admin"])
def user_toggle(request: Request, user, form):
    db = get_db()
    t = get_or_404("SELECT * FROM users WHERE id = ?", [request.path_params["uid"]])
    if t["id"] == user["id"]:
        return redirect("/pengguna", "Anda tidak dapat menonaktifkan akun sendiri.", "err")
    db.update("users", t["id"], {"is_active": 0 if t["is_active"] else 1, "locked_until": None, "failed_logins": 0, "updated_at": now()})
    if t["is_active"]:
        security.destroy_user_sessions(t["id"])
    security.log_activity(user["id"], "nonaktifkan_pengguna" if t["is_active"] else "aktifkan_pengguna", "users", t["id"], None, client_ip(request))
    return redirect("/pengguna", "Status pengguna diperbarui.")


# ------------------------------------------------------------------ pengaturan
SETTING_KEYS = ["nama_instansi", "nama_unit", "tahun_aktif", "ambang_kemiripan", "format_nomor_ba", "ai_maks_karakter"]


@page(roles=["admin"])
def settings_page(request: Request, user, form):
    db = get_db()
    from .ai import ai_status

    if request.method == "POST":
        old = {r["kunci"]: r["nilai"] for r in db.all("SELECT * FROM settings")}
        vals = {k: fget(form, k) for k in SETTING_KEYS}
        vals["ai_aktif"] = "1" if form.get("ai_aktif") else "0"
        vals["ai_izin_kirim_dokumen"] = "1" if form.get("ai_izin_kirim_dokumen") else "0"
        errs = []
        try:
            a = float(vals["ambang_kemiripan"])
            assert 0.5 <= a <= 1
        except Exception:
            errs.append("Ambang kemiripan harus angka 0,5–1.")
        if not vals["tahun_aktif"].isdigit() or not db.one("SELECT id FROM tahun_perencanaan WHERE tahun = ?", [int(vals["tahun_aktif"] or 0)]):
            errs.append("Tahun aktif harus terdaftar di master Tahun Perencanaan.")
        files = request.state.files.get("logo") or []
        if files and files[0][1]:
            try:
                ext = storage.validate_upload(files[0][0], files[0][1], {"png", "jpg", "jpeg"})
                rel, _ = storage.store(files[0][1], ext, "logo")
                vals["logo_path"] = rel
            except storage.FileRejected as e:
                errs.append(f"Logo: {e}")
        if form.get("hapus_logo"):
            vals["logo_path"] = ""
        if errs:
            return redirect("/pengaturan", " ".join(errs), "err")
        for k, v in vals.items():
            if db.one("SELECT kunci FROM settings WHERE kunci = ?", [k]):
                db.execute("UPDATE settings SET nilai = ?, updated_at = ? WHERE kunci = ?", [v, now(), k])
            else:
                db.execute("INSERT INTO settings (kunci, nilai, updated_at) VALUES (?, ?, ?)", [k, v, now()])
        changes = {k: {"dari": old.get(k), "ke": v} for k, v in vals.items() if old.get(k) != v}
        security.log_activity(user["id"], "ubah_pengaturan", "settings", None, changes, client_ip(request))
        return redirect("/pengaturan", "Pengaturan tersimpan.")
    s = {r["kunci"]: r["nilai"] for r in db.all("SELECT * FROM settings")}
    ok, why = ai_status()
    return render(request, "pengaturan.html", {"s": s, "ai_ok": ok, "ai_why": why, "cfg": config.settings,
                                               "years": db.all("SELECT tahun FROM tahun_perencanaan ORDER BY tahun")})


async def logo(request: Request):
    p = await run_in_threadpool(lambda: get_db().scalar("SELECT nilai FROM settings WHERE kunci = 'logo_path'"))
    if not p:
        return Response(status_code=404)
    data = await run_in_threadpool(storage.read, p)
    return file_response(data, "logo." + p.rsplit(".", 1)[-1], inline=True)


# ------------------------------------------------------------------ log
@page(roles=["admin", "supervisor"])
def logs(request: Request, user, form):
    q = request.query_params
    sql = "SELECT * FROM activity_logs WHERE 1=1"
    params = []
    if q.get("aksi"):
        sql += " AND aksi = ?"
        params.append(q["aksi"])
    if q.get("pengguna"):
        sql += " AND LOWER(username) LIKE ?"
        params.append(f"%{q['pengguna'].lower()}%")
    if q.get("dari"):
        sql += " AND created_at >= ?"
        params.append(q["dari"])
    if q.get("sampai"):
        sql += " AND created_at <= ?"
        params.append(q["sampai"] + "T23:59:59")
    sql += " ORDER BY id DESC LIMIT 5000"
    rows = get_db().all(sql, params)
    aksi = [r["aksi"] for r in get_db().all("SELECT DISTINCT aksi FROM activity_logs ORDER BY aksi")]
    return render(request, "log.html", {"pg": paginate(rows, request, 50), "aksi_list": aksi, "q": dict(q)})


# ------------------------------------------------------------------ laporan
@page(roles=["admin", "supervisor"])
def laporan(request: Request, user, form):
    year = stats.active_year()
    data = []
    if year:
        for t in stats.tahapan_list(year["id"]):
            data.append({"tahapan": t, "rows": stats.monitoring_rows(user, t)})
    kat = get_db().all(
        "SELECT t.nama AS tahapan, COALESCE(k.nama, 'Manual/AI') AS kategori, f.keparahan, COUNT(*) AS n FROM findings f "
        "JOIN tahapan_verifikasi t ON t.id = f.tahapan_id LEFT JOIN verification_rules r ON r.id = f.rule_id "
        "LEFT JOIN kategori_temuan k ON k.kode = r.kategori_kode WHERE f.status_validasi IN ('dikonfirmasi','dikoreksi') AND f.status_hasil <> 'Sesuai' "
        "GROUP BY t.nama, t.urutan, COALESCE(k.nama, 'Manual/AI'), f.keparahan ORDER BY t.urutan, n DESC")
    if request.query_params.get("ekspor") == "xlsx":
        return _laporan_xlsx(data, kat)
    return render(request, "laporan.html", {"data": data, "kat": kat, "year": year})


def _laporan_xlsx(data, kat):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Rekap Verifikasi"
    head = ["Tahapan", "Perangkat Daerah", "Verifikator", "Kelengkapan", "Status Verifikasi", "Temuan (total)",
            "Kritis", "Mayor", "Minor", "Belum Ditindaklanjuti", "Skor Kesesuaian", "Ketercakupan", "Status BA"]
    ws.append(head)
    for d in data:
        for r in d["rows"]:
            s = r["session"] or {}
            ws.append([d["tahapan"]["nama"], r["pd"]["nama"], ", ".join(r["verifikator"]), f"{r['dok']}/{r['wajib']}", r["status"],
                       r["temuan"], r["sev"]["kritis"], r["sev"]["mayor"], r["sev"]["minor"], r["terbuka"],
                       s.get("skor_kesesuaian"), s.get("ketercakupan"), (r["ba"] or {}).get("status", "-")])
    ws2 = wb.create_sheet("Rekap Jenis Temuan")
    ws2.append(["Tahapan", "Kategori", "Keparahan", "Jumlah"])
    for k in kat:
        ws2.append([k["tahapan"], k["kategori"], k["keparahan"], k["n"]])
    for w in (ws, ws2):
        for c in w[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3A5F")
        for col in w.columns:
            w.column_dimensions[col[0].column_letter].width = 22
    buf = io.BytesIO()
    wb.save(buf)
    return file_response(buf.getvalue(), "rekap_verifikasi_renja_2028.xlsx")


routes = [
    Route("/login", login, methods=["GET", "POST"]),
    Route("/logout", logout, methods=["POST"]),
    Route("/akun/password", change_password, methods=["GET", "POST"]),
    Route("/", dashboard),
    Route("/pengguna", users_list),
    Route("/pengguna/baru", user_form, methods=["GET", "POST"]),
    Route("/pengguna/{uid:int}", user_form, methods=["GET", "POST"]),
    Route("/pengguna/{uid:int}/status", user_toggle, methods=["POST"]),
    Route("/pengaturan", settings_page, methods=["GET", "POST"]),
    Route("/logo", logo),
    Route("/log", logs),
    Route("/laporan", laporan),
]
