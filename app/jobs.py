"""Antrian pekerjaan latar belakang berbasis tabel processing_jobs (tanpa dependensi broker eksternal)."""
from __future__ import annotations

import threading
import time
import traceback

from .db import dumps, get_db, loads, now

_stop = threading.Event()
_thread: threading.Thread | None = None


def enqueue(tipe: str, ref_id: int, user_id: int | None = None, payload: dict | None = None) -> int:
    return get_db().insert("processing_jobs", {"tipe": tipe, "ref_id": ref_id, "payload": dumps(payload or {}),
                                               "status": "antri", "dibuat_oleh": user_id, "created_at": now()})


def _claim():
    db = get_db()
    with db.transaction():
        j = db.one("SELECT * FROM processing_jobs WHERE status = 'antri' ORDER BY id LIMIT 1")
        if not j:
            return None
        n = db.execute("UPDATE processing_jobs SET status = 'proses', started_at = ?, progres = 10 WHERE id = ? AND status = 'antri'",
                       [now(), j["id"]])
        return j if n else None


def run_job(j) -> None:
    from .extraction.service import extract_acuan, extract_version
    from .verification.engine import run_session

    db = get_db()
    try:
        if j["tipe"] == "ekstraksi_versi":
            res = extract_version(j["ref_id"])
            msg = f"Status baca: {res['status']}"
        elif j["tipe"] == "ekstraksi_acuan":
            res = extract_acuan(j["ref_id"])
            msg = f"Status baca: {res['status']}"
        elif j["tipe"] == "pemeriksaan":
            p = loads(j["payload"], {}) or {}
            res = run_session(j["ref_id"], j["dibuat_oleh"], p.get("grup"))
            msg = f"Pemeriksaan ke-{res['run_no']} selesai"
        else:
            raise ValueError(f"Tipe pekerjaan tidak dikenal: {j['tipe']}")
        db.execute("UPDATE processing_jobs SET status = 'selesai', progres = 100, pesan = ?, finished_at = ? WHERE id = ?",
                   [msg, now(), j["id"]])
    except Exception as e:
        traceback.print_exc()
        db.conn().rollback()
        db.execute("UPDATE processing_jobs SET status = 'gagal', pesan = ?, finished_at = ? WHERE id = ?",
                   [str(e)[:1000], now(), j["id"]])
        if j["tipe"] == "ekstraksi_versi":
            db.execute("UPDATE versi_dokumen SET status_baca = 'gagal', pesan_baca = ? WHERE id = ?", [dumps({"peringatan": [str(e)]}), j["ref_id"]])
        if j["tipe"] == "ekstraksi_acuan":
            db.execute("UPDATE dokumen_acuan SET status_baca = 'gagal', pesan_baca = ? WHERE id = ?", [dumps({"peringatan": [str(e)]}), j["ref_id"]])


def process_pending(limit: int = 100) -> int:
    n = 0
    while n < limit:
        j = _claim()
        if not j:
            break
        run_job(j)
        n += 1
    return n


def _loop():
    db = get_db()
    # pekerjaan yang terputus saat server mati dikembalikan ke antrian
    db.execute("UPDATE processing_jobs SET status = 'antri' WHERE status = 'proses'")
    while not _stop.is_set():
        try:
            if process_pending(5) == 0:
                _stop.wait(1.0)
        except Exception:
            traceback.print_exc()
            _stop.wait(3.0)


def start_worker() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="siverenja-worker", daemon=True)
    _thread.start()


def stop_worker() -> None:
    _stop.set()


if __name__ == "__main__":  # python -m app.jobs  -> worker terpisah
    from .db import get_db as _g

    _g().migrate()
    print("Worker SIVERENJA berjalan. Ctrl+C untuk berhenti.")
    try:
        _loop()
    except KeyboardInterrupt:
        pass
