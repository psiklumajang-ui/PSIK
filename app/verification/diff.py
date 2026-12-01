"""Deteksi perubahan antarversi maupun antartahapan berdasarkan kunci baris."""
from __future__ import annotations

from ..extraction import values as V

DEFAULT_FIELDS = ["uraian", "indikator", "satuan", "target_2026", "target_2027", "target_2028", "target_2029",
                  "pagu_2028", "pagu_2029", "lokus", "sumber_dana", "kelompok_sasaran"]


def _k(r: dict) -> str:
    return r.get("kunci") or f"baris:{r.get('sheet')}:{r.get('nomor_baris')}"


def _val(r: dict, f: str) -> str:
    if f in ("uraian", "indikator", "satuan") and r.get(f):
        return V.norm_text(r[f])
    fv = (r.get("fields") or {}).get(f)
    return V.display(fv) if fv else ""


def diff_rows(old: list[dict], new: list[dict], fields: list[str] | None = None) -> dict:
    fields = fields or DEFAULT_FIELDS
    om = {}
    for r in old:
        if r.get("level") != "total":
            om.setdefault(_k(r), r)
    nm = {}
    for r in new:
        if r.get("level") != "total":
            nm.setdefault(_k(r), r)
    added = [nm[k] for k in nm if k not in om]
    removed = [om[k] for k in om if k not in nm]
    changed = []
    for k in nm:
        if k not in om:
            continue
        a, b = om[k], nm[k]
        ch = {}
        for f in fields:
            va, vb = _val(a, f), _val(b, f)
            if va != vb and V.norm_key(va) != V.norm_key(vb):
                ch[f] = (va or "(kosong)", vb or "(kosong)")
        if ch:
            changed.append({"lama": a, "baru": b, "perubahan": ch})
    return {"ditambah": added, "dihapus": removed, "diubah": changed, "dibandingkan": len(set(om) | set(nm))}


def diff_narasi(old: list[dict], new: list[dict]) -> dict:
    """Perbandingan narasi per paragraf (untuk Draft Renja)."""
    from difflib import SequenceMatcher

    a = [V.norm_text(p.get("teks_sumber")) for p in old if p.get("tipe_rekaman") == "paragraf"]
    b = [V.norm_text(p.get("teks_sumber")) for p in new if p.get("tipe_rekaman") == "paragraf"]
    sm = SequenceMatcher(None, a, b, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        ops.append({"jenis": {"replace": "diubah", "delete": "dihapus", "insert": "ditambah"}[tag],
                    "lama": a[i1:i2][:20], "baru": b[j1:j2][:20]})
    return {"rasio_kesamaan": round(sm.ratio(), 3), "perubahan": ops[:200]}
