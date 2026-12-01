"""Handler aturan pemeriksaan. Setiap tipe aturan dikonfigurasi lewat parameter JSON di tabel verification_rules."""
from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from typing import Any, Callable

from ..extraction import values as V
from .context import Context, Doc

SESUAI = "Sesuai"
TIDAK_SESUAI = "Tidak Sesuai"
PERLU_KLARIFIKASI = "Perlu Klarifikasi"
BDV = "Belum Dapat Diverifikasi"
TIDAK_RELEVAN = "Tidak Relevan"
STATUS_HASIL = [SESUAI, TIDAK_SESUAI, PERLU_KLARIFIKASI, BDV, TIDAK_RELEVAN]

FIELD_LABEL = {
    "kode": "Kode", "uraian": "Uraian/Nomenklatur", "indikator": "Indikator", "satuan": "Satuan",
    "lokus": "Lokus", "sumber_dana": "Sumber dana", "kelompok_sasaran": "Kelompok sasaran",
    "definisi_operasional": "Definisi operasional", "rumus": "Rumus/metode", "sumber_data": "Sumber data",
    "tujuan": "Tujuan", "sasaran": "Sasaran", "jumlah_pegawai": "Jumlah pegawai/SDM", "keterangan": "Keterangan",
    "realisasi_2026": "Realisasi 2026", "capaian_2026": "Capaian 2026", "penanggung_jawab": "Penanggung jawab",
}
for _y in range(2025, 2031):
    FIELD_LABEL[f"target_{_y}"] = f"Target {_y}"
    FIELD_LABEL[f"pagu_{_y}"] = f"Pagu {_y}"


def flabel(f: str) -> str:
    return FIELD_LABEL.get(f, f.replace("_", " ").capitalize())


@dataclass
class Item:
    status: str
    uraian: str
    kunci: str = ""
    field: str = ""
    doc: Doc | None = None
    row: dict | None = None
    ref_doc: Doc | None = None
    ref_row: dict | None = None
    nilai_berkas: str | None = None
    nilai_acuan: str | None = None
    selisih: str | None = None
    keyakinan: float = 1.0
    keparahan: str | None = None
    lokasi: str | None = None
    rekomendasi: str | None = None
    extra_evidence: list[dict] = dc_field(default_factory=list)


@dataclass
class Outcome:
    status: str
    checked: int = 0
    items: list[Item] = dc_field(default_factory=list)
    pesan: str = ""


HANDLERS: dict[str, Callable[[Context, dict, dict], Outcome]] = {}


def handler(name):
    def deco(fn):
        HANDLERS[name] = fn
        return fn
    return deco


def summarize(items: list[Item], checked: int, pesan: str = "") -> Outcome:
    if any(i.status == TIDAK_SESUAI for i in items):
        st = TIDAK_SESUAI
    elif any(i.status == PERLU_KLARIFIKASI for i in items):
        st = PERLU_KLARIFIKASI
    elif checked == 0 and any(i.status == BDV for i in items):
        st = BDV
    elif checked == 0:
        st = BDV
    else:
        st = SESUAI
    return Outcome(st, checked, items, pesan)


# ------------------------------------------------------------------ util
def loc(doc: Doc | None, row: dict | None, field: str | None = None) -> str:
    if not doc:
        return "-"
    parts = [doc.ref()]
    if row:
        if row.get("sheet"):
            parts.append(f"sheet '{row['sheet']}'")
        if row.get("nomor_halaman"):
            parts.append(f"hal. {row['nomor_halaman']}")
        if field and row.get("fields", {}).get(field):
            parts.append(f"sel {row['fields'][field]['c']}")
        elif row.get("nomor_baris"):
            parts.append(f"baris {row['nomor_baris']}")
        if row.get("bagian") and not row.get("sheet"):
            parts.append(f"bagian '{row['bagian'][:80]}'")
    return ", ".join(parts)


def row_label(row: dict) -> str:
    bits = []
    if row.get("kode"):
        bits.append(row["kode"])
    if row.get("uraian"):
        bits.append(row["uraian"][:120])
    if row.get("indikator"):
        bits.append(f"indikator \"{row['indikator'][:120]}\"")
    if not bits:
        for k in ("sasaran", "tujuan"):
            f = row.get("fields", {}).get(k)
            if f and f.get("v"):
                bits.append(str(f["v"])[:120])
                break
    return " – ".join(bits) or f"baris {row.get('nomor_baris')}"


def fval(row: dict | None, f: str) -> dict | None:
    if not row:
        return None
    return row.get("fields", {}).get(f)


SATUAN_SINONIM = {"persen": "%", "prosen": "%", "persentase": "%", "orang": "org", "jiwa": "org", "unit": "unit",
                  "dokumen": "dok", "dok": "dok", "kegiatan": "keg", "keg": "keg", "rupiah": "rp", "rp": "rp",
                  "indeks": "indeks", "poin": "poin", "nilai": "nilai", "kali": "kali", "hari": "hari", "bulan": "bulan",
                  "tahun": "tahun", "km": "km", "kilometer": "km", "meter": "m", "m": "m", "ha": "ha", "hektar": "ha",
                  "laporan": "laporan", "desa": "desa", "kelurahan": "kelurahan", "paket": "paket"}


def norm_satuan(s: Any) -> str:
    t = V.norm_key(s).replace("(", "").replace(")", "").strip()
    return SATUAN_SINONIM.get(t, t)


def levels_ok(row: dict, levels: list[str] | None) -> bool:
    if row.get("level") == "total":
        return False
    return not levels or row.get("level") in levels


class Matcher:
    """Pencocokan baris antardokumen berdasarkan kode, level, dan indikator (eksak lalu semantik)."""

    def __init__(self, rows: list[dict], kunci: list[str], threshold: float, ignore_level: bool = False):
        self.ignore_level = ignore_level
        self.kunci = kunci
        self.threshold = threshold
        self.rows = [r for r in rows if r.get("level") != "total"]
        self.exact: dict[tuple, list[dict]] = {}
        self.by_kode: dict[str, list[dict]] = {}
        for r in self.rows:
            self.exact.setdefault(self._key(r), []).append(r)
            if r.get("kode"):
                self.by_kode.setdefault(r["kode"], []).append(r)

    def _key(self, r: dict) -> tuple:
        out = []
        for k in self.kunci:
            if k == "kode":
                out.append(r.get("kode") or "")
            elif k == "indikator":
                out.append(V.norm_key(r.get("indikator")))
            else:
                f = fval(r, k)
                out.append(V.norm_key(f.get("v")) if f else "")
        return tuple(out)

    def match(self, r: dict) -> tuple[dict | None, float]:
        key = self._key(r)
        if not any(key):
            return None, 0.0
        hits = self.exact.get(key)
        if hits:
            same = [h for h in hits if self.ignore_level or not (h.get("level") and r.get("level") and h["level"] != r["level"])]
            if same:
                return same[0], 1.0
            return None, 0.0
        use_ind = "indikator" in self.kunci and r.get("indikator")
        if not use_ind:
            return None, 0.0
        if "kode" in self.kunci and r.get("kode"):
            pool = self.by_kode.get(r["kode"], [])
        elif "kode" in self.kunci:
            pool = [x for x in self.rows if not x.get("kode")]
        else:
            pool = self.rows
        pool = [p for p in pool if p.get("indikator") and (self.ignore_level or not (p.get("level") and r.get("level") and p["level"] != r["level"]))]
        best, score = None, 0.0
        for p in pool:
            s = V.similarity(r["indikator"], p["indikator"])
            if s > score:
                best, score = p, s
        if best is not None and score >= self.threshold:
            return best, score
        return None, score


def compare_values(a: dict | None, b: dict | None, tol: float = 0.0) -> tuple[str, str | None]:
    """Mengembalikan (hasil, selisih). hasil: sama | beda | a_kosong | b_kosong."""
    if not a or a.get("s") in (V.KOSONG, V.TIDAK_TERSEDIA, V.TIDAK_TERBACA, V.TIDAK_RELEVAN):
        return "a_kosong", None
    if not b or b.get("s") in (V.KOSONG, V.TIDAK_TERSEDIA, V.TIDAK_TERBACA, V.TIDAK_RELEVAN):
        return "b_kosong", None
    if V.is_numeric(a) and V.is_numeric(b):
        d = float(a["v"]) - float(b["v"])
        if abs(d) <= tol + 1e-9:
            return "sama", None
        return "beda", ("+" if d > 0 else "") + V.fmt_num(d)
    if V.norm_key(a.get("v")) == V.norm_key(b.get("v")):
        return "sama", None
    na, nb = V.parse_number(str(a.get("v"))), V.parse_number(str(b.get("v")))
    if na is not None and nb is not None:
        d = na - nb
        return ("sama", None) if abs(d) <= tol + 1e-9 else ("beda", ("+" if d > 0 else "") + V.fmt_num(d))
    return "beda", None


def need_doc(ctx: Context, kode: str) -> Doc | Outcome:
    d = ctx.docs.get(kode)
    if not d:
        return Outcome(BDV, 0, [], f"Berkas {kode} belum diunggah.")
    if not d.readable:
        return Outcome(BDV, 0, [], f"Berkas {d.ref()} tidak dapat dibaca.")
    return d


def need_acuan(ctx: Context, kode: str) -> Doc | Outcome:
    d = ctx.acuan.get(kode)
    if not d:
        return Outcome(BDV, 0, [], f"Dokumen acuan {kode} belum tersedia. Kesesuaian tidak dapat disimpulkan tanpa dokumen pembanding.")
    if not d.readable:
        return Outcome(BDV, 0, [], f"Dokumen acuan {d.ref()} tidak dapat dibaca.")
    return d


def need_struct(doc: Doc, fields: list[str]) -> Outcome | None:
    if not doc.rows:
        return Outcome(BDV, 0, [], f"Tidak ada data tabel terstruktur pada {doc.ref()}.")
    missing = [f for f in fields if f and not doc.has_field(f)]
    if missing:
        return Outcome(BDV, 0, [], f"Kolom {', '.join(flabel(m) for m in missing)} tidak dikenali pada {doc.ref()}. "
                                   "Sesuaikan profil parser atau periksa manual.")
    return None


# ------------------------------------------------------------------ handler umum
@handler("kelengkapan_berkas")
def h_kelengkapan(ctx: Context, p: dict, rule: dict) -> Outcome:
    items, n = [], 0
    for j in ctx.jenis_pd:
        if not j["is_wajib"]:
            continue
        n += 1
        if j["kode"] not in ctx.docs:
            items.append(Item(TIDAK_SESUAI, f"Berkas wajib \"{j['nama']}\" belum diunggah.", kunci=j["kode"],
                              lokasi=f"Slot berkas {j['nama']}", nilai_berkas="Tidak ada", nilai_acuan="Wajib ada"))
    ada = n - len(items)
    return summarize(items, n, f"{ada} dari {n} berkas wajib tersedia.")


@handler("keterbacaan")
def h_keterbacaan(ctx: Context, p: dict, rule: dict) -> Outcome:
    from ..db import loads

    items = []
    for kode, d in ctx.docs.items():
        if d.status_baca in ("tidak_terbaca", "gagal"):
            pesan = loads(d.row.get("pesan_baca"), d.row.get("pesan_baca"))
            if isinstance(pesan, dict):
                pesan = "; ".join(pesan.get("peringatan", [])) or "tidak dapat dibaca"
            items.append(Item(TIDAK_SESUAI, f"Berkas {d.ref()} tidak dapat dibaca: {pesan}", kunci=kode, doc=d, lokasi=d.ref()))
        elif d.status_baca == "sebagian":
            pesan = loads(d.row.get("pesan_baca"), {}) or {}
            w = "; ".join(pesan.get("peringatan", [])[:3]) if isinstance(pesan, dict) else str(pesan)
            items.append(Item(PERLU_KLARIFIKASI, f"Berkas {d.ref()} hanya terbaca sebagian. {w}", kunci=kode, doc=d,
                              lokasi=d.ref(), keparahan="minor"))
        elif d.status_baca in ("menunggu", "proses"):
            items.append(Item(BDV, f"Berkas {d.ref()} masih menunggu proses pembacaan.", kunci=kode, doc=d))
    return summarize(items, len(ctx.docs))


@handler("kolom_wajib")
def h_kolom_wajib(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    if not d.rows:
        return Outcome(BDV, 0, [], f"Tidak ada data tabel terstruktur pada {d.ref()}.")
    items, n = [], 0
    fields = p.get("fields", [])
    absent = [f for f in fields if not d.has_field(f)]
    for f in absent:
        items.append(Item(PERLU_KLARIFIKASI, f"Kolom \"{flabel(f)}\" tidak ditemukan pada struktur tabel {d.ref()}.",
                          kunci=f"kolom:{f}", field=f, doc=d, lokasi=d.ref()))
    present = [f for f in fields if f not in absent]
    for r in d.rows:
        if not levels_ok(r, p.get("level")):
            continue
        n += 1
        kosong, tdk = [], []
        for f in present:
            fv = fval(r, f)
            s = fv.get("s") if fv else V.KOSONG
            if s == V.KOSONG:
                kosong.append(f)
            elif s in (V.TIDAK_TERBACA, V.TIDAK_TERSEDIA):
                tdk.append(f"{flabel(f)} ({V.STATUS_LABEL[s].lower()})")
        if kosong:
            items.append(Item(TIDAK_SESUAI, f"Elemen data kosong pada {row_label(r)}: {', '.join(flabel(k) for k in kosong)}.",
                              kunci=f"{r.get('kunci') or r.get('nomor_baris')}:{','.join(kosong)}", doc=d, row=r, field=kosong[0],
                              nilai_berkas="(kosong)", lokasi=loc(d, r, kosong[0])))
        if tdk:
            items.append(Item(PERLU_KLARIFIKASI, f"Elemen data tidak tersedia/tidak terbaca pada {row_label(r)}: {', '.join(tdk)}.",
                              kunci=f"{r.get('kunci') or r.get('nomor_baris')}:tdk", doc=d, row=r, lokasi=loc(d, r), keparahan="minor"))
    return summarize(items, n)


@handler("format_kode")
def h_format_kode(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    miss = need_struct(d, ["kode"])
    if miss:
        return miss
    pola = re.compile(p.get("pola", r"^\d+(\.[0-9A-Za-z]+)*$"))
    items, n = [], 0
    for r in d.rows:
        f = fval(r, "kode")
        if not f or f.get("s") == V.KOSONG:
            continue
        n += 1
        raw = V.norm_text(f.get("v"))
        if not r.get("kode") or not pola.match(r["kode"]):
            items.append(Item(TIDAK_SESUAI, f"Format kode tidak valid: \"{raw}\".", kunci=f"kode:{raw}", doc=d, row=r, field="kode",
                              nilai_berkas=raw, lokasi=loc(d, r, "kode")))
    return summarize(items, n)


@handler("nomenklatur_master")
def h_nomenklatur(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    master = dict(ctx.nomenklatur)
    sumber = "Master Data Nomenklatur"
    if not master and ctx.acuan.get("NOMENKLATUR") and ctx.acuan["NOMENKLATUR"].readable:
        ac = ctx.acuan["NOMENKLATUR"]
        master = {r["kode"]: r.get("uraian") or "" for r in ac.rows if r.get("kode")}
        sumber = ac.ref()
    if not master:
        return Outcome(BDV, 0, [], "Master nomenklatur belum tersedia (Master Data maupun dokumen acuan).")
    miss = need_struct(d, ["kode"])
    if miss:
        return miss
    items, n, seen = [], 0, set()
    for r in d.rows:
        if not r.get("kode") or r["kode"] in seen or not levels_ok(r, p.get("levels")):
            continue
        seen.add(r["kode"])
        n += 1
        if r["kode"] not in master:
            items.append(Item(TIDAK_SESUAI, f"Kode {r['kode']} ({r.get('uraian') or '-'}) tidak terdapat pada master nomenklatur.",
                              kunci=f"nom:{r['kode']}", doc=d, row=r, field="kode", nilai_berkas=r["kode"],
                              nilai_acuan="(tidak ada)", lokasi=loc(d, r, "kode")))
            continue
        nama = master[r["kode"]]
        if r.get("uraian") and nama:
            s = V.similarity(r["uraian"], nama)
            if s < 0.97:
                st = TIDAK_SESUAI if s < 0.7 else PERLU_KLARIFIKASI
                items.append(Item(st, f"Nomenklatur kode {r['kode']} berbeda dengan master.", kunci=f"nom:{r['kode']}",
                                  doc=d, row=r, field="uraian", nilai_berkas=r["uraian"], nilai_acuan=nama, keyakinan=round(1 - s, 2) if st == PERLU_KLARIFIKASI else 0.95,
                                  lokasi=loc(d, r, "uraian")))
    return summarize(items, n, f"Pembanding: {sumber}.")


def _compare_rows(ctx: Context, d: Doc, ref: Doc, field_a: str, field_b: str, kunci: list[str], tol: float,
                  status_beda: str, cek_satuan: bool, levels=None, ignore_level: bool = False) -> Outcome:
    miss = need_struct(d, [field_a]) or need_struct(ref, [field_b])
    if miss:
        return miss
    m = Matcher(ref.rows, kunci, ctx.similarity_threshold, ignore_level)
    items, n, unmatched = [], 0, 0
    for r in d.rows:
        if not levels_ok(r, levels):
            continue
        fa = fval(r, field_a)
        if not fa or fa.get("s") == V.KOSONG and not r.get("indikator"):
            continue
        t, score = m.match(r)
        if not t:
            if r.get("indikator") or r.get("kode"):
                unmatched += 1
            continue
        n += 1
        fb = fval(t, field_b)
        uncertain = score < 1.0
        lbl = row_label(r)
        if cek_satuan and r.get("satuan") and t.get("satuan") and norm_satuan(r["satuan"]) != norm_satuan(t["satuan"]):
            items.append(Item(TIDAK_SESUAI, f"Indikator sama dengan satuan berbeda pada {lbl}: \"{r['satuan']}\" vs \"{t['satuan']}\". "
                                            f"Nilai tidak dibandingkan sebelum satuan diseragamkan.",
                              kunci=f"{r.get('kunci')}:satuan", field="satuan", doc=d, row=r, ref_doc=ref, ref_row=t,
                              nilai_berkas=r["satuan"], nilai_acuan=t["satuan"], keyakinan=score, lokasi=loc(d, r, "satuan")))
            continue
        res, sel = compare_values(fa, fb, tol)
        if res == "sama":
            if uncertain:
                items.append(Item(PERLU_KLARIFIKASI, f"Pencocokan indikator tidak pasti (kemiripan {score:.0%}) untuk {lbl} ↔ \"{t.get('indikator')}\"; "
                                                     f"nilai {flabel(field_a)} sama. Konfirmasi bahwa indikatornya identik.",
                                  kunci=f"{r.get('kunci')}:{field_a}:cocok", field=field_a, doc=d, row=r, ref_doc=ref, ref_row=t,
                                  nilai_berkas=V.display(fa), nilai_acuan=V.display(fb), keyakinan=score, keparahan="minor",
                                  lokasi=loc(d, r, field_a)))
            continue
        if res == "a_kosong":
            items.append(Item(BDV if fa and fa.get("s") != V.KOSONG else PERLU_KLARIFIKASI,
                              f"{flabel(field_a)} pada {lbl} {V.display(fa)}; tidak dapat dibandingkan dengan {ref.ref()}.",
                              kunci=f"{r.get('kunci')}:{field_a}", field=field_a, doc=d, row=r, ref_doc=ref, ref_row=t,
                              nilai_berkas=V.display(fa), nilai_acuan=V.display(fb), keyakinan=score, keparahan="minor",
                              lokasi=loc(d, r, field_a)))
            continue
        if res == "b_kosong":
            items.append(Item(BDV, f"{flabel(field_b)} untuk {lbl} pada {ref.ref()} {V.display(fb)}; kesesuaian belum dapat disimpulkan.",
                              kunci=f"{r.get('kunci')}:{field_a}", field=field_a, doc=d, row=r, ref_doc=ref, ref_row=t,
                              nilai_berkas=V.display(fa), nilai_acuan=V.display(fb), keyakinan=score, keparahan="minor",
                              lokasi=loc(d, r, field_a)))
            continue
        st = PERLU_KLARIFIKASI if uncertain else status_beda
        extra = f" (pencocokan indikator tidak pasti, kemiripan {score:.0%})" if uncertain else ""
        items.append(Item(st, f"{flabel(field_a)} pada {lbl} berbeda dengan {flabel(field_b)} pada {ref.ref()}{extra}.",
                          kunci=f"{r.get('kunci')}:{field_a}", field=field_a, doc=d, row=r, ref_doc=ref, ref_row=t,
                          nilai_berkas=V.display(fa), nilai_acuan=V.display(fb), selisih=sel, keyakinan=score,
                          lokasi=loc(d, r, field_a)))
    pesan = f"{n} baris dibandingkan dengan {ref.ref()}."
    if unmatched:
        pesan += f" {unmatched} baris tidak memiliki padanan pada pembanding (lihat aturan keterlacakan)."
    return summarize(items, n, pesan)


@handler("banding_acuan")
def h_banding_acuan(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    a = need_acuan(ctx, p["acuan"])
    if isinstance(a, Outcome):
        return a
    return _compare_rows(ctx, d, a, p["field"], p.get("field_acuan", p["field"]), p.get("kunci", ["kode", "indikator"]),
                         float(p.get("toleransi", 0)), p.get("status_selisih", TIDAK_SESUAI), p.get("cek_satuan", True), p.get("levels"),
                         bool(p.get("abaikan_level")))


@handler("banding_antarberkas")
def h_banding_antarberkas(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    b = need_doc(ctx, p["pembanding"])
    if isinstance(b, Outcome):
        return b
    return _compare_rows(ctx, d, b, p["field"], p.get("field_pembanding", p["field"]), p.get("kunci", ["kode", "indikator"]),
                         float(p.get("toleransi", 0)), p.get("status_selisih", TIDAK_SESUAI), p.get("cek_satuan", True), p.get("levels"),
                         bool(p.get("abaikan_level")))


@handler("konsistensi_satuan")
def h_satuan(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    ref = need_acuan(ctx, p["acuan"]) if p.get("acuan") else need_doc(ctx, p["pembanding"])
    if isinstance(ref, Outcome):
        return ref
    miss = need_struct(d, ["satuan"]) or need_struct(ref, ["satuan"])
    if miss:
        return miss
    m = Matcher(ref.rows, p.get("kunci", ["kode", "indikator"]), ctx.similarity_threshold, bool(p.get("abaikan_level")))
    items, n = [], 0
    for r in d.rows:
        if not r.get("indikator") or not r.get("satuan"):
            continue
        t, score = m.match(r)
        if not t or not t.get("satuan"):
            continue
        n += 1
        if norm_satuan(r["satuan"]) != norm_satuan(t["satuan"]):
            items.append(Item(TIDAK_SESUAI if score == 1.0 else PERLU_KLARIFIKASI,
                              f"Satuan indikator \"{r['indikator'][:100]}\" berbeda dengan {ref.ref()}.",
                              kunci=f"{r.get('kunci')}:satuan", field="satuan", doc=d, row=r, ref_doc=ref, ref_row=t,
                              nilai_berkas=r["satuan"], nilai_acuan=t["satuan"], keyakinan=score, lokasi=loc(d, r, "satuan")))
    return summarize(items, n)


@handler("hitung_capaian")
def h_capaian(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    miss = need_struct(d, [p["realisasi"], p["target"], p["capaian"]])
    if miss:
        return miss
    tol = float(p.get("toleransi", 0.5))
    items, n = [], 0
    for r in d.rows:
        fr, ft, fc = fval(r, p["realisasi"]), fval(r, p["target"]), fval(r, p["capaian"])
        if not (V.is_numeric(fr) and V.is_numeric(ft) and V.is_numeric(fc)):
            continue
        if float(ft["v"]) == 0:
            continue
        n += 1
        hitung = float(fr["v"]) / float(ft["v"]) * 100
        tertulis = float(fc["v"])
        if abs(hitung - tertulis) <= tol or abs(hitung - tertulis * 100) <= tol:
            continue
        items.append(Item(TIDAK_SESUAI, f"Tingkat capaian {row_label(r)} tertulis {V.fmt_num(tertulis)}%, "
                                        f"seharusnya {V.fmt_num(round(hitung, 2))}% (realisasi {V.display(fr)} ÷ target {V.display(ft)} × 100).",
                          kunci=f"{r.get('kunci')}:capaian", field=p["capaian"], doc=d, row=r,
                          nilai_berkas=V.fmt_num(tertulis) + "%", nilai_acuan=f"{V.fmt_num(round(hitung, 2))}% (hasil hitung)",
                          selisih=V.fmt_num(round(tertulis - hitung, 2)), lokasi=loc(d, r, p["capaian"])))
    return summarize(items, n)


@handler("kewajaran")
def h_kewajaran(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    miss = need_struct(d, [p["field"]])
    if miss:
        return miss
    lo, hi = p.get("min"), p.get("max")
    items, n = [], 0
    for r in d.rows:
        f = fval(r, p["field"])
        if not V.is_numeric(f):
            continue
        n += 1
        v = float(f["v"])
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            items.append(Item(PERLU_KLARIFIKASI, f"Nilai {flabel(p['field'])} {V.display(f)} pada {row_label(r)} di luar rentang wajar ({lo}–{hi}).",
                              kunci=f"{r.get('kunci')}:{p['field']}:wajar", field=p["field"], doc=d, row=r,
                              nilai_berkas=V.display(f), nilai_acuan=f"{lo}–{hi}", lokasi=loc(d, r, p["field"])))
    return summarize(items, n)


def _value_by_kode(rows: list[dict], field: str) -> dict[str, tuple[float, dict]]:
    out: dict[str, tuple[float, dict]] = {}
    for r in rows:
        k = r.get("kode")
        f = fval(r, field)
        if k and V.is_numeric(f) and k not in out:
            out[k] = (float(f["v"]), r)
    return out


@handler("jumlah_hierarki")
def h_hierarki(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    miss = need_struct(d, [p["field"], "kode"])
    if miss:
        return miss
    field, tol = p["field"], float(p.get("toleransi", 1))
    vals = _value_by_kode(d.rows, field)
    levels = {r["kode"]: r.get("level") for r in d.rows if r.get("kode")}
    items, n = [], 0
    for parent_level, child_level in (("program", "kegiatan"), ("kegiatan", "subkegiatan")):
        for k, (pv, prow) in vals.items():
            if levels.get(k) != parent_level:
                continue
            children = [(ck, cv) for ck, (cv, _) in vals.items() if levels.get(ck) == child_level and ck.startswith(k + ".")]
            if not children:
                continue
            n += 1
            total = sum(cv for _, cv in children)
            if abs(total - pv) > tol:
                items.append(Item(TIDAK_SESUAI, f"{flabel(field)} {parent_level} {k} ({V.fmt_num(pv)}) tidak sama dengan jumlah {len(children)} "
                                                f"{child_level} di bawahnya ({V.fmt_num(total)}).",
                                  kunci=f"hier:{k}", field=field, doc=d, row=prow, nilai_berkas=V.fmt_num(pv),
                                  nilai_acuan=f"Σ {child_level} = {V.fmt_num(total)}", selisih=V.fmt_num(pv - total),
                                  lokasi=loc(d, prow, field)))
    total_rows = [r for r in d.rows if r.get("level") == "total" and V.is_numeric(fval(r, field))]
    if total_rows:
        progs = sum(v for k, (v, _) in vals.items() if levels.get(k) == "program")
        tr = total_rows[-1]
        tv = float(fval(tr, field)["v"])
        n += 1
        if progs and abs(progs - tv) > tol:
            items.append(Item(TIDAK_SESUAI, f"Baris total {flabel(field)} ({V.fmt_num(tv)}) tidak sama dengan jumlah pagu program ({V.fmt_num(progs)}).",
                              kunci="hier:total", field=field, doc=d, row=tr, nilai_berkas=V.fmt_num(tv),
                              nilai_acuan=f"Σ program = {V.fmt_num(progs)}", selisih=V.fmt_num(tv - progs), lokasi=loc(d, tr, field)))
    return summarize(items, n)


def _doc_total(doc: Doc, field: str, level: str | None = None) -> tuple[float | None, dict | None, str]:
    if level:
        vals = _value_by_kode([r for r in doc.rows if r.get("level") == level], field)
        if vals:
            return sum(v for v, _ in vals.values()), None, f"Σ {level} ({len(vals)} baris)"
    totals = [r for r in doc.rows if r.get("level") == "total" and V.is_numeric(fval(r, field))]
    if totals:
        return float(fval(totals[-1], field)["v"]), totals[-1], "baris total"
    nums = [float(fval(r, field)["v"]) for r in doc.rows if V.is_numeric(fval(r, field))]
    if nums:
        return sum(nums), None, f"Σ seluruh baris ({len(nums)})"
    return None, None, ""


@handler("total_antarberkas")
def h_total(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    b = need_doc(ctx, p["pembanding"])
    if isinstance(b, Outcome):
        return b
    miss = need_struct(d, [p["field"]]) or need_struct(b, [p["field_pembanding"]])
    if miss:
        return miss
    ta, ra, how_a = _doc_total(d, p["field"], p.get("level"))
    tb, rb, how_b = _doc_total(b, p["field_pembanding"], p.get("level_pembanding"))
    if ta is None or tb is None:
        return Outcome(BDV, 0, [], "Total pendanaan tidak dapat dihitung dari salah satu berkas.")
    if abs(ta - tb) <= float(p.get("toleransi", 1)):
        return Outcome(SESUAI, 1, [], f"Total sama: {V.fmt_num(ta)}.")
    it = Item(TIDAK_SESUAI, f"Total {flabel(p['field'])} pada {d.ref()} ({how_a}) berbeda dengan {b.ref()} ({how_b}).",
              kunci="total", field=p["field"], doc=d, row=ra, ref_doc=b, ref_row=rb, nilai_berkas=V.fmt_num(ta),
              nilai_acuan=V.fmt_num(tb), selisih=V.fmt_num(ta - tb), lokasi=loc(d, ra, p["field"]) if ra else d.ref())
    return summarize([it], 1)


@handler("jumlah_total_baris")
def h_total_baris(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    miss = need_struct(d, [p["field"]])
    if miss:
        return miss
    field, tol = p["field"], float(p.get("toleransi", 1))
    items, n, acc = [], 0, 0.0
    for r in d.rows:
        f = fval(r, field)
        if r.get("level") == "total":
            if V.is_numeric(f) and acc:
                n += 1
                if abs(float(f["v"]) - acc) > tol:
                    items.append(Item(TIDAK_SESUAI, f"Baris \"{r.get('uraian') or 'Jumlah'}\" ({V.display(f)}) tidak sama dengan penjumlahan rincian ({V.fmt_num(acc)}).",
                                      kunci=f"jml:{r.get('nomor_baris')}", field=field, doc=d, row=r, nilai_berkas=V.display(f),
                                      nilai_acuan=V.fmt_num(acc), selisih=V.fmt_num(float(f["v"]) - acc), lokasi=loc(d, r, field)))
            acc = 0.0
        elif V.is_numeric(f):
            acc += float(f["v"])
    if n == 0:
        return Outcome(TIDAK_RELEVAN, 0, [], "Tidak ada baris jumlah/total pada tabel.")
    return summarize(items, n)


@handler("duplikasi")
def h_duplikasi(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    if not d.rows:
        return Outcome(BDV, 0, [], "Tidak ada data terstruktur.")
    kunci = p.get("kunci", ["kode", "indikator"])
    m = Matcher([], kunci, 1.0)
    groups: dict[tuple, list[dict]] = {}
    n = 0
    for r in d.rows:
        if r.get("level") == "total":
            continue
        k = m._key(r)
        if not any(k) or (kunci == ["kode", "indikator"] and not k[1] and not k[0]):
            continue
        n += 1
        groups.setdefault(k, []).append(r)
    items = []
    for k, rows in groups.items():
        if len(rows) > 1 and (len(kunci) == 1 or all(k)):
            r = rows[0]
            baris = ", ".join(str(x.get("nomor_baris")) for x in rows)
            items.append(Item(TIDAK_SESUAI, f"Duplikasi {row_label(r)} muncul {len(rows)} kali (baris {baris}).",
                              kunci=f"dup:{'|'.join(k)}", doc=d, row=rows[1], nilai_berkas=f"{len(rows)} kali",
                              nilai_acuan="1 kali", lokasi=loc(d, rows[1]),
                              extra_evidence=[{"row": x, "doc": d} for x in rows[:5]]))
    return summarize(items, n)


_LOKUS_UMUM = {"kabupaten lumajang", "lumajang", "kabupaten", "seluruh kecamatan", "seluruh desa", "se kabupaten",
               "se-kabupaten", "seluruh wilayah", "kab. lumajang", "kab lumajang", "seluruh desa/kelurahan", "seluruh kabupaten"}


@handler("lokus_master")
def h_lokus(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    if not ctx.wilayah:
        return Outcome(BDV, 0, [], "Master kecamatan/desa belum diisi.")
    if not d.has_field(p["field"]):
        return Outcome(BDV, 0, [], f"Kolom lokus tidak dikenali pada {d.ref()}.")
    items, n = [], 0
    for r in d.rows:
        f = fval(r, p["field"])
        if not f or f.get("s") != V.TEKS:
            continue
        n += 1
        tokens = re.split(r"[,;/\n]|\bdan\b", str(f["v"]), flags=re.I)
        bad = []
        for t in tokens:
            t = re.sub(r"^\s*(kec\.?|kecamatan|desa|ds\.?|kel\.?|kelurahan)\s+", "", t.strip(), flags=re.I)
            k = V.norm_key(t)
            if not k or k in _LOKUS_UMUM or k in ctx.wilayah:
                continue
            bad.append(t.strip())
        if bad:
            items.append(Item(PERLU_KLARIFIKASI, f"Lokus \"{', '.join(bad[:5])}\" pada {row_label(r)} tidak ditemukan dalam master wilayah.",
                              kunci=f"{r.get('kunci')}:lokus", field=p["field"], doc=d, row=r, nilai_berkas=str(f["v"])[:200],
                              lokasi=loc(d, r, p["field"])))
    return summarize(items, n)


@handler("keberadaan_acuan")
def h_keberadaan(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    a = need_acuan(ctx, p["acuan"])
    if isinstance(a, Outcome):
        return a
    if not any(r.get("kode") for r in a.rows):
        return Outcome(BDV, 0, [], f"Kode program/kegiatan tidak dikenali pada {a.ref()}.")
    kodes = {r["kode"] for r in a.rows if r.get("kode")}
    items, n, seen = [], 0, set()
    for r in d.rows:
        k = r.get("kode")
        if not k or k in seen or not levels_ok(r, p.get("levels")):
            continue
        seen.add(k)
        n += 1
        if k not in kodes:
            items.append(Item(PERLU_KLARIFIKASI, f"{row_label(r)} tidak ditemukan pada {a.ref()}. Perbedaan dapat sah bila didukung dasar perubahan kebijakan.",
                              kunci=f"ada:{k}", field="kode", doc=d, row=r, ref_doc=a, nilai_berkas=k, nilai_acuan="(tidak ada)",
                              lokasi=loc(d, r, "kode")))
    return summarize(items, n)


@handler("keterakomodasian")
def h_akomodasi(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    a = need_acuan(ctx, p["acuan"])
    if isinstance(a, Outcome):
        return a
    kodes = {r["kode"] for r in d.rows if r.get("kode")}
    items, n, seen = [], 0, set()
    for r in a.rows:
        k = r.get("kode")
        if not k or k in seen:
            continue
        seen.add(k)
        n += 1
        if k not in kodes and not any(x.startswith(k + ".") for x in kodes):
            items.append(Item(PERLU_KLARIFIKASI, f"Prioritas/kewajiban {k} {r.get('uraian') or ''} pada {a.ref()} belum terakomodasi di {d.ref()}.",
                              kunci=f"akom:{k}", doc=d, ref_doc=a, ref_row=r, nilai_berkas="(tidak ada)", nilai_acuan=k,
                              lokasi=d.ref()))
    if n == 0:
        return Outcome(BDV, 0, [], f"Tidak ada kode prioritas yang dapat dibaca pada {a.ref()}.")
    return summarize(items, n)


@handler("banding_teks_acuan")
def h_teks(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    a = need_acuan(ctx, p["acuan"])
    if isinstance(a, Outcome):
        return a
    fa, fb = p["field"], p.get("field_acuan", p["field"])
    ref_vals = {V.norm_text(fval(r, fb)["v"]): r for r in a.rows if fval(r, fb) and fval(r, fb).get("s") == V.TEKS}
    if not ref_vals:
        return Outcome(BDV, 0, [], f"Kolom {flabel(fb)} tidak tersedia pada {a.ref()}.")
    ambang = float(p.get("ambang", 0.9))
    items, n, seen = [], 0, set()
    for r in d.rows:
        f = fval(r, fa)
        if not f or f.get("s") != V.TEKS:
            continue
        t = V.norm_text(f["v"])
        if t in seen:
            continue
        seen.add(t)
        n += 1
        best, s = None, 0.0
        for rv, rr in ref_vals.items():
            sc = V.similarity(t, rv)
            if sc > s:
                best, s = (rv, rr), sc
        if s >= ambang:
            continue
        st = PERLU_KLARIFIKASI if s >= 0.6 else TIDAK_SESUAI
        items.append(Item(st, f"Rumusan {flabel(fa).lower()} \"{t[:150]}\" tidak sama dengan rumusan pada {a.ref()} (kemiripan tertinggi {s:.0%}).",
                          kunci=f"teks:{fa}:{V.norm_key(t)[:80]}", field=fa, doc=d, row=r, ref_doc=a, ref_row=best[1] if best else None,
                          nilai_berkas=t[:300], nilai_acuan=best[0][:300] if best else "(tidak ada)", keyakinan=round(1 - s, 2) if st == PERLU_KLARIFIKASI else 0.9,
                          lokasi=loc(d, r, fa)))
    return summarize(items, n)


def _narasi_text(doc: Doc) -> str:
    return " ".join(V.norm_key(p.get("teks_sumber")) for p in doc.paragraphs)


@handler("indikator_di_narasi")
def h_ind_narasi(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    nd = need_doc(ctx, p["narasi"])
    if isinstance(nd, Outcome):
        return nd
    text = _narasi_text(nd)
    items, n, seen = [], 0, set()
    for r in d.rows:
        ind = r.get("indikator") if p.get("field", "indikator") == "indikator" else V.norm_text((fval(r, p["field"]) or {}).get("v"))
        if not ind:
            continue
        k = V.norm_key(ind)
        if k in seen:
            continue
        seen.add(k)
        n += 1
        if k in text:
            continue
        words = [w for w in k.split() if len(w) > 3]
        hit = sum(1 for w in words if w in text) / len(words) if words else 0
        if hit < 0.8:
            items.append(Item(PERLU_KLARIFIKASI, f"Indikator \"{ind[:150]}\" tidak ditemukan dalam narasi {nd.ref()}.",
                              kunci=f"narasi:{k[:80]}", field="indikator", doc=d, row=r, ref_doc=nd, nilai_berkas=ind[:200],
                              nilai_acuan="(tidak disebut)", lokasi=loc(d, r, "indikator"), keparahan="minor"))
    return summarize(items, n)


def _headings(doc: Doc) -> list[dict]:
    hs = [p for p in doc.paragraphs if p["tipe_rekaman"] == "paragraf" and _is_head(p)]
    return hs


def _is_head(p: dict) -> bool:
    t = p.get("teks_sumber") or ""
    return bool(re.match(r"^(bab\s+[ivx]+\b|[ivx]+\.\s)", t, re.I)) or (len(t) < 90 and t.isupper())


@handler("narasi_sistematika")
def h_sistematika(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    paras = [x for x in d.paragraphs if x["tipe_rekaman"] == "paragraf"]
    if not paras:
        return Outcome(BDV, 0, [], "Narasi dokumen tidak terbaca.")
    heads = _headings(d) or paras
    items = []
    for b in p.get("bagian", []):
        pat = re.compile(b["pola"], re.I)
        if not any(pat.search(V.norm_text(h.get("teks_sumber"))) for h in heads):
            items.append(Item(TIDAK_SESUAI, f"Bagian \"{b['label']}\" tidak ditemukan dalam sistematika dokumen.",
                              kunci=f"bab:{b['label']}", doc=d, lokasi=d.ref(), nilai_berkas="(tidak ada)", nilai_acuan=b["label"]))
    return summarize(items, len(p.get("bagian", [])))


def _in_eval_section(par: dict) -> bool:
    b = (par.get("bagian") or "").lower()
    return bool(re.search(r"bab\s*ii\b|evaluasi", b))


@handler("narasi_tahun")
def h_tahun(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    target = int(p.get("tahun", ctx.tahapan["tahun"]))
    paras = [x for x in d.paragraphs if x["tipe_rekaman"] == "paragraf"]
    if not paras:
        return Outcome(BDV, 0, [], "Narasi dokumen tidak terbaca.")
    pat = re.compile(r"(rencana kerja|renja)[^.]{0,80}?tahun\s+(20\d\d)", re.I)
    items = []
    for i, par in enumerate(paras):
        t = par.get("teks_sumber") or ""
        for m in pat.finditer(t):
            y = int(m.group(2))
            if y == target:
                continue
            awal = i < 40 or _is_head(par)
            if awal:
                st = TIDAK_SESUAI
            elif _in_eval_section(par) and y < target:
                continue  # wajar: evaluasi tahun lalu
            else:
                st = PERLU_KLARIFIKASI
            items.append(Item(st, f"Penulisan tahun perencanaan \"{m.group(0)[:120]}\" (tertulis {y}, seharusnya {target}).",
                              kunci=f"tahun:{par.get('nomor_halaman')}:{par.get('nomor_baris')}:{y}", doc=d, row=par,
                              nilai_berkas=str(y), nilai_acuan=str(target), lokasi=loc(d, par),
                              extra_evidence=[{"teks": t[:500]}]))
    return summarize(items, len(paras))


@handler("narasi_tahun_lama")
def h_tahun_lama(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    target = int(p.get("tahun", ctx.tahapan["tahun"]))
    paras = [x for x in d.paragraphs if x["tipe_rekaman"] == "paragraf"]
    if not paras:
        return Outcome(BDV, 0, [], "Narasi dokumen tidak terbaca.")
    pat = re.compile(r"(tahun anggaran|tahun rencana|\bT\.?A\.?)\s+(20\d\d)", re.I)
    items = []
    for par in paras:
        if _in_eval_section(par):
            continue
        t = par.get("teks_sumber") or ""
        for m in pat.finditer(t):
            y = int(m.group(2))
            if y < target:
                items.append(Item(PERLU_KLARIFIKASI, f"Narasi menyebut \"{m.group(0)}\" di luar bagian evaluasi; kemungkinan masih memakai data tahun sebelumnya.",
                                  kunci=f"lama:{par.get('nomor_halaman')}:{par.get('nomor_baris')}:{y}", doc=d, row=par,
                                  nilai_berkas=str(y), nilai_acuan=str(target), lokasi=loc(d, par), keparahan="minor",
                                  extra_evidence=[{"teks": t[:500]}]))
    return summarize(items, len(paras))


def _strip_label(nama: str) -> str:
    return re.sub(r"^\[.*?\]\s*", "", nama or "").strip()


@handler("narasi_nama_pd")
def h_nama_pd(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    paras = [x for x in d.paragraphs if x["tipe_rekaman"] == "paragraf"]
    if not paras:
        return Outcome(BDV, 0, [], "Narasi dokumen tidak terbaca.")
    text = _narasi_text(d)
    nama = V.norm_key(_strip_label(ctx.pd["nama"]))
    singkat = V.norm_key(ctx.pd.get("singkatan") or "")
    items = []
    if nama and nama not in text and not (singkat and re.search(rf"\b{re.escape(singkat)}\b", text)):
        items.append(Item(TIDAK_SESUAI, f"Nama Perangkat Daerah \"{_strip_label(ctx.pd['nama'])}\" tidak ditemukan dalam dokumen.",
                          kunci="namapd", doc=d, lokasi=d.ref(), nilai_berkas="(tidak disebut)", nilai_acuan=_strip_label(ctx.pd["nama"])))
    awal = " ".join(V.norm_key(x.get("teks_sumber")) for x in paras[:60])
    for other in ctx.other_pd_names:
        o = V.norm_key(_strip_label(other))
        if len(o) > 8 and o in awal and o != nama and o not in nama:
            items.append(Item(PERLU_KLARIFIKASI, f"Dokumen menyebut nama Perangkat Daerah lain (\"{_strip_label(other)}\") pada bagian awal; periksa kemungkinan salin-tempel.",
                              kunci=f"pdlain:{o[:60]}", doc=d, lokasi=d.ref(), nilai_berkas=_strip_label(other),
                              nilai_acuan=_strip_label(ctx.pd["nama"])))
    return summarize(items, 1 + len(ctx.other_pd_names))


@handler("narasi_placeholder")
def h_placeholder(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    paras = [x for x in d.paragraphs if x["tipe_rekaman"] == "paragraf"]
    if not paras:
        return Outcome(BDV, 0, [], "Narasi dokumen tidak terbaca.")
    pats = [re.compile(x, re.I) for x in p.get("pola", [])]
    items = []
    for par in paras:
        t = par.get("teks_sumber") or ""
        if re.search(r"\.{5,}\s*\d+\s*$", t):  # baris daftar isi
            continue
        for pt in pats:
            m = pt.search(t)
            if m:
                items.append(Item(TIDAK_SESUAI, f"Bagian dokumen belum terisi (\"{t[:120]}\").",
                                  kunci=f"ph:{par.get('nomor_halaman')}:{par.get('nomor_baris')}", doc=d, row=par,
                                  nilai_berkas=m.group(0), lokasi=loc(d, par), extra_evidence=[{"teks": t[:500]}]))
                break
    # bab tanpa isi: dua heading berurutan
    for a, b in zip(paras, paras[1:]):
        if re.match(r"^bab\s+[ivx]+\b", a.get("teks_sumber") or "", re.I) and re.match(r"^bab\s+[ivx]+\b", b.get("teks_sumber") or "", re.I):
            items.append(Item(TIDAK_SESUAI, f"\"{a['teks_sumber'][:80]}\" tidak memiliki isi.", kunci=f"kosong:{a['teks_sumber'][:40]}",
                              doc=d, row=a, lokasi=loc(d, a)))
    return summarize(items, len(paras))


@handler("narasi_tabel_wajib")
def h_tabel_wajib(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    text = " ".join((x.get("teks_sumber") or "").lower() for x in d.all_records)
    if not text.strip():
        return Outcome(BDV, 0, [], "Dokumen tidak terbaca.")
    items = []
    for t in p.get("tabel", []):
        if not re.search(t["pola"], text, re.I):
            items.append(Item(TIDAK_SESUAI, f"{t['label']} tidak ditemukan dalam dokumen.", kunci=f"tbl:{t['label']}",
                              doc=d, lokasi=d.ref(), nilai_berkas="(tidak ada)", nilai_acuan=t["label"]))
    return summarize(items, len(p.get("tabel", [])))


@handler("narasi_angka")
def h_narasi_angka(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    b = need_doc(ctx, p["pembanding"])
    if isinstance(b, Outcome):
        return b
    total, _, how = _doc_total(b, p["field_pembanding"], p.get("level_pembanding"))
    if total is None:
        return Outcome(BDV, 0, [], f"Total pagu tidak dapat dihitung dari {b.ref()}.")
    found = []
    for par in d.paragraphs:
        t = par.get("teks_sumber") or ""
        if not re.search(r"pagu|anggaran|pendanaan|total|jumlah|rp", t, re.I):
            continue
        for m in re.finditer(r"(?:rp\.?\s*)?(\d{1,3}(?:[.,]\d{3}){2,}(?:,\d+)?)", t, re.I):
            v = V.parse_number(m.group(1))
            if v is not None and v >= 1_000_000:
                found.append((v, par, m.group(0)))
    if any(abs(v - total) <= 1 for v, _, _ in found):
        return Outcome(SESUAI, 1, [], f"Total pagu {V.fmt_num(total)} disebut dalam narasi.")
    if not found:
        it = Item(PERLU_KLARIFIKASI, f"Narasi tidak menyebut total pagu; total menurut {b.ref()} ({how}) adalah Rp {V.fmt_num(total)}.",
                  kunci="angka:none", doc=d, ref_doc=b, nilai_berkas="(tidak disebut)", nilai_acuan=V.fmt_num(total), lokasi=d.ref(), keparahan="minor")
        return summarize([it], 1)
    biggest = max(found, key=lambda x: x[0])
    it = Item(PERLU_KLARIFIKASI, f"Angka pagu dalam narasi ({biggest[2]}) tidak sama dengan total pagu {b.ref()} ({how}) Rp {V.fmt_num(total)}.",
              kunci="angka:beda", doc=d, row=biggest[1], ref_doc=b, nilai_berkas=V.fmt_num(biggest[0]), nilai_acuan=V.fmt_num(total),
              selisih=V.fmt_num(biggest[0] - total), lokasi=loc(d, biggest[1]))
    return summarize([it], 1)


@handler("perubahan_antartahapan")
def h_perubahan(ctx: Context, p: dict, rule: dict) -> Outcome:
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    prev = ctx.prev_docs.get(p["dokumen"])
    if ctx.prev_tahapan_nama is None:
        return Outcome(TIDAK_RELEVAN, 0, [], "Tahapan pertama; tidak ada tahapan sebelumnya.")
    if not prev or not prev.readable:
        return Outcome(BDV, 0, [], f"Berkas {p['dokumen']} pada tahapan {ctx.prev_tahapan_nama} tidak tersedia/terbaca.")
    from .diff import diff_rows

    ch = diff_rows(prev.rows, d.rows, p.get("fields", []))
    items = []
    for r in ch["ditambah"]:
        items.append(Item(PERLU_KLARIFIKASI, f"Ditambahkan dibanding {ctx.prev_tahapan_nama}: {row_label(r)}.",
                          kunci=f"tambah:{r.get('kunci')}", doc=d, row=r, ref_doc=prev, nilai_berkas="baru", nilai_acuan="(tidak ada)",
                          lokasi=loc(d, r), keparahan="minor"))
    for r in ch["dihapus"]:
        items.append(Item(PERLU_KLARIFIKASI, f"Dihapus dibanding {ctx.prev_tahapan_nama}: {row_label(r)}.",
                          kunci=f"hapus:{r.get('kunci')}", doc=d, ref_doc=prev, ref_row=r, nilai_berkas="(tidak ada)",
                          nilai_acuan=row_label(r)[:200], lokasi=d.ref(), keparahan="minor"))
    for c in ch["diubah"]:
        for f, (old, new) in c["perubahan"].items():
            items.append(Item(PERLU_KLARIFIKASI, f"{flabel(f)} {row_label(c['baru'])} berubah dibanding {ctx.prev_tahapan_nama}.",
                              kunci=f"ubah:{c['baru'].get('kunci')}:{f}", field=f, doc=d, row=c["baru"], ref_doc=prev, ref_row=c["lama"],
                              nilai_berkas=new, nilai_acuan=old, lokasi=loc(d, c["baru"], f), keparahan="minor"))
    return summarize(items, ch["dibandingkan"], f"Dibandingkan dengan {prev.ref()} ({ctx.prev_tahapan_nama}).")


@handler("ai_substansi")
def h_ai(ctx: Context, p: dict, rule: dict) -> Outcome:
    from ..ai import analyze_document, ai_status

    ok, why = ai_status()
    if not ok:
        return Outcome(BDV, 0, [], f"Analisis AI tidak dijalankan: {why}. Lakukan pemeriksaan substansi secara manual.")
    d = need_doc(ctx, p["dokumen"])
    if isinstance(d, Outcome):
        return d
    try:
        res = analyze_document(ctx, d, p.get("fokus", ""))
    except Exception as e:  # kegagalan AI tidak boleh menjadi kesimpulan
        return Outcome(BDV, 0, [], f"Analisis AI gagal: {e}")
    items = []
    for t in res:
        items.append(Item(t["status"], f"[AI] {t['aspek']}: {t['fakta']}" + (f" Interpretasi: {t['interpretasi']}" if t.get("interpretasi") else ""),
                          kunci=f"ai:{V.norm_key(t['aspek'])[:60]}:{V.norm_key(t['fakta'])[:60]}", doc=d,
                          nilai_berkas=t.get("kutipan_bukti"), lokasi=f"{d.ref()} – {t.get('lokasi_bukti') or 'lokasi tidak disebut'}",
                          keyakinan=t.get("keyakinan", 0.5), keparahan=t.get("keparahan"), rekomendasi=t.get("rekomendasi"),
                          extra_evidence=[{"teks": t.get("kutipan_bukti"), "rekomendasi": t.get("rekomendasi")}]))
    return summarize(items, max(1, len(items)), "Hasil AI bersifat usulan dan wajib dikonfirmasi verifikator.")


def comparison_table(ctx: Context, rule: dict) -> dict:
    """Tabel persandingan lengkap (termasuk baris yang sesuai) untuk aturan perbandingan nilai."""
    from ..db import loads

    p = loads(rule["parameter"], {}) or {}
    t = rule["tipe"]
    if t not in ("banding_acuan", "banding_antarberkas", "konsistensi_satuan"):
        return {"pesan": "Tabel persandingan rinci tersedia untuk aturan perbandingan nilai antardokumen. "
                         "Untuk aturan ini, lihat daftar temuan pada workspace.", "rows": []}
    d = ctx.docs.get(p.get("dokumen"))
    ref = ctx.acuan.get(p["acuan"]) if p.get("acuan") else ctx.docs.get(p.get("pembanding"))
    if not d or not ref or not d.readable or not ref.readable:
        return {"pesan": "Berkas atau dokumen pembanding belum tersedia/terbaca – Belum Dapat Diverifikasi.", "rows": []}
    fa = p.get("field", "satuan")
    fb = p.get("field_acuan") or p.get("field_pembanding") or fa
    m = Matcher(ref.rows, p.get("kunci", ["kode", "indikator"]), ctx.similarity_threshold, bool(p.get("abaikan_level")))
    tol = float(p.get("toleransi", 0))
    out = []
    for r in d.rows:
        if r.get("level") == "total" or not (r.get("kode") or r.get("indikator")):
            continue
        tr, score = m.match(r)
        if t == "konsistensi_satuan":
            va, vb = r.get("satuan") or "", (tr or {}).get("satuan") or ""
            if not tr:
                st = "Tidak ada padanan"
            else:
                st = SESUAI if norm_satuan(va) == norm_satuan(vb) else TIDAK_SESUAI
        else:
            va, vb = V.display(fval(r, fa)), V.display(fval(tr, fb)) if tr else "-"
            if not tr:
                st = "Tidak ada padanan"
            else:
                res, _ = compare_values(fval(r, fa), fval(tr, fb), tol)
                st = {"sama": SESUAI, "beda": TIDAK_SESUAI}.get(res, BDV)
        if tr and score < 1 and st == SESUAI:
            st = PERLU_KLARIFIKASI
        out.append({"label": row_label(r), "a": va, "b": vb, "a_loc": loc(d, r, fa), "b_loc": loc(ref, tr, fb) if tr else "-",
                    "status": st, "kemiripan": score if tr else None})
    return {"pesan": f"{d.ref()} ↔ {ref.ref()}", "rows": out, "label_a": f"{flabel(fa)} ({d.jenis})",
            "label_b": f"{flabel(fb)} ({ref.jenis})"}
