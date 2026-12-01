"""Infrastruktur web: template, dekorator halaman (autentikasi, RBAC, CSRF), flash message, util respons."""
from __future__ import annotations

import functools
import json
import math
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode

from itsdangerous import BadSignature, URLSafeSerializer
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.templating import Jinja2Templates

from . import config, security
from .db import get_db
from .extraction.values import STATUS_LABEL, fmt_num

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
FLASH_COOKIE = "siverenja_flash"


def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(config.settings.secret_key, salt="flash")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


# ------------------------------------------------------------------ filter Jinja
def _dt(v):
    if not v:
        return "-"
    try:
        from datetime import datetime, timedelta, timezone

        d = datetime.fromisoformat(str(v))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        d = d.astimezone(timezone(timedelta(hours=7)))
        return d.strftime("%d-%m-%Y %H:%M") + " WIB"
    except Exception:
        return str(v)


def _size(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "-"
    for u in ("B", "KB", "MB", "GB"):
        if v < 1024:
            return f"{v:.0f} {u}" if u == "B" else f"{v:.1f} {u}"
        v /= 1024
    return f"{v:.1f} TB"


def _status_class(v: str | None) -> str:
    m = {"Sesuai": "ok", "Tidak Sesuai": "bad", "Perlu Klarifikasi": "warn", "Belum Dapat Diverifikasi": "muted",
         "Tidak Relevan": "muted", "kritis": "bad", "mayor": "warn", "minor": "info", "draft": "warn",
         "dikonfirmasi": "ok", "dikoreksi": "ok", "ditolak": "muted", "kedaluwarsa": "muted",
         "Selesai": "ok", "Disetujui dengan Justifikasi": "ok", "Sudah Ditindaklanjuti": "info",
         "Belum Ditindaklanjuti": "warn", "Belum Memenuhi Rekomendasi": "bad",
         "Belum Diperiksa": "muted", "Sedang Diperiksa": "info", "Memerlukan Perbaikan": "bad",
         "Dalam Proses Perbaikan": "warn", "Pemeriksaan Ulang": "info", "Selesai Diverifikasi": "ok", "Difinalisasi": "ok",
         "terbaca": "ok", "sebagian": "warn", "tidak_terbaca": "bad", "gagal": "bad", "menunggu": "muted", "proses": "info",
         "berlaku": "ok", "tidak_berlaku": "muted", "disetujui": "ok", "diajukan": "info", "antri": "muted", "selesai": "ok"}
    return m.get(v or "", "muted")


templates.env.filters["dt"] = _dt
templates.env.filters["size"] = _size
templates.env.filters["num"] = fmt_num
templates.env.filters["sc"] = _status_class
def _pretty_json(v):
    if v in (None, ""):
        return ""
    try:
        return json.dumps(json.loads(v), ensure_ascii=False, indent=2)
    except Exception:
        return v


templates.env.filters["pretty_json"] = _pretty_json
templates.env.filters["json"] = lambda v: json.dumps(v, ensure_ascii=False, indent=2)
templates.env.globals["STATUS_LABEL"] = STATUS_LABEL
templates.env.globals["ROLE_LABELS"] = security.ROLE_LABELS


def _setting(k: str, default: str = "") -> str:
    try:
        v = get_db().scalar("SELECT nilai FROM settings WHERE kunci = ?", [k])
    except Exception:
        return default
    return v if v not in (None, "") else default


MENU = [
    ("dashboard", "Dashboard", "/", None),
    ("master", "Master Data", "/master", ["admin"]),
    ("acuan", "Dokumen Acuan", "/acuan", None),
    ("verifikasi", "Verifikasi Renja 2028", None, None),
    ("hasil", "Hasil Pemeriksaan", "/hasil", None),
    ("tindak", "Monitoring Tindak Lanjut", "/tindak-lanjut", None),
    ("ba", "Berita Acara", "/ba", None),
    ("laporan", "Rekapitulasi dan Laporan", "/laporan", ["admin", "supervisor"]),
    ("pengguna", "Manajemen Pengguna", "/pengguna", ["admin"]),
    ("pengaturan", "Pengaturan", "/pengaturan", ["admin"]),
    ("log", "Log Aktivitas", "/log", ["admin", "supervisor"]),
]


def render(request: Request, name: str, ctx: dict | None = None, status_code: int = 200) -> HTMLResponse:
    ctx = dict(ctx or {})
    auth = getattr(request.state, "auth", None)
    user = auth["user"] if auth else None
    flash = None
    raw = request.cookies.get(FLASH_COOKIE)
    if raw:
        try:
            flash = _signer().loads(raw)
        except BadSignature:
            flash = None
    tahapan = []
    if user:
        try:
            tahapan = get_db().all(
                "SELECT t.kode, t.nama FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id "
                "WHERE t.is_active = 1 AND y.tahun = ? ORDER BY t.urutan", [int(_setting("tahun_aktif", "2028"))])
        except Exception:
            tahapan = []
    menu = [m for m in MENU if not m[3] or (user and security.has_role(user, *m[3]))]
    ctx.update({"request": request, "user": user, "csrf": auth["session"]["csrf_token"] if auth else "",
                "flash": flash, "menu": menu, "tahapan_menu": tahapan, "app_name": "SIVERENJA",
                "nama_instansi": _setting("nama_instansi", "Pemerintah Kabupaten Lumajang"),
                "nama_unit": _setting("nama_unit", "Bapperida Kabupaten Lumajang"),
                "has_logo": bool(_setting("logo_path")), "has_role": lambda *r: bool(user) and security.has_role(user, *r),
                "path": request.url.path})
    resp = templates.TemplateResponse(request, name, ctx, status_code=status_code)
    if flash:
        resp.delete_cookie(FLASH_COOKIE, path="/")
    return resp


def redirect(url: str, msg: str | None = None, kind: str = "ok") -> RedirectResponse:
    resp = RedirectResponse(url, status_code=303)
    if msg:
        resp.set_cookie(FLASH_COOKIE, _signer().dumps({"msg": msg, "kind": kind}), httponly=True, samesite="lax",
                        secure=config.settings.cookie_secure, path="/")
    return resp


def back(request: Request, fallback: str = "/") -> str:
    ref = request.headers.get("referer") or ""
    host = request.headers.get("host") or ""
    if ref and host and f"//{host}/" in ref:
        return ref.split(host, 1)[1] or fallback
    return fallback


def error_page(request: Request, code: int, msg: str) -> HTMLResponse:
    return render(request, "error.html", {"code": code, "message": msg}, status_code=code)


def wants_json(request: Request) -> bool:
    return "application/json" in (request.headers.get("accept") or "") or request.headers.get("x-requested-with") == "fetch"


def page(roles: list[str] | None = None, allow_must_change: bool = False):
    """Dekorator: wajib login, cek peran, validasi CSRF untuk POST, eksekusi view sinkron di threadpool."""

    def deco(fn: Callable):
        @functools.wraps(fn)
        async def endpoint(request: Request):
            sid = request.cookies.get(security.SESSION_COOKIE)
            auth = await run_in_threadpool(security.load_session, sid)
            if not auth:
                if wants_json(request):
                    return JSONResponse({"error": "Sesi berakhir. Silakan login kembali."}, status_code=401)
                nxt = request.url.path + (("?" + request.url.query) if request.url.query else "")
                return redirect("/login?" + urlencode({"next": nxt}))
            request.state.auth = auth
            request.state.sid = sid
            user = auth["user"]
            if user.get("must_change_password") and not allow_must_change:
                return redirect("/akun/password", "Anda wajib mengganti kata sandi terlebih dahulu.", "warn")
            if roles and not security.has_role(user, *roles):
                await run_in_threadpool(security.log_activity, user["id"], "akses_ditolak", "halaman", request.url.path, None, client_ip(request))
                return error_page(request, 403, "Anda tidak memiliki hak akses ke halaman ini.")
            form = None
            if request.method == "POST":
                ctype = request.headers.get("content-type", "")
                if "multipart/form-data" in ctype:
                    max_b = (config.settings.max_upload_mb + 5) * 1024 * 1024 * 20
                    if int(request.headers.get("content-length") or 0) > max_b:
                        return error_page(request, 413, "Ukuran unggahan terlalu besar.")
                    form = await request.form(max_files=50, max_fields=2000, max_part_size=(config.settings.max_upload_mb + 1) * 1024 * 1024)
                else:
                    form = await request.form(max_fields=5000)
                token = form.get("csrf_token") or request.headers.get("x-csrf-token")
                if not security.csrf_ok(auth["session"], token):
                    return error_page(request, 403, "Token keamanan (CSRF) tidak valid. Muat ulang halaman lalu coba lagi.")
                # baca isi berkas di event loop, lalu teruskan sebagai bytes
                files = {}
                for k, v in form.multi_items():
                    if hasattr(v, "read") and getattr(v, "filename", None):
                        files.setdefault(k, []).append((v.filename, await v.read()))
                request.state.files = files
            try:
                return await run_in_threadpool(fn, request, user, form)
            except security.AccessDenied as e:
                return error_page(request, 403, str(e))
            except NotFound as e:
                return error_page(request, 404, str(e) or "Data tidak ditemukan.")

        return endpoint

    return deco


class NotFound(Exception):
    pass


def get_or_404(sql: str, params: list[Any]) -> dict:
    r = get_db().one(sql, params)
    if not r:
        raise NotFound("Data tidak ditemukan.")
    return dict(r)


def paginate(rows: list, request: Request, per_page: int = 25) -> dict:
    try:
        p = max(1, int(request.query_params.get("hal", "1")))
    except ValueError:
        p = 1
    total = len(rows)
    pages = max(1, math.ceil(total / per_page))
    p = min(p, pages)
    q = dict(request.query_params)
    def link(n):
        q2 = dict(q)
        q2["hal"] = str(n)
        return "?" + urlencode(q2)
    return {"rows": rows[(p - 1) * per_page: p * per_page], "page": p, "pages": pages, "total": total,
            "prev": link(p - 1) if p > 1 else None, "next": link(p + 1) if p < pages else None}


def fget(form, key: str, default: str = "") -> str:
    if form is None:
        return default
    v = form.get(key)
    return v.strip() if isinstance(v, str) else default


def file_response(data: bytes, filename: str, inline: bool = False, media: str | None = None) -> Response:
    from urllib.parse import quote

    media = media or {
        "pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "csv": "text/csv; charset=utf-8", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
    }.get(filename.rsplit(".", 1)[-1].lower(), "application/octet-stream")
    disp = "inline" if inline else "attachment"
    return Response(data, media_type=media, headers={
        "Content-Disposition": f"{disp}; filename*=UTF-8''{quote(filename)}", "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store"})
