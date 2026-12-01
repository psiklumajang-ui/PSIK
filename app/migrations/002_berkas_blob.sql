-- Penyimpanan isi berkas di database (dipakai bila SIVERENJA_STORAGE_BACKEND=db, mis. di Vercel)
CREATE TABLE IF NOT EXISTS berkas_blob (
    path TEXT PRIMARY KEY,
    data {BLOB} NOT NULL,
    created_at TEXT NOT NULL
);
