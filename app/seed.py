"""Data awal sistem (bukan data resmi): peran, jenis dokumen, tahapan, kriteria, template.

Profil parser dan aturan pemeriksaan di bawah adalah KONFIGURASI BAWAAN yang dapat diubah
administrator melalui menu Master Data/Pengaturan tanpa mengubah kode program.
Tidak ada data Perangkat Daerah, nomenklatur, atau indikator resmi yang dikarang di sini.
"""
from __future__ import annotations

import secrets

from .db import dumps, get_db, now
from .security import hash_password

# ----------------------------------------------------------------- pola header
NON_RP = ["\\brp\\b", "pagu", "anggaran", "dana", "biaya"]


def _target(y: int, extra_excl=None) -> dict:
    return {"cari": [f"(target|kinerja|sasaran).*{y}", f"{y}.*\\b(k|kinerja|target)\\b", f"^{y}$", f"tahun {y}$"],
            "kecuali": ["realisasi", "tingkat capaian", "kondisi awal", "capaian.*tahun lalu"] + (extra_excl or []),
            "kecuali_akhir": NON_RP}


def _pagu(y: int) -> dict:
    return {"cari": [f"{y}.*\\brp\\b", f"(pagu|anggaran|dana|biaya).*{y}", f"{y}.*(pagu|anggaran)"],
            "kecuali": ["realisasi", "capaian", "tingkat"], "kecuali_akhir": ["^k$", "kinerja", "target"]}


KODE = {"cari": ["^kode\\b", "\\bkode\\b"], "kecuali": ["indikator"]}
KODE_DOKUMEN = {"cari": ["^kode\\b", "\\bkode\\b"], "kecuali": ["indikator", "rekening"]}
URAIAN = {"cari": ["urusan.*program|program.*kegiatan|nomenklatur|^uraian|\\buraian\\b|^program\\b|^kegiatan\\b|sub ?kegiatan$"],
          "kecuali": ["indikator", "kode", "target", "pagu", "capaian", "realisasi", "lokasi", "lokus", "sumber", "kelompok"]}
INDIKATOR = {"cari": ["indikator"], "kecuali": ["kode", "definisi", "satuan", "rumus", "sumber"]}
SATUAN = {"cari": ["satuan"]}
LOKUS = {"cari": ["lokasi|lokus"]}
SUMBER_DANA = {"cari": ["sumber.*dana|sumber.*pendanaan|sumber.*anggaran"]}
KELOMPOK = {"cari": ["kelompok.*sasaran|sasaran.*kelompok|penerima manfaat"]}
KETERANGAN = {"cari": ["keterangan|catatan"]}

LEVEL_SEGMEN = {"1": "urusan", "2": "bidang", "3": "program", "5": "kegiatan", "6": "subkegiatan"}

PROFILES = {
    "TC29": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "target_2026": _target(2026), "realisasi_2026": {"cari": ["realisasi.*2026", "2026.*realisasi"], "kecuali_akhir": NON_RP},
        "capaian_2026": {"cari": ["tingkat capaian", "capaian.*2026", "2026.*capaian", "capaian.*%"], "kecuali_akhir": NON_RP, "kecuali": ["^target"]},
        "target_2027": _target(2027), "pagu_2026": _pagu(2026), "pagu_2027": _pagu(2027),
        "keterangan": KETERANGAN}},
    "TC30": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "capaian_2026": {"cari": ["capaian.*2026", "realisasi.*2026", "2026.*capaian"], "kecuali_akhir": NON_RP},
        "target_2026": _target(2026), "target_2027": _target(2027), "target_2028": _target(2028), "target_2029": _target(2029),
        "pagu_2028": _pagu(2028), "pagu_2029": _pagu(2029)}},
    "TC31": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "min_field_terpetakan": 1, "fields": {
        "kode": KODE, "uraian": {"cari": ["uraian|permasalahan|isu|usulan|program|kegiatan|rumusan|hasil evaluasi"], "kecuali": ["kode", "indikator", "target", "pagu"]},
        "indikator": INDIKATOR, "satuan": SATUAN, "target_2028": _target(2028), "pagu_2028": _pagu(2028),
        "lokus": LOKUS, "keterangan": KETERANGAN}},
    "TC32": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "min_field_terpetakan": 1, "fields": {
        "kode": KODE, "uraian": {"cari": ["uraian|usulan|program|kegiatan|rumusan|permasalahan"], "kecuali": ["kode", "indikator", "target", "pagu", "lokasi"]},
        "indikator": INDIKATOR, "satuan": SATUAN, "target_2028": _target(2028), "pagu_2028": _pagu(2028),
        "lokus": LOKUS, "sumber_dana": SUMBER_DANA, "keterangan": KETERANGAN}},
    "TC33": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "target_2028": _target(2028), "pagu_2028": _pagu(2028), "lokus": LOKUS, "sumber_dana": SUMBER_DANA,
        "kelompok_sasaran": KELOMPOK, "target_2029": _target(2029), "pagu_2029": _pagu(2029), "keterangan": KETERANGAN}},
    "TUJUAN_SASARAN": {"mode": "tabel", "level_bawaan": "sasaran", "fields": {
        "tujuan": {"cari": ["^tujuan|\\btujuan\\b"], "kecuali": ["indikator", "target"]},
        "sasaran": {"cari": ["^sasaran|\\bsasaran\\b"], "kecuali": ["indikator", "target", "kelompok"]},
        "indikator": INDIKATOR, "satuan": SATUAN, "target_2028": _target(2028), "keterangan": KETERANGAN}},
    "PENDANAAN_SDM": {"mode": "tabel", "level_bawaan": "rincian", "min_field_terpetakan": 2, "fields": {
        "uraian": {"cari": ["uraian|program|jenis|komponen|unit kerja|bidang"], "kecuali": ["kode", "pagu", "anggaran", "jumlah pegawai"]},
        "pagu_2028": {"cari": ["pagu|anggaran|pendanaan|\\brp\\b|dana|belanja"], "kecuali": ["sumber"]},
        "jumlah_pegawai": {"cari": ["pegawai|sdm|asn|pns|pppk|personil|personel"]},
        "keterangan": KETERANGAN}},
    "IKU_IKI": {"mode": "tabel", "level_bawaan": "iku", "fields": {
        "level": {"cari": ["^jenis|^level|iku.*iki|kategori"], "kecuali": ["indikator kinerja$"]},
        "indikator": {"cari": ["indikator"], "kecuali": ["definisi", "rumus", "satuan", "sumber", "^jenis", "kategori"]},
        "satuan": SATUAN,
        "definisi_operasional": {"cari": ["definisi|penjelasan"]},
        "rumus": {"cari": ["rumus|formula|cara (pengukuran|perhitungan)|metode"]},
        "sumber_data": {"cari": ["sumber data|sumber"]},
        "target_2028": _target(2028),
        "penanggung_jawab": {"cari": ["penanggung jawab|pj\\b|pic"]}}},
    "DRAFT_RENJA": {"mode": "narasi", "fields": {}},
    # ---- dokumen acuan
    "RENSTRA": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "tujuan": {"cari": ["^tujuan$"]}, "sasaran": {"cari": ["^sasaran$"]},
        **{f"target_{y}": _target(y) for y in range(2025, 2030)}, **{f"pagu_{y}": _pagu(y) for y in range(2025, 2030)}}},
    "RENJA_2027": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "target_2027": _target(2027), "pagu_2027": _pagu(2027), "target_2028": _target(2028), "pagu_2028": _pagu(2028)}},
    "RPJMD": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "tujuan": {"cari": ["^tujuan$"]}, "sasaran": {"cari": ["^sasaran$"]}, "target_2028": _target(2028)}},
    "RKPD": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "satuan": SATUAN,
        "target_2028": _target(2028), "pagu_2028": _pagu(2028), "prioritas": {"cari": ["prioritas"]}}},
    "PEDOMAN_RENJA": {"mode": "narasi", "fields": {}},
    "NOMENKLATUR": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "fields": {"kode": KODE, "uraian": URAIAN}},
    "PEDOMAN_INDIKATOR": {"mode": "tabel", "fields": {
        "indikator": INDIKATOR, "satuan": SATUAN, "definisi_operasional": {"cari": ["definisi"]}, "rumus": {"cari": ["rumus|formula"]}}},
    "DOK_PRIORITAS": {"mode": "tabel", "level_segmen": LEVEL_SEGMEN, "min_field_terpetakan": 1, "fields": {
        "kode": KODE, "uraian": URAIAN, "indikator": INDIKATOR, "keterangan": KETERANGAN}},
    "LAINNYA": {"mode": "narasi", "fields": {}},
}

JENIS_PD = [
    ("TC29", "Matriks T-C.29"), ("TC30", "Matriks T-C.30"), ("TC31", "Matriks T-C.31"), ("TC32", "Matriks T-C.32"),
    ("TC33", "Matriks T-C.33"), ("TUJUAN_SASARAN", "Tabel Tujuan dan Sasaran"),
    ("PENDANAAN_SDM", "Tabel Rekapitulasi Pendanaan dan SDM"), ("IKU_IKI", "Tabel IKU–IKI"),
    ("DRAFT_RENJA", "Draft Dokumen Renja PD"),
]
JENIS_ACUAN = [
    ("RENSTRA", "Renstra Perangkat Daerah 2025–2029 (beserta perubahan)"),
    ("RENJA_2027", "Renja Perangkat Daerah Tahun 2027"),
    ("RPJMD", "RPJMD Kabupaten Lumajang 2025–2029"),
    ("RKPD", "RKPD (sesuai tahapan)"),
    ("PEDOMAN_RENJA", "Pedoman Penyusunan Renja PD Tahun 2028"),
    ("NOMENKLATUR", "Master Nomenklatur Program/Kegiatan/Subkegiatan"),
    ("PEDOMAN_INDIKATOR", "Pedoman dan Ketentuan Indikator Kinerja"),
    ("DOK_PRIORITAS", "Dokumen Prioritas (SPM, Rakortekbang, prioritas lain)"),
    ("LAINNYA", "Dokumen Pendukung Lainnya"),
]

SISTEMATIKA = [
    {"label": "BAB I Pendahuluan", "pola": "bab\\s*i\\b.*pendahuluan|^pendahuluan$"},
    {"label": "BAB II Hasil Evaluasi Renja PD Tahun Lalu", "pola": "bab\\s*ii\\b|evaluasi.*renja"},
    {"label": "BAB III Tujuan dan Sasaran PD", "pola": "bab\\s*iii\\b|tujuan dan sasaran"},
    {"label": "BAB IV Rencana Kerja dan Pendanaan PD", "pola": "bab\\s*iv\\b|rencana kerja dan pendanaan"},
    {"label": "BAB V Penutup", "pola": "bab\\s*v\\b|^penutup$"},
]


def _r(kode, nama, grup, tipe, par, kep="mayor", kat="konsistensi", rek=None, urut=0):
    return {"kode": kode, "nama": nama, "grup": grup, "tipe": tipe, "parameter": par, "keparahan": kep,
            "kategori_kode": kat, "rekomendasi": rek, "urutan": urut}


K_KODE_IND = ["kode", "indikator"]
RULES = [
    _r("UM-01", "Kelengkapan berkas wajib", "UMUM", "kelengkapan_berkas", {}, "kritis", "kelengkapan",
       "Lengkapi seluruh berkas wajib sesuai daftar.", 1),
    _r("UM-02", "Keterbacaan berkas", "UMUM", "keterbacaan", {}, "kritis", "administrasi",
       "Unggah ulang berkas dalam format yang dapat dibaca (bukan hasil pindaian buram, tanpa sel rusak).", 2),
    # T-C.29
    _r("TC29-01", "Kelengkapan elemen data T-C.29", "TC29", "kolom_wajib",
       {"dokumen": "TC29", "fields": ["kode", "uraian", "indikator", "satuan", "target_2026", "realisasi_2026"], "level": ["program", "kegiatan", "subkegiatan"]},
       "minor", "kelengkapan", "Lengkapi elemen data yang kosong pada baris terkait.", 10),
    _r("TC29-02", "Kesesuaian nomenklatur T-C.29 dengan master nomenklatur", "TC29", "nomenklatur_master",
       {"dokumen": "TC29", "levels": ["program", "kegiatan", "subkegiatan"]}, "mayor", "nomenklatur",
       "Sesuaikan kode dan nomenklatur dengan master nomenklatur yang berlaku.", 11),
    _r("TC29-03", "Target 2026 T-C.29 vs Renstra PD", "TC29", "banding_acuan",
       {"dokumen": "TC29", "field": "target_2026", "acuan": "RENSTRA", "field_acuan": "target_2026", "kunci": K_KODE_IND},
       "mayor", "target", "Sesuaikan target Tahun 2026 dengan Renstra PD atau lampirkan dasar perubahan yang sah.", 12),
    _r("TC29-04", "Target 2027 T-C.29 vs Renja 2027", "TC29", "banding_acuan",
       {"dokumen": "TC29", "field": "target_2027", "acuan": "RENJA_2027", "field_acuan": "target_2027", "kunci": K_KODE_IND},
       "mayor", "target", "Sesuaikan target Tahun 2027 dengan Renja PD Tahun 2027.", 13),
    _r("TC29-05", "Ketepatan perhitungan tingkat capaian 2026", "TC29", "hitung_capaian",
       {"dokumen": "TC29", "realisasi": "realisasi_2026", "target": "target_2026", "capaian": "capaian_2026", "toleransi": 0.5},
       "mayor", "perhitungan", "Perbaiki perhitungan tingkat capaian = realisasi ÷ target × 100%.", 14),
    _r("TC29-06", "Realisasi 2026 T-C.29 vs capaian 2026 T-C.30", "TC29", "banding_antarberkas",
       {"dokumen": "TC29", "field": "realisasi_2026", "pembanding": "TC30", "field_pembanding": "capaian_2026", "kunci": K_KODE_IND, "cek_satuan": True},
       "mayor", "konsistensi", "Samakan data capaian/realisasi Tahun 2026 antara T-C.29 dan T-C.30.", 15),
    _r("TC29-07", "Konsistensi satuan indikator T-C.29 vs T-C.30", "TC29", "konsistensi_satuan",
       {"dokumen": "TC29", "pembanding": "TC30", "kunci": K_KODE_IND}, "minor", "satuan",
       "Gunakan satuan indikator yang sama untuk indikator yang sama.", 16),
    _r("TC29-08", "Kewajaran tingkat capaian", "TC29", "kewajaran",
       {"dokumen": "TC29", "field": "capaian_2026", "min": 0, "max": 150}, "minor", "kewajaran",
       "Klarifikasi capaian di luar rentang wajar (0–150%) beserta penjelasannya.", 17),
    # T-C.30
    _r("TC30-01", "Kelengkapan elemen data T-C.30", "TC30", "kolom_wajib",
       {"dokumen": "TC30", "fields": ["kode", "uraian", "indikator", "satuan", "target_2028"], "level": ["program", "kegiatan", "subkegiatan"]},
       "minor", "kelengkapan", "Lengkapi elemen data yang kosong.", 20),
    *[_r(f"TC30-0{i+2}", f"Target {y} T-C.30 vs Renstra PD", "TC30", "banding_acuan",
         {"dokumen": "TC30", "field": f"target_{y}", "acuan": "RENSTRA", "field_acuan": f"target_{y}", "kunci": K_KODE_IND},
         "mayor", "target", f"Sesuaikan target Tahun {y} dengan Renstra PD atau lampirkan dasar perubahan kebijakan yang sah.", 21 + i)
      for i, y in enumerate([2026, 2028, 2029])],
    _r("TC30-05", "Target 2027 T-C.30 vs Renja 2027", "TC30", "banding_acuan",
       {"dokumen": "TC30", "field": "target_2027", "acuan": "RENJA_2027", "field_acuan": "target_2027", "kunci": K_KODE_IND},
       "mayor", "target", "Sesuaikan target Tahun 2027 dengan Renja PD Tahun 2027.", 25),
    _r("TC30-06", "Target 2028 T-C.30 vs T-C.33 (indikator & level sama)", "TC30", "banding_antarberkas",
       {"dokumen": "TC30", "field": "target_2028", "pembanding": "TC33", "field_pembanding": "target_2028", "kunci": K_KODE_IND, "cek_satuan": True},
       "mayor", "konsistensi", "Samakan target Tahun 2028 antara T-C.30 dan T-C.33.", 26),
    _r("TC30-07", "Konsistensi satuan T-C.30 vs Renstra", "TC30", "konsistensi_satuan",
       {"dokumen": "TC30", "acuan": "RENSTRA", "kunci": K_KODE_IND}, "minor", "satuan", "Gunakan satuan sesuai Renstra PD.", 27),
    # T-C.31 & T-C.32
    _r("TC31-01", "Kelengkapan elemen data T-C.31", "TC31", "kolom_wajib", {"dokumen": "TC31", "fields": ["uraian"]},
       "minor", "kelengkapan", "Lengkapi elemen data wajib sesuai struktur tabel resmi.", 30),
    _r("TC31-02", "Keterlacakan kode T-C.31 pada Renstra", "TC31", "keberadaan_acuan",
       {"dokumen": "TC31", "acuan": "RENSTRA", "kunci": ["kode"]}, "minor", "keterlacakan",
       "Pastikan program/kegiatan dapat ditelusuri pada Renstra PD.", 31),
    _r("TC32-01", "Kelengkapan elemen data T-C.32", "TC32", "kolom_wajib", {"dokumen": "TC32", "fields": ["uraian"]},
       "minor", "kelengkapan", "Lengkapi elemen data wajib sesuai struktur tabel resmi.", 35),
    _r("TC32-02", "Keterlacakan usulan T-C.32 pada Renstra", "TC32", "keberadaan_acuan",
       {"dokumen": "TC32", "acuan": "RENSTRA", "kunci": ["kode"]}, "minor", "keterlacakan",
       "Pastikan usulan dapat ditelusuri pada dokumen sumber.", 36),
    _r("TC32-03", "Validitas lokus T-C.32", "TC32", "lokus_master", {"dokumen": "TC32", "field": "lokus"},
       "minor", "lokus", "Gunakan nama kecamatan/desa/kelurahan sesuai master wilayah.", 37),
    # T-C.33
    _r("TC33-01", "Format kode program/kegiatan/subkegiatan", "TC33", "format_kode",
       {"dokumen": "TC33", "pola": "^\\d+(\\.[0-9A-Za-z]+)*$"}, "minor", "nomenklatur", "Perbaiki penulisan kode.", 40),
    _r("TC33-02", "Kesesuaian nomenklatur T-C.33 dengan master", "TC33", "nomenklatur_master",
       {"dokumen": "TC33", "levels": ["program", "kegiatan", "subkegiatan"]}, "mayor", "nomenklatur",
       "Sesuaikan kode dan nomenklatur dengan master nomenklatur yang berlaku.", 41),
    _r("TC33-03", "Keberadaan program/kegiatan/subkegiatan pada Renstra", "TC33", "keberadaan_acuan",
       {"dokumen": "TC33", "acuan": "RENSTRA", "kunci": ["kode"], "levels": ["program", "kegiatan", "subkegiatan"]},
       "mayor", "keterlacakan", "Pastikan program/kegiatan/subkegiatan tercantum di Renstra PD atau sertakan dasar perubahan kebijakan.", 42),
    _r("TC33-04", "Target 2028 T-C.33 vs Renstra PD", "TC33", "banding_acuan",
       {"dokumen": "TC33", "field": "target_2028", "acuan": "RENSTRA", "field_acuan": "target_2028", "kunci": K_KODE_IND,
        "status_selisih": "Perlu Klarifikasi"},
       "mayor", "target", "Selaraskan target 2028 dengan Renstra PD, atau lampirkan dasar perubahan kebijakan yang sah.", 43),
    _r("TC33-05", "Konsistensi satuan T-C.33 vs Renstra", "TC33", "konsistensi_satuan",
       {"dokumen": "TC33", "acuan": "RENSTRA", "kunci": K_KODE_IND}, "minor", "satuan", "Gunakan satuan sesuai Renstra PD.", 44),
    _r("TC33-06", "Pagu indikatif 2028 vs RKPD", "TC33", "banding_acuan",
       {"dokumen": "TC33", "field": "pagu_2028", "acuan": "RKPD", "field_acuan": "pagu_2028", "kunci": ["kode"], "toleransi": 1},
       "mayor", "pendanaan", "Sesuaikan pagu indikatif dengan dokumen acuan yang berlaku pada tahapan ini.", 45),
    _r("TC33-07", "Ketepatan total & konsistensi pendanaan antarlevel", "TC33", "jumlah_hierarki",
       {"dokumen": "TC33", "field": "pagu_2028", "toleransi": 1}, "kritis", "perhitungan",
       "Perbaiki penjumlahan pagu agar program = Σ kegiatan = Σ subkegiatan.", 46),
    _r("TC33-08", "Kelengkapan lokus, sumber dana, kelompok sasaran", "TC33", "kolom_wajib",
       {"dokumen": "TC33", "fields": ["indikator", "satuan", "target_2028", "pagu_2028", "lokus", "sumber_dana", "kelompok_sasaran"], "level": ["subkegiatan"]},
       "mayor", "kelengkapan", "Lengkapi lokus pelaksanaan, sumber pendanaan, dan kelompok sasaran pada setiap subkegiatan.", 47),
    _r("TC33-09", "Validitas lokus pelaksanaan", "TC33", "lokus_master", {"dokumen": "TC33", "field": "lokus"},
       "minor", "lokus", "Gunakan nama kecamatan/desa/kelurahan sesuai master wilayah.", 48),
    _r("TC33-10", "Duplikasi program/kegiatan/subkegiatan", "TC33", "duplikasi",
       {"dokumen": "TC33", "kunci": K_KODE_IND}, "mayor", "duplikasi", "Hapus atau gabungkan baris duplikat.", 49),
    _r("TC33-11", "Perubahan terhadap tahapan sebelumnya", "TC33", "perubahan_antartahapan",
       {"dokumen": "TC33", "fields": ["uraian", "target_2028", "pagu_2028", "lokus", "satuan"]}, "minor", "perubahan",
       "Konfirmasi dasar perubahan target, penambahan, atau pengurangan subkegiatan dibanding tahapan sebelumnya.", 50),
    _r("TC33-12", "Keterakomodasian SPM/Rakortekbang/prioritas", "TC33", "keterakomodasian",
       {"dokumen": "TC33", "acuan": "DOK_PRIORITAS", "kunci": ["kode"]}, "mayor", "prioritas",
       "Akomodasi kewajiban SPM, hasil Rakortekbang, dan prioritas daerah yang relevan.", 51),
    _r("TC33-13", "Kesesuaian dengan prioritas RKPD", "TC33", "keberadaan_acuan",
       {"dokumen": "TC33", "acuan": "RKPD", "kunci": ["kode"], "levels": ["program"]}, "minor", "prioritas",
       "Pastikan program selaras dengan prioritas pembangunan daerah pada RKPD tahapan berjalan.", 52),
    # Tujuan & Sasaran
    _r("TS-01", "Kelengkapan tabel tujuan dan sasaran", "TUJUAN_SASARAN", "kolom_wajib",
       {"dokumen": "TUJUAN_SASARAN", "fields": ["tujuan", "sasaran", "indikator", "satuan", "target_2028"]}, "mayor", "kelengkapan",
       "Lengkapi rumusan, indikator, satuan, dan target.", 60),
    _r("TS-02", "Rumusan sasaran vs Renstra", "TUJUAN_SASARAN", "banding_teks_acuan",
       {"dokumen": "TUJUAN_SASARAN", "field": "sasaran", "acuan": "RENSTRA", "field_acuan": "sasaran", "ambang": 0.9}, "mayor", "rumusan",
       "Gunakan rumusan sasaran sesuai Renstra PD.", 61),
    _r("TS-03", "Rumusan tujuan vs Renstra", "TUJUAN_SASARAN", "banding_teks_acuan",
       {"dokumen": "TUJUAN_SASARAN", "field": "tujuan", "acuan": "RENSTRA", "field_acuan": "tujuan", "ambang": 0.9}, "mayor", "rumusan",
       "Gunakan rumusan tujuan sesuai Renstra PD.", 62),
    _r("TS-04", "Target 2028 tujuan/sasaran vs Renstra", "TUJUAN_SASARAN", "banding_acuan",
       {"dokumen": "TUJUAN_SASARAN", "field": "target_2028", "acuan": "RENSTRA", "field_acuan": "target_2028", "kunci": ["indikator"]},
       "mayor", "target", "Sesuaikan target 2028 dengan Renstra PD.", 63),
    _r("TS-05", "Target & satuan tujuan/sasaran vs IKU–IKI", "TUJUAN_SASARAN", "banding_antarberkas",
       {"dokumen": "TUJUAN_SASARAN", "field": "target_2028", "pembanding": "IKU_IKI", "field_pembanding": "target_2028", "kunci": ["indikator"], "cek_satuan": True,
        "abaikan_level": True},
       "mayor", "konsistensi", "Samakan target dan satuan indikator yang sama pada Tabel Tujuan-Sasaran dan IKU–IKI.", 64),
    _r("TS-06", "Indikator tujuan/sasaran tercantum di Draft Renja", "TUJUAN_SASARAN", "indikator_di_narasi",
       {"dokumen": "TUJUAN_SASARAN", "field": "indikator", "narasi": "DRAFT_RENJA"}, "minor", "konsistensi",
       "Pastikan indikator tujuan/sasaran diuraikan dalam Draft Dokumen Renja.", 65),
    # Pendanaan & SDM
    _r("PD-01", "Kelengkapan data pendanaan dan SDM", "PENDANAAN_SDM", "kolom_wajib",
       {"dokumen": "PENDANAAN_SDM", "fields": ["uraian", "pagu_2028", "jumlah_pegawai"]}, "mayor", "kelengkapan",
       "Lengkapi data pendanaan dan sumber daya manusia.", 70),
    _r("PD-02", "Total pendanaan vs T-C.33", "PENDANAAN_SDM", "total_antarberkas",
       {"dokumen": "PENDANAAN_SDM", "field": "pagu_2028", "pembanding": "TC33", "field_pembanding": "pagu_2028", "level_pembanding": "program", "toleransi": 1},
       "kritis", "pendanaan", "Samakan total pendanaan dengan total pagu program pada T-C.33 untuk cakupan dan tahun yang sama.", 71),
    _r("PD-03", "Ketepatan penjumlahan tabel pendanaan", "PENDANAAN_SDM", "jumlah_total_baris",
       {"dokumen": "PENDANAAN_SDM", "field": "pagu_2028", "toleransi": 1}, "mayor", "perhitungan",
       "Perbaiki baris jumlah/total agar sama dengan penjumlahan rinciannya.", 72),
    # IKU–IKI
    _r("IK-01", "Kelengkapan IKU–IKI (definisi, rumus, sumber data)", "IKU_IKI", "kolom_wajib",
       {"dokumen": "IKU_IKI", "fields": ["indikator", "satuan", "definisi_operasional", "rumus", "sumber_data", "target_2028"]},
       "mayor", "kelengkapan", "Lengkapi definisi operasional, rumus/metode pengukuran, dan sumber data.", 80),
    _r("IK-02", "Potensi duplikasi indikator", "IKU_IKI", "duplikasi", {"dokumen": "IKU_IKI", "kunci": ["indikator"]},
       "minor", "duplikasi", "Hapus indikator ganda atau bedakan definisinya.", 81),
    _r("IK-03", "Kesesuaian IKU–IKI dengan pedoman indikator", "IKU_IKI", "konsistensi_satuan",
       {"dokumen": "IKU_IKI", "acuan": "PEDOMAN_INDIKATOR", "kunci": ["indikator"], "abaikan_level": True}, "minor", "satuan",
       "Sesuaikan satuan dengan pedoman indikator.", 82),
    _r("IK-04", "Indikator IKU–IKI tercantum di Draft Renja", "IKU_IKI", "indikator_di_narasi",
       {"dokumen": "IKU_IKI", "field": "indikator", "narasi": "DRAFT_RENJA"}, "minor", "konsistensi",
       "Pastikan IKU–IKI diuraikan dalam Draft Dokumen Renja.", 83),
    # Draft Renja
    _r("DR-01", "Kelengkapan sistematika dokumen", "DRAFT_RENJA", "narasi_sistematika",
       {"dokumen": "DRAFT_RENJA", "bagian": SISTEMATIKA}, "kritis", "sistematika",
       "Lengkapi sistematika sesuai pedoman penyusunan Renja.", 90),
    _r("DR-02", "Kesalahan penulisan tahun perencanaan", "DRAFT_RENJA", "narasi_tahun",
       {"dokumen": "DRAFT_RENJA", "tahun": 2028}, "mayor", "penulisan", "Perbaiki penulisan tahun perencanaan menjadi 2028.", 91),
    _r("DR-03", "Penyebutan nama Perangkat Daerah", "DRAFT_RENJA", "narasi_nama_pd", {"dokumen": "DRAFT_RENJA"},
       "minor", "penulisan", "Pastikan nama Perangkat Daerah disebut dengan benar dan konsisten.", 92),
    _r("DR-04", "Bagian dokumen belum terisi", "DRAFT_RENJA", "narasi_placeholder",
       {"dokumen": "DRAFT_RENJA", "pola": ["\\.{5,}", "\\bx{3,}\\b", "\\[\\s*isi", "lorem ipsum", "<\\s*isi", "\\(diisi\\)", "\\bTBD\\b"]},
       "mayor", "kelengkapan", "Lengkapi bagian dokumen yang masih kosong/placeholder.", 93),
    _r("DR-05", "Ketersediaan tabel wajib dalam dokumen", "DRAFT_RENJA", "narasi_tabel_wajib",
       {"dokumen": "DRAFT_RENJA", "tabel": [{"label": f"Tabel T-C.{n}", "pola": f"t\\s*-?\\s*c\\s*\\.?\\s*{n}"} for n in range(29, 34)]},
       "mayor", "kelengkapan", "Muat seluruh tabel wajib di dalam dokumen Renja.", 94),
    _r("DR-06", "Konsistensi total pagu narasi vs T-C.33", "DRAFT_RENJA", "narasi_angka",
       {"dokumen": "DRAFT_RENJA", "pembanding": "TC33", "field_pembanding": "pagu_2028", "level_pembanding": "program"}, "mayor", "konsistensi",
       "Pastikan total pagu yang disebut dalam narasi sama dengan T-C.33.", 95),
    _r("DR-07", "Narasi masih memakai data/tahun sebelumnya", "DRAFT_RENJA", "narasi_tahun_lama",
       {"dokumen": "DRAFT_RENJA", "tahun": 2028}, "minor", "penulisan",
       "Mutakhirkan narasi yang masih merujuk tahun rencana sebelumnya.", 96),
    _r("AI-01", "Analisis substansi narasi (AI, perlu konfirmasi)", "DRAFT_RENJA", "ai_substansi",
       {"dokumen": "DRAFT_RENJA", "fokus": "keterkaitan permasalahan, tujuan, sasaran, strategi, dan rencana intervensi; konsistensi narasi dengan tabel"},
       "mayor", "substansi", None, 99),
]

KATEGORI = [
    ("kelengkapan", "Kelengkapan"), ("administrasi", "Administrasi"), ("nomenklatur", "Nomenklatur"),
    ("target", "Target Kinerja"), ("perhitungan", "Perhitungan"), ("konsistensi", "Konsistensi Antarberkas"),
    ("satuan", "Satuan Indikator"), ("kewajaran", "Kewajaran Data"), ("keterlacakan", "Keterlacakan"),
    ("lokus", "Lokus"), ("pendanaan", "Pendanaan"), ("duplikasi", "Duplikasi"), ("perubahan", "Perubahan Antartahapan"),
    ("prioritas", "Prioritas Pembangunan"), ("rumusan", "Rumusan Tujuan/Sasaran"), ("sistematika", "Sistematika Dokumen"),
    ("penulisan", "Penulisan"), ("substansi", "Substansi"), ("lainnya", "Lainnya"),
]

BA_TEMPLATE = {
    "kop_baris": ["PEMERINTAH KABUPATEN LUMAJANG", "BADAN PERENCANAAN PEMBANGUNAN, RISET DAN INOVASI DAERAH"],
    "kop_alamat": "",
    "judul": "BERITA ACARA VERIFIKASI {tahapan_upper}\nPERANGKAT DAERAH TAHUN 2028",
    "pembuka": ("Pada hari ini {hari}, tanggal {tanggal_teks}, pukul {waktu} WIB, bertempat di {tempat}, "
                "telah dilaksanakan verifikasi {tahapan} Tahun 2028 terhadap {nama_pd} oleh Tim Verifikator "
                "Badan Perencanaan Pembangunan, Riset dan Inovasi Daerah Kabupaten Lumajang, dengan hasil sebagaimana diuraikan di bawah ini."),
    "dasar_pengantar": "Verifikasi dilaksanakan dengan berpedoman pada dokumen acuan sebagai berikut:",
    "ketentuan_tindak_lanjut": ("Perangkat Daerah wajib menindaklanjuti seluruh rekomendasi perbaikan dan menyampaikan kembali "
                                "dokumen hasil perbaikan paling lambat pada batas waktu yang ditetapkan."),
    "penutup": "Demikian Berita Acara ini dibuat dengan sebenarnya untuk dipergunakan sebagaimana mestinya.",
    "opsi_kesimpulan": [
        "Dokumen dinyatakan SESUAI dan dapat dilanjutkan ke tahapan berikutnya.",
        "Dokumen dinyatakan SESUAI DENGAN CATATAN dan wajib memperbaiki temuan sesuai rekomendasi.",
        "Dokumen dinyatakan BELUM SESUAI dan wajib diperbaiki serta diverifikasi ulang.",
    ],
}


def seed_base(verbose: bool = True) -> str | None:
    """Mengisi data sistem minimal. Idempoten. Mengembalikan kata sandi admin awal bila dibuat."""
    db = get_db()
    ts = now()
    for kode, nama in [("admin", "Administrator"), ("verifikator", "Verifikator"), ("supervisor", "Supervisor")]:
        if not db.one("SELECT id FROM roles WHERE kode = ?", [kode]):
            db.insert("roles", {"kode": kode, "nama": nama})
    for i, (kode, nama) in enumerate(JENIS_PD, start=1):
        if not db.one("SELECT id FROM jenis_dokumen WHERE kode = ?", [kode]):
            db.insert("jenis_dokumen", {"kode": kode, "nama": nama, "kategori": "pd", "urutan": i,
                                        "ekstensi": "xls,xlsx,docx,pdf", "is_wajib": 1,
                                        "profil_parser": dumps(PROFILES.get(kode, {})), "created_at": ts})
    for i, (kode, nama) in enumerate(JENIS_ACUAN, start=1):
        if not db.one("SELECT id FROM jenis_dokumen WHERE kode = ?", [kode]):
            db.insert("jenis_dokumen", {"kode": kode, "nama": nama, "kategori": "acuan", "urutan": 100 + i,
                                        "ekstensi": "xls,xlsx,docx,pdf", "is_wajib": 0,
                                        "profil_parser": dumps(PROFILES.get(kode, {})), "created_at": ts})
    if not db.one("SELECT id FROM tahun_perencanaan WHERE tahun = 2028"):
        tid = db.insert("tahun_perencanaan", {"tahun": 2028, "nama": "Renja Perangkat Daerah Tahun 2028", "created_at": ts})
        for urut, (kode, nama) in enumerate([("RANWAL", "Rancangan Awal Renja PD"), ("RANCANGAN", "Rancangan Renja PD"),
                                             ("RANKHIR", "Rancangan Akhir Renja PD")], start=1):
            db.insert("tahapan_verifikasi", {"tahun_id": tid, "kode": kode, "nama": nama, "urutan": urut, "created_at": ts})
    for kode, nama in KATEGORI:
        if not db.one("SELECT id FROM kategori_temuan WHERE kode = ?", [kode]):
            db.insert("kategori_temuan", {"kode": kode, "nama": nama, "created_at": ts})
    for kode, nama, ket, bobot in [
        ("kritis", "Kritis", "Kesalahan substantif yang menghambat finalisasi.", 3),
        ("mayor", "Mayor", "Kesalahan yang memengaruhi konsistensi dan kualitas dokumen.", 2),
        ("minor", "Minor", "Kesalahan administratif atau teknis yang tidak mengubah substansi utama.", 1),
    ]:
        if not db.one("SELECT id FROM tingkat_keparahan WHERE kode = ?", [kode]):
            db.insert("tingkat_keparahan", {"kode": kode, "nama": nama, "keterangan": ket, "bobot": bobot, "created_at": ts})
    for r in RULES:
        if not db.one("SELECT id FROM verification_rules WHERE kode = ?", [r["kode"]]):
            db.insert("verification_rules", {**r, "parameter": dumps(r["parameter"]), "created_at": ts})
    if not db.one("SELECT id FROM document_templates WHERE kode = 'BA_VERIFIKASI_RENJA'"):
        db.insert("document_templates", {"kode": "BA_VERIFIKASI_RENJA", "nama": "Berita Acara Verifikasi Renja PD",
                                         "jenis": "berita_acara", "konten": dumps(BA_TEMPLATE), "created_at": ts})
    defaults = {"nama_instansi": "Pemerintah Kabupaten Lumajang",
                "nama_unit": "Badan Perencanaan Pembangunan, Riset dan Inovasi Daerah",
                "tahun_aktif": "2028", "logo_path": "", "ai_aktif": "0", "ai_izin_kirim_dokumen": "0",
                "ai_maks_karakter": "40000", "ambang_kemiripan": "0.82", "format_nomor_ba": "000/{urut}/427.xx/2027"}
    for k, v in defaults.items():
        if not db.one("SELECT kunci FROM settings WHERE kunci = ?", [k]):
            db.execute("INSERT INTO settings (kunci, nilai, updated_at) VALUES (?, ?, ?)", [k, v, ts])

    created_pw = None
    if not db.one("SELECT id FROM users WHERE username = 'admin'"):
        from . import config

        created_pw = config.settings.initial_admin_password or secrets.token_urlsafe(12)
        uid = db.insert("users", {"username": "admin", "nama_lengkap": "Administrator Sistem",
                                  "password_hash": hash_password(created_pw), "must_change_password": 1, "created_at": ts})
        rid = db.scalar("SELECT id FROM roles WHERE kode = 'admin'")
        db.execute("INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)", [uid, rid])
        if verbose:
            print("=" * 60)
            print("Akun administrator awal dibuat.")
            print("  Nama pengguna : admin")
            print(f"  Kata sandi    : {created_pw}")
            print("Segera ganti kata sandi setelah login pertama.")
            print("=" * 60)
    return created_pw


def seed_demo(password: str = "UjiCoba2028!") -> dict:
    """Data DEMONSTRASI berlabel jelas [DATA UJI]. Tidak mewakili data resmi."""
    db = get_db()
    ts = now()
    pd = db.one("SELECT id FROM perangkat_daerah WHERE kode = 'UJI-01'")
    pd_id = pd["id"] if pd else db.insert("perangkat_daerah", {
        "kode": "UJI-01", "nama": "[DATA UJI] Dinas Contoh Simulasi", "singkatan": "DCS-UJI", "created_at": ts})
    pd2 = db.one("SELECT id FROM perangkat_daerah WHERE kode = 'UJI-02'")
    pd2_id = pd2["id"] if pd2 else db.insert("perangkat_daerah", {
        "kode": "UJI-02", "nama": "[DATA UJI] Badan Contoh Simulasi", "singkatan": "BCS-UJI", "created_at": ts})
    users = {}
    for uname, nama, role in [("verifikator1", "[DATA UJI] Verifikator Satu", "verifikator"),
                              ("verifikator2", "[DATA UJI] Verifikator Dua", "verifikator"),
                              ("supervisor1", "[DATA UJI] Supervisor Satu", "supervisor")]:
        u = db.one("SELECT id FROM users WHERE username = ?", [uname])
        uid = u["id"] if u else db.insert("users", {"username": uname, "nama_lengkap": nama, "jabatan": "Pengguna Uji",
                                                    "password_hash": hash_password(password), "must_change_password": 0,
                                                    "created_at": ts})
        if not u:
            rid = db.scalar("SELECT id FROM roles WHERE kode = ?", [role])
            db.execute("INSERT INTO user_roles (user_id, role_id) VALUES (?, ?)", [uid, rid])
        users[uname] = uid
    tid = db.scalar("SELECT id FROM tahun_perencanaan WHERE tahun = 2028")
    for uname, p in [("verifikator1", pd_id), ("verifikator2", pd2_id)]:
        if not db.one("SELECT id FROM penugasan_verifikator WHERE user_id = ? AND pd_id = ?", [users[uname], p]):
            db.insert("penugasan_verifikator", {"user_id": users[uname], "pd_id": p, "tahun_id": tid,
                                                "peran_tim": "ketua", "created_at": ts})
    return {"pd_id": pd_id, "pd2_id": pd2_id, "users": users, "password": password}
