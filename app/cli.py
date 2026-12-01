"""Perintah administrasi: python -m app.cli <perintah>

  init-db             Menjalankan migrasi dan data sistem awal (membuat akun admin bila belum ada)
  seed-demo [--berkas]  Menambahkan data DEMONSTRASI berlabel [DATA UJI]
                        (--berkas: sekaligus mengunggah contoh berkas & dokumen acuan uji)
  reset-password U P  Mengatur ulang kata sandi pengguna U menjadi P (wajib ganti saat login)
  worker              Menjalankan worker pemrosesan dokumen terpisah
"""
from __future__ import annotations

import sys

from .db import get_db, now


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 1
    cmd = argv[0]
    db = get_db()
    db.migrate()
    if cmd == "init-db":
        from .seed import seed_base

        pw = seed_base()
        print("Database siap." + ("" if pw else " (akun admin sudah ada)"))
    elif cmd == "seed-demo":
        from .seed import seed_base, seed_demo

        seed_base()
        r = seed_demo()
        print(f"Data uji ditambahkan. Pengguna: verifikator1, verifikator2, supervisor1 / kata sandi: {r['password']}")
        if "--berkas" in argv:
            _demo_files(r)
            print("Contoh berkas Ranwal & dokumen acuan uji diunggah untuk [DATA UJI] Dinas Contoh Simulasi.")
    elif cmd == "reset-password" and len(argv) == 3:
        from .security import hash_password, password_problems

        errs = password_problems(argv[2])
        if errs:
            print("\n".join(errs))
            return 1
        n = db.execute("UPDATE users SET password_hash = ?, must_change_password = 1, failed_logins = 0, locked_until = NULL, updated_at = ? WHERE username = ?",
                       [hash_password(argv[2]), now(), argv[1]])
        print("Berhasil." if n else "Pengguna tidak ditemukan.")
    elif cmd == "worker":
        from .jobs import _loop

        print("Worker berjalan…")
        _loop()
    else:
        print(__doc__)
        return 1
    return 0


def _demo_files(r: dict) -> None:
    from . import demo_files as D
    from . import storage
    from .jobs import enqueue, process_pending
    from .verification.engine import ensure_session

    db = get_db()
    admin = db.scalar("SELECT id FROM users WHERE username = 'admin'")
    t = db.one("SELECT t.id FROM tahapan_verifikasi t JOIN tahun_perencanaan y ON y.id = t.tahun_id WHERE y.tahun = 2028 AND t.kode = 'RANWAL'")
    for jenis, name, data, pd in [("RENSTRA", "Renstra_uji.xlsx", D.renstra(), r["pd_id"]), ("RENJA_2027", "Renja2027_uji.xlsx", D.renja2027(), r["pd_id"]),
                                  ("RKPD", "RKPD_uji.xlsx", D.rkpd(), None)]:
        if db.one("SELECT id FROM dokumen_acuan WHERE nama_berkas = ?", [name]):
            continue
        rel, sha = storage.store(data, "xlsx", "acuan")
        aid = db.insert("dokumen_acuan", {"jenis_kode": jenis, "nama": "[DATA UJI] " + name, "pd_id": pd, "versi": 1, "status_keberlakuan": "berlaku",
                                          "status_penetapan": "Data uji", "nama_berkas": name, "path_berkas": rel, "ekstensi": "xlsx", "ukuran": len(data),
                                          "sha256": sha, "diunggah_oleh": admin, "diunggah_pada": now()})
        enqueue("ekstraksi_acuan", aid, admin)
    ensure_session(r["pd_id"], t["id"])
    uid = r["users"]["verifikator1"]
    for kode, (name, fn) in D.ALL_PD.items():
        j = db.one("SELECT id FROM jenis_dokumen WHERE kode = ?", [kode])
        d = db.one("SELECT id FROM dokumen_perangkat_daerah WHERE pd_id = ? AND tahapan_id = ? AND jenis_dokumen_id = ?", [r["pd_id"], t["id"], j["id"]])
        if d:
            continue
        data = fn()
        ext = name.rsplit(".", 1)[1]
        rel, sha = storage.store(data, ext, f"pd/{r['pd_id']}/{t['id']}")
        did = db.insert("dokumen_perangkat_daerah", {"pd_id": r["pd_id"], "tahapan_id": t["id"], "jenis_dokumen_id": j["id"], "created_at": now()})
        vid = db.insert("versi_dokumen", {"dokumen_id": did, "nomor_versi": 1, "nama_berkas": name, "path_berkas": rel, "ekstensi": ext,
                                          "ukuran": len(data), "sha256": sha, "status_baca": "menunggu", "diunggah_oleh": uid, "diunggah_pada": now()})
        db.update("dokumen_perangkat_daerah", did, {"versi_terkini_id": vid})
        enqueue("ekstraksi_versi", vid, uid)
    process_pending()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
