# Panduan Pengguna SIVERENJA

## A. Administrator

### 1. Persiapan awal (sekali per tahun perencanaan)
1. **Login** sebagai `admin`, ganti kata sandi awal.
2. **Pengaturan** → isi nama instansi/unit, unggah **logo resmi**, pastikan *Tahun perencanaan aktif* = 2028.
3. **Master Data → Perangkat Daerah**: tambah satu per satu atau **Impor** CSV/XLSX (kolom: `kode, nama, singkatan, kepala_nama, kepala_nip, kepala_jabatan`). Gunakan daftar resmi; jangan mengarang data.
4. **Master Data → Tahapan Penyusunan Renja**: atur tanggal mulai/selesai dan status (dibuka/ditutup) tiap tahapan.
5. **Manajemen Pengguna**: buat akun verifikator dan supervisor. **Master Data → Penugasan Verifikator**: tetapkan PD per verifikator (peran ketua/anggota).
6. **Master Data → Nomenklatur, Indikator, Satuan, Kecamatan, Desa/Kelurahan**: impor dari sumber resmi. Pemeriksaan nomenklatur dan lokus berstatus *Belum Dapat Diverifikasi* sampai master ini terisi.

### 2. Dokumen acuan
**Dokumen Acuan → Unggah**: pilih jenis (Renstra PD, Renja 2027, RPJMD, RKPD, pedoman, master nomenklatur, pedoman indikator, dokumen prioritas SPM/Rakortekbang, lainnya), PD (kosongkan untuk dokumen kabupaten), tahapan berlaku, status penetapan.
- Setiap unggahan menjadi versi baru; centang *tandai versi sebelumnya tidak berlaku* bila menggantikan.
- Buka detail dokumen untuk melihat **ringkasan pembacaan** dan kolom yang terpetakan.

### 3. Menyesuaikan format tabel (profil parser)
**Master Data → Jenis Dokumen → Ubah → Profil parser (JSON)**. Setiap field dipetakan dari header tabel memakai pola regex:
```json
"target_2028": {"cari": ["(target|kinerja).*2028", "2028.*\\b(k|kinerja|target)\\b"],
                "kecuali": ["realisasi"], "kecuali_akhir": ["\\brp\\b", "pagu"]}
```
Header bertingkat digabung dengan pemisah ` > ` (mis. `Rencana Tahun 2028 > Target Capaian Kinerja`). `kecuali_akhir` diuji terhadap bagian terakhir header. Setelah mengubah profil, klik **Baca Ulang** pada dokumen.

### 4. Kriteria pemeriksaan
**Master Data → Kriteria Pemeriksaan**: aktifkan/nonaktifkan, ubah keparahan, rekomendasi bawaan, dan parameter. Contoh mengubah toleransi pagu:
```json
{"dokumen":"TC33","field":"pagu_2028","acuan":"RKPD","field_acuan":"pagu_2028","kunci":["kode"],"toleransi":1000}
```
`status_selisih` dapat diisi `"Perlu Klarifikasi"` agar perbedaan tidak otomatis dianggap kesalahan (dipakai untuk Renstra).

### 5. Template Berita Acara
**Master Data → Template Berita Acara**: ubah baris kop, alamat, judul, paragraf pembuka (variabel `{hari} {tanggal_teks} {waktu} {tempat} {nama_pd} {tahapan} {tahapan_upper}`), ketentuan tindak lanjut, penutup, dan opsi kesimpulan.

### 6. AI (opsional)
Atur `SIVERENJA_AI_*` di server, lalu di **Pengaturan** centang *Aktifkan analisis AI* **dan** *izin pengiriman isi dokumen*. Hanya cuplikan narasi Draft Renja (dibatasi jumlah karakter) yang dikirim. Hasil AI selalu draft.

## B. Verifikator

### 1. Unggah berkas
**Verifikasi Renja 2028 → (tahapan) → Berkas** pada PD yang ditugaskan.
- Seret beberapa berkas sekaligus ke kotak besar; slot ditebak dari nama berkas (dapat diubah) → **Unggah Semua**. Atau seret langsung ke kotak slot.
- Format: XLS, XLSX, DOCX, PDF. Berkas bermakro/berisi skrip ditolak.
- Mengunggah ulang pada slot yang sama membuat **versi revisi**; versi lama tetap tersimpan (riwayat & unduh).
- Pantau progres *x dari 9 dokumen* dan status pembacaan. Klik **Data Ekstraksi** untuk memeriksa hasil baca; perbaiki nilai salah baca dengan **Koreksi** (tercatat di log).

### 2. Workspace pemeriksaan
**Buka Workspace** — tiga panel:
- **Kiri**: daftar berkas & kategori pemeriksaan, dokumen acuan terpakai (dapat dipilih manual).
- **Tengah**: preview berkas (per sheet), persandingan nilai & bukti temuan terpilih (sel sumber disorot), mode **berdampingan** dengan dokumen acuan, tab **Hasil per Kriteria**.
- **Kanan**: daftar temuan dengan filter (berkas, jenis temuan, keparahan, status, tindak lanjut, validasi) dan tombol keputusan.

Langkah:
1. **Jalankan Pemeriksaan Otomatis** (proses latar; layar menunggu sampai selesai).
2. Telaah setiap temuan: **Konfirmasi Temuan**, **Tandai Sesuai**, **Minta Klarifikasi**, **Tolak** (wajib catatan), atau **Koreksi** (ubah uraian/nilai/status/keparahan). Aksi massal tersedia.
3. **Tambahkan Temuan** untuk hasil pemeriksaan manual.
4. **Simpan Draft Pemeriksaan** untuk catatan progres tim.
5. **Finalisasi Pemeriksaan** (aktif bila tidak ada temuan draft) → status menjadi *Memerlukan Perbaikan* atau *Selesai Diverifikasi*.
6. **Buat Berita Acara**.

Catatan: status *Belum Dapat Diverifikasi* berarti dokumen/data pembanding belum tersedia atau tidak terbaca — bukan berarti sesuai. Pencocokan indikator yang tidak 100% selalu meminta konfirmasi.

### 3. Perbaikan & pemeriksaan ulang
Setelah PD memperbaiki, unggah berkas revisi → status *Dalam Proses Perbaikan* → **Periksa Ulang**. Temuan yang tidak muncul lagi otomatis menjadi *Sudah Ditindaklanjuti* (tandai **Selesai** setelah dicek); temuan yang masih muncul menjadi *Belum Memenuhi Rekomendasi*. Gunakan **Bandingkan Versi** untuk melihat perubahan indikator, target, nomenklatur, pendanaan, dan lokus. Pada tahapan berikutnya, temuan yang belum tuntas diteruskan otomatis (berstatus draft untuk ditelaah ulang).

### 4. Berita Acara
Di halaman BA: isi **nomor**, tanggal, tempat, **kesimpulan** (dipilih/ditulis verifikator), batas waktu perbaikan, penandatangan; sunting redaksi matriks bila perlu → **Simpan sebagai Versi Baru** → **Ajukan Persetujuan**. Ekspor **Word**, **PDF**, atau **Cetak A4** (header tabel berulang & nomor halaman).

## C. Supervisor
- **Dashboard / Rekapitulasi dan Laporan**: progres seluruh PD, rekap temuan, unduh XLSX.
- **Berita Acara**: **Setujui & Kunci** BA yang diajukan; **Buka Kunci** dengan alasan bila perlu revisi.
- **Workspace**: **Setujui Finalisasi** (status *Difinalisasi*, hasil terkunci) dan **Kunci/Buka Kunci** dengan alasan.
- **Log Aktivitas**: menelusuri seluruh perubahan.
