"""Integration test: alur verifikasi end-to-end dan skenario wajib (bagian V)."""
import re

import pytest

from app import demo_files as D
from app.db import get_db
from app.jobs import process_pending

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def upload_acuan(admin, jenis, name, data, pd_id=None):
    files = [("berkas", (name, data, XLSX))]
    r = admin.post("/acuan/unggah", data={"jenis_kode": jenis, "pd_id": str(pd_id or ""), "ganti_lama": "1"}, files=files)
    assert r.status_code == 303


def upload_pd(client, pd_id, items, tahapan="ranwal"):
    files, slots = [], []
    for kode, (fname, data) in items.items():
        files.append(("berkas", (fname, data, DOCX if fname.endswith(".docx") else XLSX)))
        slots.append(kode)
    r = client.tc.post(f"/verifikasi/{tahapan}/{pd_id}/unggah", data={"csrf_token": client.csrf, "slot": slots}, files=files,
                       headers={"Accept": "application/json", "X-Requested-With": "fetch"})
    assert r.status_code == 200, r.text
    return r.json()


def session_id(pd_id, kode="RANWAL"):
    return get_db().scalar("SELECT s.id FROM verification_sessions s JOIN tahapan_verifikasi t ON t.id = s.tahapan_id WHERE s.pd_id = ? AND t.kode = ?",
                           [pd_id, kode])


def run(client, sid):
    r = client.tc.post(f"/sesi/{sid}/jalankan", data={"csrf_token": client.csrf}, headers={"Accept": "application/json", "X-Requested-With": "fetch"})
    assert r.status_code == 200, r.text
    process_pending()


def findings(sid, **where):
    sql = "SELECT f.*, r.kode AS rule_kode FROM findings f LEFT JOIN verification_rules r ON r.id = f.rule_id WHERE f.session_id = ?"
    params = [sid]
    for k, v in where.items():
        sql += f" AND f.{k} = ?"
        params.append(v)
    return [dict(x) for x in get_db().all(sql, params)]


def result_status(sid, rule_kode):
    return get_db().scalar(
        "SELECT vr.status FROM verification_results vr JOIN verification_rules r ON r.id = vr.rule_id WHERE vr.session_id = ? AND r.kode = ? "
        "ORDER BY vr.run_no DESC LIMIT 1", [sid, rule_kode])


@pytest.fixture()
def setup(env, make_client):
    admin = make_client("admin", "AdminUji2028!")
    # admin wajib ganti sandi saat login pertama
    r = admin.post("/akun/password", data={"lama": "AdminUji2028!", "baru": "AdminBaru2028!", "ulang": "AdminBaru2028!"})
    assert r.status_code == 303
    admin.refresh_csrf()
    v1 = make_client("verifikator1")
    return {"admin": admin, "v1": v1, "pd": env["pd_id"], "pd2": env["pd2_id"], "make": make_client}


def full_upload(s):
    upload_acuan(s["admin"], "RENSTRA", "renstra.xlsx", D.renstra(), s["pd"])
    upload_acuan(s["admin"], "RENJA_2027", "renja2027.xlsx", D.renja2027(), s["pd"])
    upload_acuan(s["admin"], "RKPD", "rkpd.xlsx", D.rkpd())
    items = {k: (fn, f()) for k, (fn, f) in D.ALL_PD.items()}
    items["DRAFT_RENJA"] = ("Draft_Renja_uji.docx", D.draft_renja("[DATA UJI] Dinas Contoh Simulasi".replace("[DATA UJI] ", "")))
    out = upload_pd(s["v1"], s["pd"], items)
    process_pending()
    return out


def test_login_dan_hak_akses(setup):
    v1 = setup["v1"]
    assert v1.get("/").status_code == 200
    assert v1.get("/master").status_code == 403            # verifikator bukan admin
    assert v1.get("/pengguna").status_code == 403
    r = setup["make"]("verifikator2")
    # verifikator2 tidak ditugaskan pada PD 1
    assert r.get(f"/verifikasi/ranwal/{setup['pd']}").status_code == 403
    assert r.get(f"/verifikasi/ranwal/{setup['pd2']}").status_code == 200


def test_login_salah_dan_tanpa_csrf(env, app_client):
    r = app_client.post("/login", data={"username": "verifikator1", "password": "salah"})
    assert r.status_code == 401
    app_client.post("/login", data={"username": "verifikator1", "password": "UjiCoba2028!"})
    r = app_client.post("/sesi/1/jalankan", data={})
    assert r.status_code == 403 and "CSRF" in r.text


def test_admin_kelola_perangkat_daerah(setup):
    a = setup["admin"]
    r = a.post("/master/perangkat_daerah/baru", data={"kode": "UJI-99", "nama": "[DATA UJI] PD Baru"})
    assert r.status_code == 303
    pid = get_db().scalar("SELECT id FROM perangkat_daerah WHERE kode = 'UJI-99'")
    assert pid
    assert a.post(f"/master/perangkat_daerah/{pid}/status").status_code == 303
    assert get_db().scalar("SELECT is_active FROM perangkat_daerah WHERE id = ?", [pid]) == 0
    r = a.get("/master/perangkat_daerah/ekspor?format=csv")
    assert r.status_code == 200 and "UJI-99" in r.text


def test_sembilan_berkas_diunggah_dan_dibaca(setup):
    out = full_upload(setup)
    assert out["ok"], out
    rows = get_db().all("SELECT v.status_baca FROM versi_dokumen v JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id WHERE d.pd_id = ?", [setup["pd"]])
    assert len(rows) == 9
    assert all(r["status_baca"] == "terbaca" for r in rows), [r["status_baca"] for r in rows]
    r = setup["v1"].get(f"/verifikasi/ranwal/{setup['pd']}")
    assert "9 dari 9" in r.text


def test_pemeriksaan_otomatis_skenario(setup):
    full_upload(setup)
    sid = session_id(setup["pd"])
    run(setup["v1"], sid)
    fs = findings(sid)
    by_rule = {}
    for f in fs:
        by_rule.setdefault(f["rule_kode"], []).append(f)
    # Target Renstra berbeda dengan target Renja/T-C.33 (2028: 80 vs 75)
    t = by_rule.get("TC33-04")
    assert t and t[0]["nilai_berkas"] == "80" and t[0]["nilai_acuan"] == "75" and t[0]["status_hasil"] == "Perlu Klarifikasi"
    # Target 2027 T-C.30 (72) vs Renja 2027 (70)
    assert any(f["nilai_berkas"] == "72" and f["nilai_acuan"] == "70" for f in by_rule.get("TC30-05", []))
    # Total pendanaan berbeda antartabel
    p = by_rule.get("PD-02")
    assert p and p[0]["status_hasil"] == "Tidak Sesuai" and p[0]["selisih"]
    # Indikator sama, satuan berbeda (Persen vs %) diperlakukan setara; Buah vs Unit berbeda
    s = by_rule.get("TC29-07")
    assert s and any("Buah" in (f["nilai_berkas"] or "") for f in s)
    # Penjumlahan antarlevel
    assert by_rule.get("TC33-07")
    # Draft Renja: penulisan tahun & placeholder
    assert by_rule.get("DR-02") and by_rule.get("DR-04")
    # Semua temuan sistem masih draft (belum keputusan resmi)
    assert all(f["status_validasi"] == "draft" for f in fs)
    # Setiap temuan punya bukti dengan referensi sumber
    ev = get_db().all("SELECT * FROM finding_evidence WHERE finding_id = ?", [t[0]["id"]])
    assert any(e["sel"] == "E6" and e["sheet"] == "T-C.33" for e in ev)
    assert any(e["nama_berkas"] == "renstra.xlsx" for e in ev)
    # Workspace tampil
    r = setup["v1"].get(f"/sesi/{sid}?temuan={t[0]['id']}")
    assert r.status_code == 200 and "Persandingan nilai" in r.text
    assert setup["v1"].get(f"/sesi/{sid}/persandingan").status_code == 200


def test_dokumen_acuan_belum_tersedia(setup):
    items = {"TC33": ("tc33.xlsx", D.tc33())}
    upload_pd(setup["v1"], setup["pd"], items)
    process_pending()
    sid = session_id(setup["pd"])
    run(setup["v1"], sid)
    assert result_status(sid, "TC33-04") == "Belum Dapat Diverifikasi"
    assert not findings(sid, rule_id=get_db().scalar("SELECT id FROM verification_rules WHERE kode = 'TC33-04'"))
    # berkas lain belum ada -> kelengkapan tidak sesuai
    assert result_status(sid, "UM-01") == "Tidak Sesuai"


def test_dokumen_tidak_dapat_dibaca_terdeteksi(setup):
    r = setup["v1"].tc.post(f"/verifikasi/ranwal/{setup['pd']}/unggah", data={"csrf_token": setup["v1"].csrf, "slot": ["DRAFT_RENJA"]},
                            files=[("berkas", ("kosong.pdf", D.blank_pdf(), "application/pdf"))],
                            headers={"Accept": "application/json", "X-Requested-With": "fetch"})
    assert r.status_code == 200
    process_pending()
    sid = session_id(setup["pd"])
    run(setup["v1"], sid)
    f = [x for x in findings(sid) if x["rule_kode"] == "UM-02"]
    assert f and "tidak dapat dibaca" in f[0]["uraian"]
    assert result_status(sid, "DR-01") == "Belum Dapat Diverifikasi"


def test_berita_acara_ditolak_sebelum_validasi(setup):
    full_upload(setup)
    sid = session_id(setup["pd"])
    run(setup["v1"], sid)
    r = setup["v1"].post(f"/sesi/{sid}/ba")
    assert r.status_code == 303
    assert get_db().scalar("SELECT COUNT(*) FROM berita_acara") == 0
    r = setup["v1"].post(f"/sesi/{sid}/finalisasi")
    assert get_db().scalar("SELECT status FROM verification_sessions WHERE id = ?", [sid]) == "Sedang Diperiksa"


def test_revisi_memperbaiki_temuan_dan_ba(setup):
    full_upload(setup)
    sid = session_id(setup["pd"])
    v1 = setup["v1"]
    run(v1, sid)
    fs = findings(sid, status_validasi="draft")
    target = next(f for f in fs if f["rule_kode"] == "TC33-07")
    # konfirmasi semua temuan
    r = v1.post(f"/sesi/{sid}/temuan-massal", data={"aksi": "konfirmasi", "ids": [str(f["id"]) for f in fs]})
    assert r.status_code == 303
    assert not findings(sid, status_validasi="draft")
    r = v1.post(f"/sesi/{sid}/finalisasi")
    assert get_db().scalar("SELECT status FROM verification_sessions WHERE id = ?", [sid]) == "Memerlukan Perbaikan"
    # BA setelah validasi
    r = v1.post(f"/sesi/{sid}/ba")
    bid = get_db().scalar("SELECT id FROM berita_acara WHERE session_id = ?", [sid])
    assert bid
    assert v1.get(f"/ba/{bid}/docx").content[:2] == b"PK"
    assert v1.get(f"/ba/{bid}/pdf").content[:5] == b"%PDF-"
    # unggah revisi T-C.33 yang memperbaiki penjumlahan
    upload_pd(v1, setup["pd"], {"TC33": ("TC33_revisi.xlsx", D.tc33(fixed=True))})
    assert get_db().scalar("SELECT status FROM verification_sessions WHERE id = ?", [sid]) == "Dalam Proses Perbaikan"
    process_pending()
    run(v1, sid)
    f = get_db().one("SELECT * FROM findings WHERE id = ?", [target["id"]])
    assert f["terdeteksi_ulang"] == 0
    assert f["status_tindak_lanjut"] == "Sudah Ditindaklanjuti"
    assert get_db().scalar("SELECT status FROM verification_sessions WHERE id = ?", [sid]) == "Pemeriksaan Ulang"
    # riwayat versi tetap tersimpan
    assert get_db().scalar("SELECT COUNT(*) FROM versi_dokumen v JOIN dokumen_perangkat_daerah d ON d.id = v.dokumen_id "
                           "JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id WHERE j.kode = 'TC33'") == 2
    vid = get_db().scalar("SELECT versi_terkini_id FROM dokumen_perangkat_daerah d JOIN jenis_dokumen j ON j.id = d.jenis_dokumen_id WHERE j.kode = 'TC33'")
    r = v1.get(f"/versi/{vid}/banding")
    assert r.status_code == 200 and "Diubah" in r.text
    # temuan yang masih ada setelah revisi -> Belum Memenuhi Rekomendasi
    still = get_db().one("SELECT * FROM findings f JOIN verification_rules r ON r.id = f.rule_id WHERE f.session_id = ? AND r.kode = 'PD-02'", [sid])
    assert still["status_tindak_lanjut"] == "Belum Memenuhi Rekomendasi"


def test_alur_persetujuan_ba_supervisor(setup):
    full_upload(setup)
    sid = session_id(setup["pd"])
    v1 = setup["v1"]
    run(v1, sid)
    fs = findings(sid, status_validasi="draft")
    v1.post(f"/sesi/{sid}/temuan-massal", data={"aksi": "tolak", "catatan": "uji: ditolak", "ids": [str(f["id"]) for f in fs]})
    v1.post(f"/sesi/{sid}/finalisasi")
    assert get_db().scalar("SELECT status FROM verification_sessions WHERE id = ?", [sid]) == "Selesai Diverifikasi"
    v1.post(f"/sesi/{sid}/ba")
    bid = get_db().scalar("SELECT id FROM berita_acara WHERE session_id = ?", [sid])
    r = v1.post(f"/ba/{bid}/ajukan")
    assert get_db().scalar("SELECT status FROM berita_acara WHERE id = ?", [bid]) == "draft"   # nomor/kesimpulan belum ada
    data = {"nomor": "000/UJI/2027", "tanggal": "2027-03-01", "waktu": "09.00", "tempat": "Ruang Rapat", "kesimpulan": "Dokumen dinyatakan SESUAI.",
            "ttd_pihak_0": "Tim Verifikator", "ttd_nama_0": "Verifikator Uji", "dasar": "Renstra uji"}
    v1.post(f"/ba/{bid}", data=data)
    v1.post(f"/ba/{bid}/ajukan")
    assert get_db().scalar("SELECT status FROM berita_acara WHERE id = ?", [bid]) == "diajukan"
    # verifikator tidak boleh menyetujui
    assert v1.post(f"/ba/{bid}/setujui").status_code == 403
    sup = setup["make"]("supervisor1")
    sup.post(f"/ba/{bid}/setujui")
    b = get_db().one("SELECT * FROM berita_acara WHERE id = ?", [bid])
    assert b["status"] == "disetujui" and b["terkunci"] == 1
    # setelah terkunci tidak dapat diedit
    v1.post(f"/ba/{bid}", data={**data, "kesimpulan": "ubah"})
    assert get_db().scalar("SELECT versi_terkini FROM berita_acara WHERE id = ?", [bid]) == 2
    sup.post(f"/sesi/{sid}/setujui")
    s = get_db().one("SELECT * FROM verification_sessions WHERE id = ?", [sid])
    assert s["status"] == "Difinalisasi" and s["terkunci"] == 1
    # sesi terkunci: tidak bisa periksa ulang
    r = v1.tc.post(f"/sesi/{sid}/jalankan", data={"csrf_token": v1.csrf}, headers={"Accept": "application/json"})
    assert r.status_code == 400
    # audit trail tercatat
    aksi = {r["aksi"] for r in get_db().all("SELECT aksi FROM activity_logs")}
    assert {"login", "unggah_berkas", "jalankan_pemeriksaan", "temuan_tolak", "finalisasi_pemeriksaan", "buat_ba", "setujui_ba", "setujui_finalisasi"} <= aksi


def test_halaman_utama_dapat_dibuka(setup):
    full_upload(setup)
    sid = session_id(setup["pd"])
    run(setup["v1"], sid)
    a = setup["admin"]
    for url in ["/", "/master", "/master/verification_rules", "/master/jenis_dokumen/1", "/acuan", "/verifikasi/ranwal", "/hasil", "/hasil?tab=sistem",
                "/tindak-lanjut", "/ba", "/laporan", "/pengguna", "/pengaturan", "/log", f"/sesi/{sid}", f"/sesi/{sid}?view=aturan",
                f"/sesi/{sid}?doc=TC33", f"/sesi/{sid}?doc=TC33&mode=banding", "/acuan/1", "/acuan/1/preview?partial=1"]:
        r = a.get(url)
        assert r.status_code == 200, (url, r.status_code, r.text[:300])
    vid = get_db().scalar("SELECT id FROM versi_dokumen LIMIT 1")
    for url in [f"/versi/{vid}/preview", f"/versi/{vid}/data", f"/versi/{vid}/data?semua=1"]:
        assert a.get(url).status_code == 200
    assert a.get("/laporan?ekspor=xlsx").content[:2] == b"PK"
