"""Master Data generik: tambah, ubah, nonaktifkan, impor (CSV/XLSX), ekspor (CSV/XLSX)."""
from __future__ import annotations

import csv
import io
import json

from starlette.requests import Request
from starlette.routing import Route

from . import security
from .db import dumps, get_db, now
from .web import NotFound, file_response, fget, get_or_404, page, paginate, redirect, render, client_ip

# tipe: text, textarea, int, float, select(options), fk(table,label), json, bool
ENTITIES: dict[str, dict] = {
    "perangkat_daerah": {"judul": "Perangkat Daerah", "fields": [
        ("kode", "Kode", "text", True), ("nama", "Nama Perangkat Daerah", "text", True), ("singkatan", "Singkatan", "text", False),
        ("kepala_nama", "Nama Kepala/Penandatangan", "text", False), ("kepala_nip", "NIP Kepala", "text", False),
        ("kepala_jabatan", "Jabatan Penandatangan", "text", False)], "unik": ["kode"], "cari": ["kode", "nama", "singkatan"]},
    "tahun_perencanaan": {"judul": "Tahun Perencanaan", "fields": [("tahun", "Tahun", "int", True), ("nama", "Nama", "text", True)],
                          "unik": ["tahun"], "cari": ["nama"]},
    "tahapan_verifikasi": {"judul": "Tahapan Penyusunan Renja", "fields": [
        ("tahun_id", "Tahun", ("fk", "tahun_perencanaan", "tahun"), True), ("kode", "Kode", "text", True), ("nama", "Nama Tahapan", "text", True),
        ("urutan", "Urutan", "int", True), ("tanggal_mulai", "Tanggal Mulai", "date", False), ("tanggal_selesai", "Tanggal Selesai", "date", False),
        ("status", "Status", ("select", ["dibuka", "ditutup"]), True)], "unik": ["tahun_id", "kode"], "cari": ["kode", "nama"]},
    "penugasan_verifikator": {"judul": "Penugasan Verifikator", "fields": [
        ("user_id", "Verifikator", ("fk", "users", "nama_lengkap"), True), ("pd_id", "Perangkat Daerah", ("fk", "perangkat_daerah", "nama"), True),
        ("tahun_id", "Tahun", ("fk", "tahun_perencanaan", "tahun"), True), ("peran_tim", "Peran dalam Tim", ("select", ["ketua", "anggota"]), True)],
        "unik": ["user_id", "pd_id", "tahun_id"], "cari": []},
    "jenis_dokumen": {"judul": "Jenis Dokumen", "fields": [
        ("kode", "Kode", "text", True), ("nama", "Nama", "text", True), ("kategori", "Kategori", ("select", ["pd", "acuan"]), True),
        ("urutan", "Urutan", "int", True), ("ekstensi", "Format diizinkan (pisah koma)", "text", True), ("is_wajib", "Wajib", "bool", False),
        ("profil_parser", "Profil parser (JSON)", "json", False), ("keterangan", "Keterangan", "textarea", False)],
        "unik": ["kode"], "cari": ["kode", "nama"]},
    "nomenklatur": {"judul": "Nomenklatur Program/Kegiatan/Subkegiatan", "fields": [
        ("kode", "Kode", "text", True), ("level", "Level", ("select", ["urusan", "bidang", "program", "kegiatan", "subkegiatan"]), True),
        ("nama", "Nomenklatur", "textarea", True), ("tahun_berlaku", "Tahun Berlaku", "int", False)], "unik": ["kode", "tahun_berlaku"],
        "cari": ["kode", "nama"]},
    "indikator": {"judul": "Indikator Kinerja", "fields": [
        ("kode", "Kode", "text", False), ("nama", "Nama Indikator", "textarea", True),
        ("level", "Level", ("select", ["tujuan", "sasaran", "program", "kegiatan", "subkegiatan", "iku", "iki"]), True),
        ("satuan", "Satuan", "text", False), ("definisi_operasional", "Definisi Operasional", "textarea", False),
        ("rumus", "Rumus", "textarea", False), ("sumber_data", "Sumber Data", "text", False),
        ("pd_id", "Perangkat Daerah", ("fk", "perangkat_daerah", "nama"), False)], "unik": [], "cari": ["kode", "nama"]},
    "satuan": {"judul": "Satuan Indikator", "fields": [("nama", "Satuan", "text", True), ("keterangan", "Keterangan", "text", False)],
               "unik": ["nama"], "cari": ["nama"]},
    "kecamatan": {"judul": "Kecamatan", "fields": [("kode", "Kode", "text", True), ("nama", "Nama Kecamatan", "text", True)],
                  "unik": ["kode"], "cari": ["kode", "nama"]},
    "desa": {"judul": "Desa dan Kelurahan", "fields": [
        ("kecamatan_id", "Kecamatan", ("fk", "kecamatan", "nama"), True), ("kode", "Kode", "text", True), ("nama", "Nama", "text", True),
        ("jenis", "Jenis", ("select", ["desa", "kelurahan"]), True)], "unik": ["kode"], "cari": ["kode", "nama"]},
    "kategori_temuan": {"judul": "Kategori Temuan", "fields": [("kode", "Kode", "text", True), ("nama", "Nama", "text", True),
                                                              ("keterangan", "Keterangan", "textarea", False)], "unik": ["kode"], "cari": ["kode", "nama"]},
    "tingkat_keparahan": {"judul": "Tingkat Keparahan Temuan", "fields": [
        ("kode", "Kode", "text", True), ("nama", "Nama", "text", True), ("keterangan", "Keterangan", "textarea", False), ("bobot", "Bobot", "int", True)],
        "unik": ["kode"], "cari": ["kode", "nama"]},
    "verification_rules": {"judul": "Kriteria Pemeriksaan", "fields": [
        ("kode", "Kode", "text", True), ("nama", "Nama Kriteria", "text", True), ("grup", "Grup (kode jenis dokumen / UMUM)", "text", True),
        ("tipe", "Tipe Aturan", ("select", "RULE_TYPES"), True), ("parameter", "Parameter (JSON)", "json", True),
        ("keparahan", "Keparahan Bawaan", ("select", ["kritis", "mayor", "minor"]), True), ("kategori_kode", "Kode Kategori Temuan", "text", False),
        ("rekomendasi", "Rekomendasi Bawaan", "textarea", False), ("deskripsi", "Deskripsi", "textarea", False), ("urutan", "Urutan", "int", True)],
        "unik": ["kode"], "cari": ["kode", "nama", "grup", "tipe"]},
    "document_templates": {"judul": "Template Berita Acara", "fields": [
        ("kode", "Kode", "text", True), ("nama", "Nama", "text", True), ("jenis", "Jenis", ("select", ["berita_acara"]), True),
        ("konten", "Konten Template (JSON)", "json", True)], "unik": ["kode"], "cari": ["kode", "nama"]},
}
GROUPS = [
    ("Organisasi & Periode", ["perangkat_daerah", "tahun_perencanaan", "tahapan_verifikasi", "penugasan_verifikator"]),
    ("Referensi Perencanaan", ["nomenklatur", "indikator", "satuan", "kecamatan", "desa"]),
    ("Pemeriksaan & Dokumen", ["jenis_dokumen", "verification_rules", "kategori_temuan", "tingkat_keparahan", "document_templates"]),
]


def _ent(name: str) -> dict:
    if name not in ENTITIES:
        raise NotFound("Master data tidak dikenal.")
    return ENTITIES[name]


def _options(ftype):
    if isinstance(ftype, tuple) and ftype[0] == "select":
        if ftype[1] == "RULE_TYPES":
            from .verification.rules import HANDLERS

            return [(k, k) for k in sorted(HANDLERS)]
        return [(o, o) for o in ftype[1]]
    if isinstance(ftype, tuple) and ftype[0] == "fk":
        table, label = ftype[1], ftype[2]
        where = " WHERE is_active = 1" if table != "users" else " WHERE is_active = 1"
        return [(r["id"], str(r[label])) for r in get_db().all(f"SELECT id, {label} FROM {table}{where} ORDER BY {label}")]
    return None


def _fk_labels(ent: dict) -> dict:
    out = {}
    for name, _, ftype, _ in ent["fields"]:
        if isinstance(ftype, tuple) and ftype[0] == "fk":
            out[name] = {r["id"]: str(r[ftype[2]]) for r in get_db().all(f"SELECT id, {ftype[2]} FROM {ftype[1]}")}
    return out


def _coerce(ent: dict, raw: dict) -> tuple[dict, list[str]]:
    data, errs = {}, []
    for name, label, ftype, req in ent["fields"]:
        v = raw.get(name)
        v = v.strip() if isinstance(v, str) else v
        if ftype == "bool":
            data[name] = 1 if v in ("1", "on", "true", "ya", 1, True) else 0
            continue
        if v in (None, ""):
            if req:
                errs.append(f"{label} wajib diisi.")
            data[name] = None
            continue
        try:
            if ftype == "int" or (isinstance(ftype, tuple) and ftype[0] == "fk"):
                data[name] = int(float(v))
            elif ftype == "float":
                data[name] = float(str(v).replace(",", "."))
            elif ftype == "json":
                data[name] = dumps(json.loads(v))
            elif isinstance(ftype, tuple) and ftype[0] == "select":
                opts = [str(o[0]) for o in _options(ftype)]
                if str(v) not in opts:
                    errs.append(f"{label}: nilai '{v}' tidak valid.")
                data[name] = v
            else:
                data[name] = str(v)[:5000]
        except (ValueError, json.JSONDecodeError):
            errs.append(f"{label}: format tidak valid.")
    if "parameter" in data and data.get("parameter") and "tipe" in data:
        pass
    return data, errs


def _check_unique(table: str, ent: dict, data: dict, row_id: int | None) -> list[str]:
    if not ent["unik"]:
        return []
    cond = " AND ".join(f"{u} IS NULL" if data.get(u) is None else f"{u} = ?" for u in ent["unik"])
    params = [data[u] for u in ent["unik"] if data.get(u) is not None]
    sql = f"SELECT id FROM {table} WHERE {cond}"
    if row_id:
        sql += " AND id <> ?"
        params.append(row_id)
    return [f"Data dengan {', '.join(ent['unik'])} yang sama sudah ada."] if get_db().one(sql, params) else []


@page(roles=["admin"])
def index(request: Request, user, form):
    db = get_db()
    groups = []
    for g, names in GROUPS:
        groups.append((g, [(n, ENTITIES[n]["judul"], db.scalar(f"SELECT COUNT(*) FROM {n}")) for n in names]))
    return render(request, "master_index.html", {"groups": groups})


@page(roles=["admin"])
def listing(request: Request, user, form):
    name = request.path_params["entity"]
    ent = _ent(name)
    db = get_db()
    q = request.query_params.get("q", "").strip()
    aktif = request.query_params.get("aktif", "")
    sql, params = f"SELECT * FROM {name} WHERE 1=1", []
    if q and ent["cari"]:
        sql += " AND (" + " OR ".join(f"LOWER(CAST({c} AS TEXT)) LIKE ?" for c in ent["cari"]) + ")"
        params += [f"%{q.lower()}%"] * len(ent["cari"])
    if aktif in ("0", "1"):
        sql += " AND is_active = ?"
        params.append(int(aktif))
    sort = request.query_params.get("urut", "")
    cols = [f[0] for f in ent["fields"]]
    if sort.lstrip("-") in cols:
        sql += f" ORDER BY {sort.lstrip('-')} {'DESC' if sort.startswith('-') else 'ASC'}"
    else:
        sql += " ORDER BY id"
    rows = db.all(sql, params)
    return render(request, "master_list.html", {"name": name, "ent": ent, "pg": paginate(rows, request), "q": q, "aktif": aktif,
                                                "fk": _fk_labels(ent), "urut": sort,
                                                "list_fields": [f for f in ent["fields"] if f[2] not in ("json", "textarea")][:6]})


@page(roles=["admin"])
def edit(request: Request, user, form):
    name = request.path_params["entity"]
    ent = _ent(name)
    db = get_db()
    rid = request.path_params.get("rid")
    row = get_or_404(f"SELECT * FROM {name} WHERE id = ?", [rid]) if rid else None
    opts = {f[0]: _options(f[2]) for f in ent["fields"]}
    if request.method == "GET":
        return render(request, "master_form.html", {"name": name, "ent": ent, "row": row, "opts": opts})
    data, errs = _coerce(ent, {f[0]: form.get(f[0]) for f in ent["fields"]})
    if name == "verification_rules" and data.get("parameter"):
        try:
            assert isinstance(json.loads(data["parameter"]), dict)
        except Exception:
            errs.append("Parameter harus objek JSON.")
    errs += _check_unique(name, ent, data, row["id"] if row else None)
    if errs:
        return render(request, "master_form.html", {"name": name, "ent": ent, "row": {**(row or {}), **data}, "opts": opts, "errors": errs}, 400)
    if row:
        data["updated_at"] = now()
        db.update(name, row["id"], data)
        before = {k: row.get(k) for k in data if row.get(k) != data[k] and k != "updated_at"}
        security.log_activity(user["id"], "ubah_master", name, row["id"], {"sebelum": before, "sesudah": {k: data[k] for k in before}}, client_ip(request))
    else:
        data["created_at"] = now()
        new_id = db.insert(name, data)
        security.log_activity(user["id"], "tambah_master", name, new_id, data, client_ip(request))
    return redirect(f"/master/{name}", f"Data {ent['judul']} tersimpan.")


@page(roles=["admin"])
def toggle(request: Request, user, form):
    name = request.path_params["entity"]
    _ent(name)
    row = get_or_404(f"SELECT * FROM {name} WHERE id = ?", [request.path_params["rid"]])
    get_db().update(name, row["id"], {"is_active": 0 if row["is_active"] else 1, "updated_at": now()})
    security.log_activity(user["id"], "nonaktifkan_master" if row["is_active"] else "aktifkan_master", name, row["id"], None, client_ip(request))
    return redirect(f"/master/{name}", "Status data diperbarui.")


@page(roles=["admin"])
def export(request: Request, user, form):
    name = request.path_params["entity"]
    ent = _ent(name)
    fmt = request.query_params.get("format", "csv")
    cols = [f[0] for f in ent["fields"]] + ["is_active"]
    rows = get_db().all(f"SELECT {', '.join(cols)} FROM {name} ORDER BY id")
    security.log_activity(user["id"], "ekspor_master", name, None, {"format": fmt, "jumlah": len(rows)}, client_ip(request))
    if fmt == "xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = name[:30]
        ws.append(cols)
        for r in rows:
            ws.append([r[c] for c in cols])
        buf = io.BytesIO()
        wb.save(buf)
        return file_response(buf.getvalue(), f"master_{name}.xlsx")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow([r[c] for c in cols])
    return file_response(("﻿" + buf.getvalue()).encode("utf-8"), f"master_{name}.csv")


@page(roles=["admin"])
def import_(request: Request, user, form):
    name = request.path_params["entity"]
    ent = _ent(name)
    files = request.state.files.get("berkas") or []
    if not files:
        return redirect(f"/master/{name}", "Pilih berkas CSV/XLSX untuk diimpor.", "err")
    fname, data = files[0]
    try:
        if fname.lower().endswith(".xlsx"):
            from openpyxl import load_workbook

            from .storage import validate_upload

            validate_upload(fname, data, {"xlsx"})
            ws = load_workbook(io.BytesIO(data), read_only=True, data_only=True).active
            it = ws.iter_rows(values_only=True)
            header = [str(h).strip() if h is not None else "" for h in next(it)]
            records = [dict(zip(header, [("" if v is None else v) for v in r])) for r in it]
        else:
            text = data.decode("utf-8-sig")
            dialect = csv.Sniffer().sniff(text[:2000], delimiters=",;\t")
            records = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    except Exception as e:
        return redirect(f"/master/{name}", f"Berkas tidak dapat dibaca: {e}", "err")
    db = get_db()
    added = updated = 0
    errors = []
    mode = form.get("mode") or "tambah_perbarui"
    with db.transaction():
        for i, rec in enumerate(records, start=2):
            rec = {k: (str(v) if not isinstance(v, str) else v) for k, v in rec.items() if k}
            if not any(str(v).strip() for v in rec.values()):
                continue
            d, errs = _coerce(ent, rec)
            if "is_active" in rec and str(rec["is_active"]).strip() in ("0", "1"):
                d["is_active"] = int(rec["is_active"])
            if errs:
                errors.append(f"Baris {i}: {'; '.join(errs)}")
                continue
            existing = None
            if ent["unik"] and all(d.get(u) is not None for u in ent["unik"]):
                cond = " AND ".join(f"{u} = ?" for u in ent["unik"])
                existing = db.one(f"SELECT id FROM {name} WHERE {cond}", [d[u] for u in ent["unik"]])
            if existing:
                if mode == "tambah_perbarui":
                    db.update(name, existing["id"], {**d, "updated_at": now()})
                    updated += 1
            else:
                db.insert(name, {**d, "created_at": now()})
                added += 1
    security.log_activity(user["id"], "impor_master", name, None, {"berkas": fname, "ditambah": added, "diperbarui": updated, "galat": len(errors)}, client_ip(request))
    msg = f"Impor selesai: {added} ditambah, {updated} diperbarui."
    if errors:
        msg += f" {len(errors)} baris ditolak: " + " | ".join(errors[:5])
    return redirect(f"/master/{name}", msg, "warn" if errors else "ok")


routes = [
    Route("/master", index),
    Route("/master/{entity}", listing),
    Route("/master/{entity}/baru", edit, methods=["GET", "POST"]),
    Route("/master/{entity}/ekspor", export),
    Route("/master/{entity}/impor", import_, methods=["POST"]),
    Route("/master/{entity}/{rid:int}", edit, methods=["GET", "POST"]),
    Route("/master/{entity}/{rid:int}/status", toggle, methods=["POST"]),
]
