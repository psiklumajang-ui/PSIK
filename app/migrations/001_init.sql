-- SIVERENJA - skema awal
-- Token {PK} diganti otomatis sesuai dialek:
--   SQLite     : INTEGER PRIMARY KEY AUTOINCREMENT
--   PostgreSQL : BIGSERIAL PRIMARY KEY
-- Waktu disimpan sebagai teks ISO-8601 (UTC) agar portabel antar-dialek.

CREATE TABLE roles (
    id {PK},
    kode VARCHAR(30) NOT NULL UNIQUE,
    nama VARCHAR(100) NOT NULL
);

CREATE TABLE users (
    id {PK},
    username VARCHAR(60) NOT NULL UNIQUE,
    nama_lengkap VARCHAR(150) NOT NULL,
    nip VARCHAR(30),
    jabatan VARCHAR(150),
    email VARCHAR(150),
    password_hash VARCHAR(255) NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    must_change_password INTEGER NOT NULL DEFAULT 1,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until VARCHAR(40),
    last_login_at VARCHAR(40),
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE user_roles (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE user_sessions (
    id VARCHAR(80) PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token VARCHAR(80) NOT NULL,
    ip VARCHAR(64),
    user_agent VARCHAR(255),
    created_at VARCHAR(40) NOT NULL,
    last_seen_at VARCHAR(40) NOT NULL,
    expires_at VARCHAR(40) NOT NULL
);
CREATE INDEX ix_user_sessions_user ON user_sessions(user_id);

CREATE TABLE settings (
    kunci VARCHAR(80) PRIMARY KEY,
    nilai TEXT,
    updated_at VARCHAR(40)
);

CREATE TABLE perangkat_daerah (
    id {PK},
    kode VARCHAR(40) NOT NULL UNIQUE,
    nama VARCHAR(255) NOT NULL,
    singkatan VARCHAR(60),
    kepala_nama VARCHAR(150),
    kepala_nip VARCHAR(30),
    kepala_jabatan VARCHAR(150),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE tahun_perencanaan (
    id {PK},
    tahun INTEGER NOT NULL UNIQUE,
    nama VARCHAR(150) NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE tahapan_verifikasi (
    id {PK},
    tahun_id BIGINT NOT NULL REFERENCES tahun_perencanaan(id),
    kode VARCHAR(30) NOT NULL,
    nama VARCHAR(150) NOT NULL,
    urutan INTEGER NOT NULL,
    tanggal_mulai VARCHAR(20),
    tanggal_selesai VARCHAR(20),
    status VARCHAR(20) NOT NULL DEFAULT 'dibuka',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40),
    UNIQUE (tahun_id, kode)
);

CREATE TABLE penugasan_verifikator (
    id {PK},
    user_id BIGINT NOT NULL REFERENCES users(id),
    pd_id BIGINT NOT NULL REFERENCES perangkat_daerah(id),
    tahun_id BIGINT NOT NULL REFERENCES tahun_perencanaan(id),
    peran_tim VARCHAR(30) NOT NULL DEFAULT 'anggota',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40),
    UNIQUE (user_id, pd_id, tahun_id)
);
CREATE INDEX ix_penugasan_pd ON penugasan_verifikator(pd_id, tahun_id);

CREATE TABLE jenis_dokumen (
    id {PK},
    kode VARCHAR(40) NOT NULL UNIQUE,
    nama VARCHAR(200) NOT NULL,
    kategori VARCHAR(20) NOT NULL,          -- 'pd' (berkas wajib PD) atau 'acuan'
    urutan INTEGER NOT NULL DEFAULT 0,
    ekstensi VARCHAR(100) NOT NULL DEFAULT 'xls,xlsx,docx,pdf',
    is_wajib INTEGER NOT NULL DEFAULT 1,
    profil_parser TEXT,                      -- JSON pemetaan header -> field
    keterangan TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE nomenklatur (
    id {PK},
    kode VARCHAR(60) NOT NULL,
    level VARCHAR(30) NOT NULL,              -- urusan/bidang/program/kegiatan/subkegiatan
    nama TEXT NOT NULL,
    tahun_berlaku INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40),
    UNIQUE (kode, tahun_berlaku)
);
CREATE INDEX ix_nomenklatur_kode ON nomenklatur(kode);

CREATE TABLE satuan (
    id {PK},
    nama VARCHAR(80) NOT NULL UNIQUE,
    keterangan VARCHAR(255),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE indikator (
    id {PK},
    kode VARCHAR(60),
    nama TEXT NOT NULL,
    level VARCHAR(30) NOT NULL,              -- tujuan/sasaran/program/kegiatan/subkegiatan/iku/iki
    satuan VARCHAR(80),
    definisi_operasional TEXT,
    rumus TEXT,
    sumber_data TEXT,
    pd_id BIGINT REFERENCES perangkat_daerah(id),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);
CREATE INDEX ix_indikator_pd ON indikator(pd_id);

CREATE TABLE kecamatan (
    id {PK},
    kode VARCHAR(30) NOT NULL UNIQUE,
    nama VARCHAR(150) NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE desa (
    id {PK},
    kecamatan_id BIGINT NOT NULL REFERENCES kecamatan(id),
    kode VARCHAR(30) NOT NULL UNIQUE,
    nama VARCHAR(150) NOT NULL,
    jenis VARCHAR(20) NOT NULL DEFAULT 'desa',  -- desa/kelurahan
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE kategori_temuan (
    id {PK},
    kode VARCHAR(40) NOT NULL UNIQUE,
    nama VARCHAR(150) NOT NULL,
    keterangan TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE tingkat_keparahan (
    id {PK},
    kode VARCHAR(20) NOT NULL UNIQUE,         -- kritis/mayor/minor
    nama VARCHAR(60) NOT NULL,
    keterangan TEXT,
    bobot INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE verification_rules (
    id {PK},
    kode VARCHAR(60) NOT NULL UNIQUE,
    nama VARCHAR(255) NOT NULL,
    grup VARCHAR(60) NOT NULL,               -- kode jenis dokumen utama atau 'ANTARBERKAS'
    tipe VARCHAR(60) NOT NULL,               -- handler mesin pemeriksaan
    parameter TEXT NOT NULL DEFAULT '{}',    -- JSON
    keparahan VARCHAR(20) NOT NULL DEFAULT 'mayor',
    kategori_kode VARCHAR(40),
    rekomendasi TEXT,
    deskripsi TEXT,
    urutan INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE document_templates (
    id {PK},
    kode VARCHAR(60) NOT NULL UNIQUE,
    nama VARCHAR(200) NOT NULL,
    jenis VARCHAR(40) NOT NULL DEFAULT 'berita_acara',
    konten TEXT NOT NULL,                    -- JSON
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);

CREATE TABLE dokumen_acuan (
    id {PK},
    jenis_kode VARCHAR(40) NOT NULL,         -- kode jenis_dokumen kategori 'acuan'
    nama VARCHAR(255) NOT NULL,
    pd_id BIGINT REFERENCES perangkat_daerah(id),
    tahun VARCHAR(20),
    tahapan_id BIGINT REFERENCES tahapan_verifikasi(id),
    versi INTEGER NOT NULL DEFAULT 1,
    status_penetapan VARCHAR(60),
    status_keberlakuan VARCHAR(20) NOT NULL DEFAULT 'berlaku',
    keterangan TEXT,
    nama_berkas VARCHAR(255) NOT NULL,
    path_berkas VARCHAR(255) NOT NULL,
    ekstensi VARCHAR(10) NOT NULL,
    ukuran BIGINT NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    status_baca VARCHAR(20) NOT NULL DEFAULT 'menunggu',
    pesan_baca TEXT,
    diunggah_oleh BIGINT REFERENCES users(id),
    diunggah_pada VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);
CREATE INDEX ix_acuan_jenis ON dokumen_acuan(jenis_kode, pd_id);

CREATE TABLE dokumen_perangkat_daerah (
    id {PK},
    pd_id BIGINT NOT NULL REFERENCES perangkat_daerah(id),
    tahapan_id BIGINT NOT NULL REFERENCES tahapan_verifikasi(id),
    jenis_dokumen_id BIGINT NOT NULL REFERENCES jenis_dokumen(id),
    versi_terkini_id BIGINT,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40),
    UNIQUE (pd_id, tahapan_id, jenis_dokumen_id)
);

CREATE TABLE versi_dokumen (
    id {PK},
    dokumen_id BIGINT NOT NULL REFERENCES dokumen_perangkat_daerah(id),
    nomor_versi INTEGER NOT NULL,
    nama_berkas VARCHAR(255) NOT NULL,
    path_berkas VARCHAR(255) NOT NULL,
    ekstensi VARCHAR(10) NOT NULL,
    ukuran BIGINT NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    catatan TEXT,
    status_baca VARCHAR(20) NOT NULL DEFAULT 'menunggu', -- menunggu/terbaca/sebagian/tidak_terbaca/gagal
    pesan_baca TEXT,
    diunggah_oleh BIGINT REFERENCES users(id),
    diunggah_pada VARCHAR(40) NOT NULL,
    UNIQUE (dokumen_id, nomor_versi)
);

CREATE TABLE extracted_data (
    id {PK},
    sumber VARCHAR(10) NOT NULL,             -- 'pd' atau 'acuan'
    versi_id BIGINT REFERENCES versi_dokumen(id),
    acuan_id BIGINT REFERENCES dokumen_acuan(id),
    jenis_kode VARCHAR(40) NOT NULL,
    tipe_rekaman VARCHAR(20) NOT NULL,       -- baris/paragraf/baris_tabel
    nama_berkas VARCHAR(255),
    nomor_versi INTEGER,
    sheet VARCHAR(120),
    nomor_baris INTEGER,
    nomor_halaman INTEGER,
    bagian TEXT,
    kode VARCHAR(80),
    level VARCHAR(30),
    uraian TEXT,
    indikator TEXT,
    satuan VARCHAR(80),
    kunci VARCHAR(255),                      -- kunci pencocokan ternormalisasi
    fields TEXT,                             -- JSON {field: {nilai, status, sel, mentah}}
    teks_sumber TEXT,
    dikoreksi_oleh BIGINT REFERENCES users(id),
    dikoreksi_pada VARCHAR(40),
    created_at VARCHAR(40) NOT NULL
);
CREATE INDEX ix_extracted_versi ON extracted_data(versi_id);
CREATE INDEX ix_extracted_acuan ON extracted_data(acuan_id);
CREATE INDEX ix_extracted_kode ON extracted_data(kode);

CREATE TABLE verification_sessions (
    id {PK},
    pd_id BIGINT NOT NULL REFERENCES perangkat_daerah(id),
    tahapan_id BIGINT NOT NULL REFERENCES tahapan_verifikasi(id),
    status VARCHAR(40) NOT NULL DEFAULT 'Belum Diperiksa',
    acuan_terpakai TEXT,                     -- JSON daftar dokumen acuan
    skor_kesesuaian REAL,
    ketercakupan REAL,
    terakhir_dijalankan VARCHAR(40),
    dijalankan_oleh BIGINT REFERENCES users(id),
    difinalisasi_oleh BIGINT REFERENCES users(id),
    difinalisasi_pada VARCHAR(40),
    disetujui_oleh BIGINT REFERENCES users(id),
    disetujui_pada VARCHAR(40),
    terkunci INTEGER NOT NULL DEFAULT 0,
    catatan TEXT,
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40),
    UNIQUE (pd_id, tahapan_id)
);

CREATE TABLE verification_results (
    id {PK},
    session_id BIGINT NOT NULL REFERENCES verification_sessions(id) ON DELETE CASCADE,
    rule_id BIGINT REFERENCES verification_rules(id),
    run_no INTEGER NOT NULL,
    grup VARCHAR(60),
    status VARCHAR(40) NOT NULL,
    jumlah_diperiksa INTEGER NOT NULL DEFAULT 0,
    jumlah_tidak_sesuai INTEGER NOT NULL DEFAULT 0,
    pesan TEXT,
    created_at VARCHAR(40) NOT NULL
);
CREATE INDEX ix_results_session ON verification_results(session_id, run_no);

CREATE TABLE findings (
    id {PK},
    kode VARCHAR(60) NOT NULL UNIQUE,
    session_id BIGINT NOT NULL REFERENCES verification_sessions(id),
    pd_id BIGINT NOT NULL REFERENCES perangkat_daerah(id),
    tahapan_id BIGINT NOT NULL REFERENCES tahapan_verifikasi(id),
    rule_id BIGINT REFERENCES verification_rules(id),
    sumber VARCHAR(20) NOT NULL,             -- otomatis/ai/manual/terusan
    jenis_pemeriksaan VARCHAR(255),
    grup VARCHAR(60),
    jenis_kode VARCHAR(40),
    versi_id BIGINT REFERENCES versi_dokumen(id),
    nama_berkas VARCHAR(255),
    lokasi TEXT,
    dokumen_acuan TEXT,
    nilai_berkas TEXT,
    nilai_acuan TEXT,
    selisih TEXT,
    uraian TEXT NOT NULL,
    rekomendasi TEXT,
    status_hasil VARCHAR(40) NOT NULL,       -- Sesuai/Tidak Sesuai/Perlu Klarifikasi/Belum Dapat Diverifikasi/Tidak Relevan
    keparahan VARCHAR(20),
    keyakinan REAL,
    status_validasi VARCHAR(20) NOT NULL DEFAULT 'draft', -- draft/dikonfirmasi/ditolak/dikoreksi
    status_tindak_lanjut VARCHAR(40) NOT NULL DEFAULT 'Belum Ditindaklanjuti',
    catatan_verifikator TEXT,
    sidik_jari VARCHAR(80),
    diteruskan_dari BIGINT REFERENCES findings(id),
    terdeteksi_ulang INTEGER NOT NULL DEFAULT 1,
    run_no INTEGER,
    divalidasi_oleh BIGINT REFERENCES users(id),
    divalidasi_pada VARCHAR(40),
    dibuat_oleh BIGINT REFERENCES users(id),
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);
CREATE INDEX ix_findings_session ON findings(session_id);
CREATE INDEX ix_findings_sidik ON findings(session_id, sidik_jari);

CREATE TABLE finding_evidence (
    id {PK},
    finding_id BIGINT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    peran VARCHAR(20) NOT NULL,              -- diperiksa/acuan/pembanding
    extracted_id BIGINT REFERENCES extracted_data(id),
    nama_berkas VARCHAR(255),
    nomor_versi INTEGER,
    sheet VARCHAR(120),
    sel VARCHAR(40),
    nomor_baris INTEGER,
    nomor_halaman INTEGER,
    bagian TEXT,
    teks TEXT
);
CREATE INDEX ix_evidence_finding ON finding_evidence(finding_id);

CREATE TABLE finding_responses (
    id {PK},
    finding_id BIGINT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    user_id BIGINT REFERENCES users(id),
    aksi VARCHAR(40) NOT NULL,
    catatan TEXT,
    sebelum TEXT,
    sesudah TEXT,
    created_at VARCHAR(40) NOT NULL
);

CREATE TABLE tindak_lanjut (
    id {PK},
    finding_id BIGINT NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    status VARCHAR(40) NOT NULL,
    catatan TEXT,
    versi_id BIGINT REFERENCES versi_dokumen(id),
    user_id BIGINT REFERENCES users(id),
    otomatis INTEGER NOT NULL DEFAULT 0,
    created_at VARCHAR(40) NOT NULL
);

CREATE TABLE berita_acara (
    id {PK},
    session_id BIGINT NOT NULL REFERENCES verification_sessions(id),
    nomor VARCHAR(120),
    status VARCHAR(30) NOT NULL DEFAULT 'draft', -- draft/diajukan/disetujui
    terkunci INTEGER NOT NULL DEFAULT 0,
    versi_terkini INTEGER NOT NULL DEFAULT 0,
    template_id BIGINT REFERENCES document_templates(id),
    dibuat_oleh BIGINT REFERENCES users(id),
    disetujui_oleh BIGINT REFERENCES users(id),
    disetujui_pada VARCHAR(40),
    created_at VARCHAR(40) NOT NULL,
    updated_at VARCHAR(40)
);
CREATE INDEX ix_ba_session ON berita_acara(session_id);

CREATE TABLE berita_acara_versions (
    id {PK},
    ba_id BIGINT NOT NULL REFERENCES berita_acara(id) ON DELETE CASCADE,
    nomor_versi INTEGER NOT NULL,
    konten TEXT NOT NULL,                    -- JSON lengkap isi BA
    catatan TEXT,
    dibuat_oleh BIGINT REFERENCES users(id),
    created_at VARCHAR(40) NOT NULL,
    UNIQUE (ba_id, nomor_versi)
);

CREATE TABLE processing_jobs (
    id {PK},
    tipe VARCHAR(40) NOT NULL,
    ref_id BIGINT,
    payload TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'antri',  -- antri/proses/selesai/gagal
    progres INTEGER NOT NULL DEFAULT 0,
    pesan TEXT,
    dibuat_oleh BIGINT REFERENCES users(id),
    created_at VARCHAR(40) NOT NULL,
    started_at VARCHAR(40),
    finished_at VARCHAR(40)
);
CREATE INDEX ix_jobs_status ON processing_jobs(status);

CREATE TABLE activity_logs (
    id {PK},
    user_id BIGINT REFERENCES users(id),
    username VARCHAR(60),
    aksi VARCHAR(60) NOT NULL,
    entitas VARCHAR(60),
    entitas_id VARCHAR(60),
    detail TEXT,
    ip VARCHAR(64),
    created_at VARCHAR(40) NOT NULL
);
CREATE INDEX ix_logs_created ON activity_logs(created_at);

CREATE TABLE schema_migrations (
    versi VARCHAR(40) PRIMARY KEY,
    diterapkan_pada VARCHAR(40) NOT NULL
);
