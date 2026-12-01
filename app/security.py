"""Keamanan: hashing kata sandi, sesi, CSRF, RBAC, dan audit trail."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from .db import dumps, get_db, now
from . import config

ROLE_ADMIN = "admin"
ROLE_VERIFIKATOR = "verifikator"
ROLE_SUPERVISOR = "supervisor"
ROLE_LABELS = {ROLE_ADMIN: "Administrator", ROLE_VERIFIKATOR: "Verifikator", ROLE_SUPERVISOR: "Supervisor"}

SESSION_COOKIE = "siverenja_sid"
MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15

# ---------------------------------------------------------------- kata sandi
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, base64.b64encode(salt).decode(), base64.b64encode(dk).decode()
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p), dklen=32
        )
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


def password_problems(pw: str) -> list[str]:
    errs = []
    if len(pw) < 10:
        errs.append("Kata sandi minimal 10 karakter.")
    if not re.search(r"[A-Z]", pw) or not re.search(r"[a-z]", pw):
        errs.append("Kata sandi wajib memuat huruf besar dan huruf kecil.")
    if not re.search(r"\d", pw):
        errs.append("Kata sandi wajib memuat angka.")
    return errs


# ---------------------------------------------------------------- pengguna
def user_roles(user_id: int) -> list[str]:
    rows = get_db().all(
        "SELECT r.kode FROM user_roles ur JOIN roles r ON r.id = ur.role_id WHERE ur.user_id = ?", [user_id]
    )
    return [r["kode"] for r in rows]


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    return datetime.fromisoformat(ts)


def authenticate(username: str, password: str, ip: str | None = None) -> tuple[dict | None, str | None]:
    db = get_db()
    user = db.one("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", [username.strip()])
    if not user:
        verify_password(password, hash_password("dummy-untuk-waktu-konstan"))
        log_activity(None, "login_gagal", "users", None, {"username": username}, ip, username=username)
        return None, "Nama pengguna atau kata sandi salah."
    if not user["is_active"]:
        log_activity(user["id"], "login_ditolak_nonaktif", "users", user["id"], None, ip, username=user["username"])
        return None, "Akun dinonaktifkan. Hubungi administrator."
    locked = _parse(user["locked_until"])
    if locked and locked > datetime.now(timezone.utc):
        return None, "Akun terkunci sementara karena terlalu banyak percobaan gagal. Coba lagi nanti."
    if not verify_password(password, user["password_hash"]):
        fails = (user["failed_logins"] or 0) + 1
        data: dict[str, Any] = {"failed_logins": fails}
        if fails >= MAX_FAILED_LOGINS:
            data["locked_until"] = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)).isoformat()
            data["failed_logins"] = 0
        db.update("users", user["id"], data)
        log_activity(user["id"], "login_gagal", "users", user["id"], {"percobaan": fails}, ip, username=user["username"])
        return None, "Nama pengguna atau kata sandi salah."
    db.update("users", user["id"], {"failed_logins": 0, "locked_until": None, "last_login_at": now()})
    log_activity(user["id"], "login", "users", user["id"], None, ip, username=user["username"])
    return dict(user), None


def create_session(user_id: int, ip: str | None, user_agent: str | None) -> str:
    sid = secrets.token_urlsafe(32)
    exp = datetime.now(timezone.utc) + timedelta(hours=config.settings.session_hours)
    _insert_session(sid, user_id, ip, user_agent, exp)
    return sid


def _insert_session(sid, user_id, ip, user_agent, exp):
    get_db().execute(
        "INSERT INTO user_sessions (id, user_id, csrf_token, ip, user_agent, created_at, last_seen_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [_sid_hash(sid), user_id, secrets.token_urlsafe(32), ip, (user_agent or "")[:250], now(), now(), exp.isoformat()],
    )


def _sid_hash(sid: str) -> str:
    # Simpan hash token sesi, bukan token mentah.
    return hmac.new(config.settings.secret_key.encode(), sid.encode(), hashlib.sha256).hexdigest()


def load_session(sid: str | None) -> dict | None:
    if not sid or len(sid) > 200:
        return None
    db = get_db()
    s = db.one("SELECT * FROM user_sessions WHERE id = ?", [_sid_hash(sid)])
    if not s:
        return None
    if _parse(s["expires_at"]) < datetime.now(timezone.utc):
        db.execute("DELETE FROM user_sessions WHERE id = ?", [s["id"]])
        return None
    user = db.one("SELECT * FROM users WHERE id = ? AND is_active = 1", [s["user_id"]])
    if not user:
        return None
    db.execute("UPDATE user_sessions SET last_seen_at = ? WHERE id = ?", [now(), s["id"]])
    u = dict(user)
    u.pop("password_hash", None)
    u["roles"] = user_roles(user["id"])
    return {"session": dict(s), "user": u}


def destroy_session(sid: str | None) -> None:
    if sid:
        get_db().execute("DELETE FROM user_sessions WHERE id = ?", [_sid_hash(sid)])


def destroy_user_sessions(user_id: int, except_sid: str | None = None) -> None:
    if except_sid:
        get_db().execute("DELETE FROM user_sessions WHERE user_id = ? AND id <> ?", [user_id, _sid_hash(except_sid)])
    else:
        get_db().execute("DELETE FROM user_sessions WHERE user_id = ?", [user_id])


# ---------------------------------------------------------------- RBAC
class AccessDenied(Exception):
    pass


def has_role(user: dict, *roles: str) -> bool:
    return any(r in user.get("roles", []) for r in roles)


def require_role(user: dict, *roles: str) -> None:
    if not has_role(user, *roles):
        raise AccessDenied("Anda tidak memiliki kewenangan untuk aksi ini.")


def assigned_pd_ids(user: dict, tahun_id: int | None = None) -> list[int] | None:
    """None = akses semua PD (admin/supervisor). List = PD sesuai penugasan."""
    if has_role(user, ROLE_ADMIN, ROLE_SUPERVISOR):
        return None
    sql = "SELECT DISTINCT pd_id FROM penugasan_verifikator WHERE user_id = ? AND is_active = 1"
    params: list[Any] = [user["id"]]
    if tahun_id:
        sql += " AND tahun_id = ?"
        params.append(tahun_id)
    return [r["pd_id"] for r in get_db().all(sql, params)]


def can_access_pd(user: dict, pd_id: int, tahun_id: int | None = None) -> bool:
    ids = assigned_pd_ids(user, tahun_id)
    return ids is None or int(pd_id) in ids


def require_pd(user: dict, pd_id: int, tahun_id: int | None = None) -> None:
    if not can_access_pd(user, pd_id, tahun_id):
        log_activity(user["id"], "akses_ditolak", "perangkat_daerah", pd_id, None, None, username=user.get("username"))
        raise AccessDenied("Perangkat Daerah ini tidak termasuk penugasan Anda.")


# ---------------------------------------------------------------- audit
def log_activity(user_id, aksi, entitas=None, entitas_id=None, detail=None, ip=None, username=None) -> None:
    try:
        if username is None and user_id:
            username = get_db().scalar("SELECT username FROM users WHERE id = ?", [user_id])
        get_db().execute(
            "INSERT INTO activity_logs (user_id, username, aksi, entitas, entitas_id, detail, ip, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [user_id, username, aksi, entitas, None if entitas_id is None else str(entitas_id),
             dumps(detail) if detail is not None else None, ip, now()],
        )
    except Exception:  # log tidak boleh menggagalkan transaksi utama
        pass


def csrf_ok(session: dict, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(session["csrf_token"], token)
