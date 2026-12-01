"""Penyimpanan berkas privat dan validasi keamanan berkas unggahan."""
from __future__ import annotations

import hashlib
import io
import re
import secrets
import zipfile
from pathlib import Path

from . import config

ALLOWED_EXT = {"xls", "xlsx", "docx", "pdf"}
IMAGE_EXT = {"png", "jpg", "jpeg"}


class FileRejected(Exception):
    pass


def safe_filename(name: str) -> str:
    name = Path(name or "berkas").name
    name = re.sub(r"[^\w.\- ()]+", "_", name, flags=re.UNICODE).strip(" .")
    return (name or "berkas")[:200]


def ext_of(name: str) -> str:
    return Path(name).suffix.lower().lstrip(".")


def validate_upload(filename: str, data: bytes, allowed: set[str] | None = None) -> str:
    """Validasi ekstensi, ukuran, magic bytes, makro, dan zip bomb. Mengembalikan ekstensi."""
    allowed = allowed or ALLOWED_EXT
    ext = ext_of(filename)
    if ext not in allowed:
        raise FileRejected(f"Format berkas .{ext or '?'} tidak didukung. Format yang diizinkan: {', '.join(sorted(allowed)).upper()}.")
    max_bytes = config.settings.max_upload_mb * 1024 * 1024
    if len(data) == 0:
        raise FileRejected("Berkas kosong (0 byte).")
    if len(data) > max_bytes:
        raise FileRejected(f"Ukuran berkas melebihi batas {config.settings.max_upload_mb} MB.")

    if ext in ("xlsx", "docx"):
        if not data.startswith(b"PK\x03\x04"):
            raise FileRejected("Isi berkas tidak sesuai dengan format Office Open XML (.xlsx/.docx).")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = z.namelist()
                total = sum(i.file_size for i in z.infolist())
                if total > config.settings.max_unzipped_mb * 1024 * 1024:
                    raise FileRejected("Berkas terkompresi terlalu besar setelah diekstrak (indikasi zip bomb).")
                if any(n.lower().endswith("vbaproject.bin") for n in names):
                    raise FileRejected("Berkas mengandung makro (VBA). Simpan ulang tanpa makro.")
                if any(n.lower().endswith((".exe", ".dll", ".bat", ".js", ".vbs", ".ps1")) for n in names):
                    raise FileRejected("Berkas mengandung objek tertanam yang tidak diizinkan.")
                need = "xl/workbook.xml" if ext == "xlsx" else "word/document.xml"
                if need not in names:
                    raise FileRejected(f"Struktur berkas .{ext} tidak valid.")
        except zipfile.BadZipFile as e:
            raise FileRejected("Berkas rusak atau bukan berkas Office yang valid.") from e
    elif ext == "xls":
        if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise FileRejected("Isi berkas tidak sesuai dengan format Excel 97-2003 (.xls).")
        if "_VBA_PROJECT".encode("utf-16-le") in data or b"_VBA_PROJECT" in data:
            raise FileRejected("Berkas .xls mengandung makro (VBA). Simpan ulang tanpa makro.")
    elif ext == "pdf":
        if not data[:1024].lstrip().startswith(b"%PDF-"):
            raise FileRejected("Isi berkas bukan PDF yang valid.")
        head = data[: 4 * 1024 * 1024]
        if re.search(rb"/JavaScript|/JS\s*[(<]|/Launch|/EmbeddedFile", head):
            raise FileRejected("PDF mengandung JavaScript, aksi peluncuran, atau berkas tertanam yang tidak diizinkan.")
    elif ext in ("png", "jpg", "jpeg"):
        if not (data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8\xff")):
            raise FileRejected("Berkas gambar tidak valid.")
    return ext


def _use_db() -> bool:
    return config.settings.storage_backend == "db"


def store(data: bytes, ext: str, subdir: str) -> tuple[str, str]:
    """Simpan berkas dengan nama acak (di direktori privat atau tabel berkas_blob). Mengembalikan (path relatif, sha256)."""
    sub = re.sub(r"[^a-z0-9_/-]", "", subdir.lower())
    name = f"{secrets.token_hex(16)}.{ext}"
    rel = f"{sub}/{name}"
    if _use_db():
        from .db import get_db, now

        get_db().execute("INSERT INTO berkas_blob (path, data, created_at) VALUES (?, ?, ?)", [rel, data, now()])
    else:
        target_dir = config.settings.storage_dir / sub
        target_dir.mkdir(parents=True, exist_ok=True)
        (target_dir / name).write_bytes(data)
    return rel, hashlib.sha256(data).hexdigest()


def _local_path(rel: str) -> Path:
    root = config.settings.storage_dir.resolve()
    p = (root / rel).resolve()
    if root not in p.parents and p != root:
        raise FileRejected("Path berkas tidak valid.")
    return p


def abspath(rel: str) -> Path:
    """Path lokal berkas. Pada backend db, isi berkas disalin dulu ke cache sementara (storage_dir)."""
    p = _local_path(rel)
    if _use_db() and not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + f".{secrets.token_hex(4)}.part")
        tmp.write_bytes(read(rel))
        tmp.replace(p)
    return p


def read(rel: str) -> bytes:
    if _use_db():
        from .db import get_db

        _local_path(rel)  # validasi path
        row = get_db().one("SELECT data FROM berkas_blob WHERE path = ?", [rel])
        if row is None:
            raise FileNotFoundError(rel)
        return bytes(row["data"])
    return _local_path(rel).read_bytes()
