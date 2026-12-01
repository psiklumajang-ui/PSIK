# Arsitektur SIVERENJA

**SIVERENJA – Sistem Informasi Verifikasi Renja Perangkat Daerah Kabupaten Lumajang**
Verifikasi dan Pengendalian Konsistensi Dokumen Perencanaan Tahun 2028.

## 1. Keputusan teknologi

Prompt induk merekomendasikan Next.js + FastAPI. Aplikasi ini dibangun sebagai **monolit Python** dengan alasan:

| Aspek | Pilihan | Alasan |
|---|---|---|
| Web/API | Starlette (ASGI, fondasi FastAPI) + Uvicorn | Satu bahasa untuk web, mesin ekstraksi, dan mesin pemeriksaan; lebih mudah dipelihara tim kecil. |
| UI | Jinja2 (render di server) + CSS/JS murni | Tanpa build step Node; CSP ketat (`script-src 'self'`); cepat di jaringan kantor. |
| Database | PostgreSQL (produksi), SQLite (pengembangan/uji) | Skema & query portabel; diuji pada keduanya. |
| Excel | openpyxl (XLSX), xlrd (XLS) | Membaca seluruh sheet, merged cells, nilai rumus tersimpan, format persen. |
| Word | python-docx | Paragraf, heading/bab, tabel. |
| PDF | pdfplumber (+ pypdfium2), Tesseract OCR | Teks & tabel per halaman; OCR untuk hasil pindaian. |
| Dokumen keluaran | python-docx (DOCX), ReportLab (PDF) | Header tabel berulang, nomor halaman, A4. |
| Antrian | Tabel `processing_jobs` + worker | Tanpa broker eksternal; dapat dijalankan sebagai service terpisah. |
| AI | API LLM terkonfigurasi (Anthropic/OpenAI-kompatibel) | Opsional; JSON terskema; default nonaktif. |
| Deployment | Docker Compose (web, worker, db) | |

## 2. Diagram komponen

```mermaid
flowchart LR
  U[Pengguna internal Bapperida] -->|HTTPS| RP[Reverse proxy]
  RP --> W[Web Starlette<br/>auth, RBAC, CSRF, UI]
  W --> DB[(PostgreSQL)]
  W --> FS[(Penyimpanan berkas privat)]
  W -->|enqueue| Q[processing_jobs]
  K[Worker] -->|klaim| Q
  K --> EX[Mesin ekstraksi<br/>Excel/Word/PDF/OCR]
  K --> VE[Mesin pemeriksaan<br/>rule-based + antarberkas]
  VE -. opsional, izin admin .-> AI[Layanan LLM]
  EX --> DB
  VE --> DB
  W --> BA[Generator BA<br/>DOCX/PDF]
```

## 3. Struktur folder

```
siverenja/
├─ app/
│  ├─ main.py               # aplikasi ASGI, header keamanan, lifespan (migrasi + seed + worker)
│  ├─ config.py            # environment variables
│  ├─ db.py                # lapisan DB (SQLite/PostgreSQL), transaksi, migrasi
│  ├─ security.py          # hash scrypt, sesi server-side, CSRF, RBAC, audit log
│  ├─ storage.py           # penyimpanan privat & validasi berkas (magic bytes, makro, zip bomb, JS PDF)
│  ├─ seed.py              # data sistem: peran, jenis dokumen + profil parser, tahapan, kriteria, template BA
│  ├─ demo_files.py        # pembuat berkas uji berlabel [DATA UJI]
│  ├─ jobs.py              # antrian & worker
│  ├─ ai.py                # analisis AI terskema (opsional)
│  ├─ berita_acara.py      # konten BA dari temuan tervalidasi; ekspor DOCX/PDF
│  ├─ stats.py             # dashboard & rekap (data aktual)
│  ├─ extraction/          # values.py (klasifikasi nilai), excel.py, docs.py (DOCX/PDF/OCR), service.py
│  ├─ verification/        # context.py, rules.py (handler aturan), engine.py, diff.py
│  ├─ routes_*.py          # rute per modul
│  ├─ templates/           # Jinja2 (Bahasa Indonesia)
│  ├─ static/              # app.css, app.js
│  └─ migrations/001_init.sql
├─ tests/                  # unit & integration test (SQLite dan PostgreSQL)
├─ scripts/backup.sh, restore.sh
├─ docs/                   # dokumen ini, panduan pengguna
├─ Dockerfile, docker-compose.yml, requirements.txt, .env.example
```

## 4. ERD (ringkas)

```mermaid
erDiagram
  users ||--o{ user_roles : memiliki
  roles ||--o{ user_roles : ""
  users ||--o{ user_sessions : ""
  users ||--o{ penugasan_verifikator : ditugaskan
  perangkat_daerah ||--o{ penugasan_verifikator : ""
  tahun_perencanaan ||--o{ tahapan_verifikasi : ""
  tahun_perencanaan ||--o{ penugasan_verifikator : ""
  perangkat_daerah ||--o{ dokumen_perangkat_daerah : ""
  tahapan_verifikasi ||--o{ dokumen_perangkat_daerah : ""
  jenis_dokumen ||--o{ dokumen_perangkat_daerah : slot
  dokumen_perangkat_daerah ||--o{ versi_dokumen : "riwayat versi"
  versi_dokumen ||--o{ extracted_data : ""
  dokumen_acuan ||--o{ extracted_data : ""
  perangkat_daerah ||--o{ dokumen_acuan : "opsional"
  perangkat_daerah ||--o{ verification_sessions : ""
  tahapan_verifikasi ||--o{ verification_sessions : ""
  verification_sessions ||--o{ verification_results : "per putaran"
  verification_rules ||--o{ verification_results : ""
  verification_sessions ||--o{ findings : ""
  verification_rules ||--o{ findings : ""
  findings ||--o{ finding_evidence : bukti
  findings ||--o{ finding_responses : "riwayat validasi"
  findings ||--o{ tindak_lanjut : ""
  findings ||--o| findings : "diteruskan_dari"
  verification_sessions ||--o{ berita_acara : ""
  berita_acara ||--o{ berita_acara_versions : revisi
  document_templates ||--o{ berita_acara : ""
  kecamatan ||--o{ desa : ""
```

Tabel lain: `nomenklatur`, `indikator`, `satuan`, `kategori_temuan`, `tingkat_keparahan`, `settings`, `processing_jobs`, `activity_logs`, `schema_migrations`.
Skema lengkap beserta PK, FK, UNIQUE, dan indeks ada di `app/migrations/001_init.sql`.

Prinsip penting pada data:
- **Tidak menimpa riwayat**: setiap unggahan membuat baris `versi_dokumen` baru; `dokumen_perangkat_daerah.versi_terkini_id` menunjuk versi aktif.
- **Keterlacakan**: setiap baris `extracted_data` menyimpan nama berkas, versi, sheet, baris, halaman, bagian, dan per-field `{nilai, status, sel, nilai mentah}`.
- **Status nilai**: `angka`, `nol`, `persen`, `teks`, `kosong`, `tidak_tersedia`, `tidak_terbaca`, `tidak_relevan` — data tak terbaca tidak pernah dianggap nol.
- **Temuan sistem ≠ keputusan**: `findings.status_validasi` = `draft` sampai verifikator mengonfirmasi/mengoreksi/menolak.

## 5. Alur proses bisnis

```mermaid
flowchart TD
  A[Admin: master data, PD, tahapan, penugasan, kriteria, template] --> B[Admin: unggah dokumen acuan]
  B --> C[Verifikator: unggah 9 berkas PD per tahapan]
  C --> D[Worker: ekstraksi + referensi sumber]
  D --> E[Verifikator: Jalankan Pemeriksaan Otomatis]
  E --> F{Acuan tersedia?}
  F -- tidak --> G[Status Belum Dapat Diverifikasi]
  F -- ya --> H[Temuan draft + bukti]
  H --> I[Verifikator: konfirmasi / tolak / koreksi / tambah manual]
  I --> J[Finalisasi Pemeriksaan]
  J -->|ada temuan terbuka| K[Memerlukan Perbaikan]
  J -->|tuntas| L[Selesai Diverifikasi]
  K --> M[Buat Berita Acara] --> N[PD memperbaiki; verifikator unggah revisi]
  N --> O[Dalam Proses Perbaikan] --> P[Periksa Ulang: temuan lama dicocokkan]
  P --> I
  L --> M2[Buat/ajukan BA] --> Q[Supervisor: setujui BA & finalisasi → kunci]
  Q --> R[Tahap berikutnya: temuan belum tuntas diteruskan]
```

Status sesi: Belum Diperiksa → Sedang Diperiksa → Memerlukan Perbaikan → Dalam Proses Perbaikan → Pemeriksaan Ulang → Selesai Diverifikasi → Difinalisasi.
Status tindak lanjut temuan: Belum Ditindaklanjuti, Sudah Ditindaklanjuti, Belum Memenuhi Rekomendasi, Selesai, Disetujui dengan Justifikasi.

## 6. Mesin pemeriksaan

Aturan disimpan di tabel `verification_rules` (menu Master Data → Kriteria Pemeriksaan). Setiap aturan memiliki **tipe handler** dan **parameter JSON**, sehingga kriteria dapat diubah tanpa mengubah kode.

| Tipe | Fungsi |
|---|---|
| `kelengkapan_berkas`, `keterbacaan` | 9 berkas wajib; berkas tidak/sebagian terbaca |
| `kolom_wajib` | elemen data wajib per baris (opsional per level) |
| `format_kode`, `nomenklatur_master` | kode & nomenklatur vs master / acuan nomenklatur |
| `banding_acuan` | nilai field vs dokumen acuan (kunci kode+indikator, toleransi, status selisih dapat diatur — mis. Renstra → *Perlu Klarifikasi*) |
| `banding_antarberkas` | nilai antar dua berkas PD (cek satuan dulu; level berbeda tidak dibandingkan) |
| `konsistensi_satuan` | satuan indikator yang sama |
| `hitung_capaian`, `kewajaran` | realisasi ÷ target × 100; rentang wajar |
| `jumlah_hierarki`, `jumlah_total_baris`, `total_antarberkas` | penjumlahan antarlevel & antartabel |
| `duplikasi`, `lokus_master` | duplikat; lokus vs master kecamatan/desa |
| `keberadaan_acuan`, `keterakomodasian` | keterlacakan ke Renstra/RKPD; prioritas/SPM terakomodasi |
| `banding_teks_acuan`, `indikator_di_narasi` | rumusan tujuan/sasaran; indikator disebut di narasi |
| `narasi_sistematika`, `narasi_tahun`, `narasi_tahun_lama`, `narasi_nama_pd`, `narasi_placeholder`, `narasi_tabel_wajib`, `narasi_angka` | pemeriksaan Draft Renja |
| `perubahan_antartahapan` | penambahan/pengurangan/perubahan dibanding tahapan sebelumnya |
| `ai_substansi` | analisis substansi oleh AI (draft, wajib konfirmasi) |

Pencocokan semantik indikator memakai kemiripan token + urutan karakter (lokal, tanpa layanan eksternal). Setiap pencocokan < 100% menghasilkan *Perlu Klarifikasi* agar dikonfirmasi verifikator.

**Skor kesesuaian** = (Σ Sesuai + 0,5 × Σ Perlu Klarifikasi) ÷ kriteria yang dapat dievaluasi. **Ketercakupan** = kriteria dapat dievaluasi ÷ kriteria relevan. Keduanya ditampilkan terpisah.

## 7. Daftar endpoint

| Metode | Path | Peran | Keterangan |
|---|---|---|---|
| GET/POST | `/login`, POST `/logout` | publik / login | Autentikasi, kunci akun 15 menit setelah 5 gagal |
| GET/POST | `/akun/password` | semua | Ganti kata sandi (wajib saat login pertama) |
| GET | `/` | semua | Dashboard (`?tahapan=`) |
| GET | `/master`, `/master/{entitas}` | admin | Daftar master (cari, filter, urut, halaman) |
| GET/POST | `/master/{entitas}/baru`, `/master/{entitas}/{id}` | admin | Tambah/ubah |
| POST | `/master/{entitas}/{id}/status` | admin | Aktif/nonaktif |
| GET | `/master/{entitas}/ekspor?format=csv\|xlsx` | admin | Ekspor |
| POST | `/master/{entitas}/impor` | admin | Impor CSV/XLSX |
| GET | `/acuan`, `/acuan/{id}` | semua | Dokumen acuan & data ekstraksi |
| POST | `/acuan/unggah`, `/acuan/{id}`, `/acuan/{id}/proses-ulang` | admin | Unggah (versi), metadata, baca ulang |
| GET | `/acuan/{id}/unduh`, `/acuan/{id}/preview` | semua | Unduh / preview |
| GET | `/verifikasi/{tahapan}` | semua* | Daftar PD per tahapan |
| GET | `/verifikasi/{tahapan}/{pd}` | semua* | 9 slot berkas, riwayat versi |
| POST | `/verifikasi/{tahapan}/{pd}/unggah` | admin, verifikator* | Unggah banyak berkas (JSON bila `Accept: application/json`) |
| GET | `/versi/{id}/preview`, `/data`, `/banding`, `/unduh` | semua* | Preview per sheet, data ekstraksi, perbandingan versi/tahapan |
| POST | `/ekstraksi/{id}/koreksi` | admin, verifikator* | Koreksi hasil ekstraksi |
| GET | `/sesi/buka?pd=&tahapan=`, `/sesi/{id}` | semua* | Workspace 3 panel |
| POST | `/sesi/{id}/jalankan` | admin, verifikator* | Antrikan pemeriksaan (opsional `grup`) |
| GET | `/api/jobs/{id}` | login | Status pekerjaan latar |
| POST | `/sesi/{id}/acuan`, `/draft`, `/finalisasi` | admin, verifikator* | Pilih acuan, simpan draft, finalisasi |
| POST | `/sesi/{id}/setujui`, `/sesi/{id}/kunci` | supervisor | Setujui finalisasi, kunci/buka kunci |
| POST | `/sesi/{id}/temuan`, `/sesi/{id}/temuan-massal` | admin, verifikator* | Temuan manual, aksi massal |
| POST | `/temuan/{id}/{aksi}` | admin, verifikator* | `konfirmasi`, `tolak`, `koreksi`, `tandai_sesuai`, `minta_klarifikasi`, `tindak_lanjut` |
| GET | `/sesi/{id}/persandingan` | semua* | Matriks, diagram keterkaitan, tabel persandingan |
| GET | `/hasil`, `/tindak-lanjut` | semua* | Hasil pemeriksaan, monitoring tindak lanjut (ekspor XLSX) |
| GET | `/ba`, `/ba/{id}` ; POST `/sesi/{id}/ba`, `/ba/{id}` | semua* / admin, verifikator* | Daftar, buat, edit (versi baru) |
| POST | `/ba/{id}/ajukan` ; `/ba/{id}/setujui`, `/ba/{id}/buka` | verifikator ; supervisor | Alur persetujuan & kunci |
| GET | `/ba/{id}/docx`, `/pdf`, `/cetak` | semua* | Ekspor Word, PDF, cetak A4 (`?versi=n`) |
| GET | `/laporan` (`?ekspor=xlsx`) | admin, supervisor | Rekapitulasi |
| GET/POST | `/pengguna`, `/pengguna/{id}`, `/pengaturan` | admin | Pengguna, pengaturan, logo, AI |
| GET | `/log` | admin, supervisor | Log aktivitas |
| GET | `/sehat` | publik | Health check |

\* Verifikator dibatasi pada Perangkat Daerah sesuai penugasan; admin & supervisor melihat semua.

## 8. Keamanan

- Kata sandi di-hash **scrypt** (salt acak); kebijakan minimal 10 karakter, huruf besar/kecil, angka; wajib ganti saat login pertama/reset.
- Sesi **server-side** (token acak, disimpan sebagai HMAC), cookie `HttpOnly`, `SameSite=Lax`, `Secure` di produksi, kedaluwarsa 8 jam; semua sesi dicabut saat sandi diganti/akun dinonaktifkan.
- **CSRF** token per sesi pada setiap POST; **XSS** dicegah autoescape Jinja + CSP `script-src 'self'`; **SQL injection** dicegah parameter terikat + whitelist identifier.
- Berkas: whitelist ekstensi per jenis, batas ukuran, cek *magic bytes*, tolak makro VBA, objek tertanam, zip bomb, dan PDF ber-JavaScript; disimpan dengan nama acak di direktori privat; diunduh hanya melalui endpoint berotorisasi.
- **Audit trail** (`activity_logs`): login (berhasil/gagal), unggah, unduh, perubahan master, validasi temuan, finalisasi, BA, akses ditolak — beserta nilai sebelum/sesudah.
- **AI**: nonaktif sampai admin mengaktifkan *dan* memberi izin pengiriman isi dokumen; kunci API hanya dari environment; isi dokumen dibungkus tag dan diperlakukan sebagai data; keluaran divalidasi skema Pydantic; kutipan bukti yang tidak ditemukan di dokumen diturunkan menjadi *Belum Dapat Diverifikasi*.
