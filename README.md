# SIVERENJA

**Sistem Informasi Verifikasi Renja Perangkat Daerah Kabupaten Lumajang**
*Verifikasi dan Pengendalian Konsistensi Dokumen Perencanaan Tahun 2028*

Aplikasi web internal Bapperida Kabupaten Lumajang untuk memverifikasi Renja Perangkat Daerah Tahun 2028 pada tiga tahapan (Ranwal, Rancangan, Rankhir): unggah 9 berkas wajib dengan riwayat versi, ekstraksi data dari Excel/Word/PDF (dengan OCR) yang dapat ditelusuri sampai ke sel/halaman sumber, pemeriksaan rule-based dan antarberkas, analisis AI opsional, validasi temuan oleh verifikator, pengendalian tindak lanjut, dashboard, serta Berita Acara otomatis (Word/PDF).

- Arsitektur, ERD, alur proses, dan daftar endpoint: [`docs/ARSITEKTUR.md`](docs/ARSITEKTUR.md)
- Panduan administrator & verifikator: [`docs/PANDUAN_PENGGUNA.md`](docs/PANDUAN_PENGGUNA.md)

> **Data.** Aplikasi tidak memuat data resmi Perangkat Daerah, nomenklatur, maupun indikator. Semua data demonstrasi diberi label **[DATA UJI]**. Profil parser dan kriteria pemeriksaan bawaan adalah konfigurasi awal yang **wajib disesuaikan** administrator dengan format tabel resmi dan pedoman penyusunan Renja 2028.

---

## 1. Menjalankan untuk uji coba (Windows / Linux / macOS)

Prasyarat: **Python 3.11–3.13**. Opsional: **Tesseract OCR** (untuk PDF hasil pindaian; di Windows pasang dari <https://github.com/UB-Mannheim/tesseract/wiki> dan centang bahasa *Indonesian*).

```bash
# 1) masuk ke folder proyek
cd siverenja

# 2) buat virtual environment & pasang dependensi
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate
pip install -r requirements.txt

# 3) siapkan database (SQLite) + akun admin
#    Windows (PowerShell):  $env:SIVERENJA_ADMIN_PASSWORD="AdminAwal2028!"
#    Linux/macOS:           export SIVERENJA_ADMIN_PASSWORD="AdminAwal2028!"
python -m app.cli init-db

# 4) (opsional) data & berkas demonstrasi [DATA UJI]
python -m app.cli seed-demo --berkas

# 5) jalankan
uvicorn app.main:app --port 8000
```

Buka <http://127.0.0.1:8000>, masuk sebagai `admin` dengan kata sandi langkah 3 (wajib diganti saat login pertama).
Akun demo (setelah langkah 4): `verifikator1`, `verifikator2`, `supervisor1` — kata sandi `UjiCoba2028!`.

Tanpa `SIVERENJA_ADMIN_PASSWORD`, kata sandi admin acak dicetak sekali di terminal saat `init-db`.

## 2a. Deployment di Vercel

Repo ini siap di-deploy ke Vercel (`vercel.json` + `api/index.py`). Di Vercel aplikasi berjalan sebagai *serverless function*, sehingga otomatis (saat env `VERCEL` ada):
berkas unggahan disimpan di database (tabel `berkas_blob`), antrian ekstraksi/pemeriksaan diproses langsung setelah request, OCR nonaktif (Tesseract tidak tersedia), dan batas unggahan 4 MB (batas body request Vercel 4,5 MB).

1. Vercel → **Add New → Project** → impor repo GitHub `PSIK`. Framework Preset: **Other** (biarkan Build/Output kosong).
2. Tab **Storage** → buat database **Postgres (Neon)** dan hubungkan ke project (mengisi `DATABASE_URL`/`POSTGRES_URL`). Tanpa ini data memakai SQLite di `/tmp` dan **hilang** setiap function restart.
3. **Settings → Environment Variables**:
   - `SIVERENJA_ENV=production`
   - `SIVERENJA_SECRET_KEY` = string acak ≥32 karakter (`python -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `SIVERENJA_ADMIN_PASSWORD` = kata sandi awal akun `admin`
   - `SIVERENJA_COOKIE_SECURE=1`
   - (opsional) variabel `SIVERENJA_AI_*`
4. **Deploy**. Setiap push ke `main` akan otomatis di-deploy ulang.

`maxDuration` function disetel 300 detik (butuh Fluid Compute, aktif secara bawaan). Untuk PDF hasil pindaian (OCR) atau berkas > 4 MB gunakan deployment Docker di bawah.

## 2b. Deployment di Render.com

`render.yaml` (Blueprint) membuat web service Docker (dengan OCR Tesseract) + PostgreSQL, region Singapura.

1. Render Dashboard → **New → Blueprint** → hubungkan GitHub dan pilih repo `PSIK` → **Apply**.
2. Isi `SIVERENJA_ADMIN_PASSWORD` (kata sandi awal `admin`) saat diminta; `SIVERENJA_AI_API_KEY` boleh dikosongkan.
   `SIVERENJA_SECRET_KEY` dibuat otomatis dan `DATABASE_URL` tersambung otomatis ke database.
3. Tunggu build selesai, lalu buka URL `https://siverenja-xxxx.onrender.com`. Setiap push ke `main` di-deploy ulang otomatis.

Berkas unggahan disimpan di PostgreSQL (`SIVERENJA_STORAGE_BACKEND=db`) karena disk paket free tidak permanen; worker pemrosesan berjalan di dalam proses web.
Catatan paket **free**: service tidur setelah ±15 menit tanpa akses (akses pertama ±1 menit), RAM 512 MB, dan database free **kedaluwarsa 30 hari** (1 GB).
Untuk pemakaian resmi ubah `plan` web ke `starter` dan database ke `basic-256mb` di `render.yaml`.

## 2. Deployment produksi (Docker)

```bash
cp .env.example .env        # isi SIVERENJA_SECRET_KEY, POSTGRES_PASSWORD, DATABASE_URL, dll.
docker compose up -d --build
docker compose logs web | grep -A4 "Akun administrator"   # bila admin password tidak diisi
```

Komponen: `db` (PostgreSQL 16), `web` (Uvicorn, port 8000 hanya di localhost), `worker` (pemrosesan dokumen & pemeriksaan).
Pasang **reverse proxy HTTPS** (Nginx/Caddy/IIS ARR) di depan `127.0.0.1:8000` dan setel `SIVERENJA_COOKIE_SECURE=1`. Contoh Nginx:

```nginx
server {
  listen 443 ssl; server_name siverenja.lumajangkab.go.id;   # sesuaikan
  ssl_certificate /etc/ssl/siverenja.crt; ssl_certificate_key /etc/ssl/siverenja.key;
  client_max_body_size 200m;
  location / { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host;
               proxy_set_header X-Forwarded-For $remote_addr; proxy_set_header X-Forwarded-Proto https; }
}
```

**Backup & pemulihan**: `./scripts/backup.sh /srv/backup/siverenja` (jadwalkan harian via cron); pulihkan dengan `./scripts/restore.sh <dump> <tar.gz>`.

## 3. Konfigurasi environment

| Variabel | Bawaan | Keterangan |
|---|---|---|
| `SIVERENJA_ENV` | `development` | `production` mewajibkan `SIVERENJA_SECRET_KEY` |
| `SIVERENJA_SECRET_KEY` | — | Kunci acak ≥ 32 karakter (sesi, flash) |
| `DATABASE_URL` | `sqlite:///data/siverenja.db` | `postgresql://user:pass@host:5432/db` untuk produksi |
| `SIVERENJA_STORAGE_DIR` | `data/storage` | Direktori berkas privat |
| `SIVERENJA_ADMIN_PASSWORD` | acak | Sandi awal `admin` (hanya saat DB baru) |
| `SIVERENJA_SESSION_HOURS` | `8` | Masa berlaku sesi |
| `SIVERENJA_COOKIE_SECURE` | `1` di produksi | Cookie hanya via HTTPS |
| `SIVERENJA_MAX_UPLOAD_MB` / `_MAX_UNZIPPED_MB` | `25` / `200` | Batas unggahan & proteksi zip bomb |
| `SIVERENJA_OCR_ENABLED` / `_OCR_LANG` | `1` / `ind+eng` | OCR Tesseract |
| `SIVERENJA_RUN_WORKER` | `1` | `0` bila memakai service worker terpisah |
| `SIVERENJA_AI_PROVIDER` / `_BASE_URL` / `_MODEL` / `_API_KEY` / `_TIMEOUT` | nonaktif | AI opsional; juga harus diaktifkan & diizinkan di menu **Pengaturan** |

## 4. Pengujian

```bash
pytest -q                 # 23 test: unit + integrasi (SQLite)
```

Skenario yang diuji antara lain: target Renstra ≠ target Renja/T-C.33, total pendanaan berbeda antartabel, indikator sama dengan satuan berbeda, dokumen acuan belum tersedia (→ *Belum Dapat Diverifikasi*), dokumen tidak dapat dibaca, revisi memperbaiki temuan (→ *Sudah Ditindaklanjuti*, temuan tersisa → *Belum Memenuhi Rekomendasi*), akses tanpa kewenangan, Berita Acara sebelum validasi (ditolak), alur persetujuan & penguncian, validasi berkas berbahaya, rumus tanpa nilai tidak dianggap nol, keluaran AI tak valid ditolak dan kutipan palsu diturunkan.

Suite yang sama dapat dijalankan terhadap PostgreSQL (lihat `tests/conftest.py`, variabel `SV_TEST_PG=1`).

## 5. Perintah administrasi

```bash
python -m app.cli init-db                 # migrasi + data sistem
python -m app.cli seed-demo [--berkas]    # data demonstrasi [DATA UJI]
python -m app.cli reset-password <user> <sandi_baru>
python -m app.cli worker                  # worker terpisah
```

## 6. Pengembangan untuk tahun berikutnya

Tahun perencanaan, tahapan, jenis dokumen (beserta profil parser), kriteria pemeriksaan (parameter JSON, termasuk kolom tahun seperti `target_2029`), template Berita Acara, dan tahun aktif seluruhnya diatur dari Master Data/Pengaturan — struktur utama aplikasi tidak perlu diubah.
