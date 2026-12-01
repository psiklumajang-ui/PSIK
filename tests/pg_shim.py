"""Shim KHUSUS PENGUJIAN: meniru antarmuka minimal psycopg memakai klien `psql`.

Dipakai hanya untuk menjalankan test suite terhadap PostgreSQL di lingkungan tanpa driver psycopg.
Tidak dipakai di produksi (produksi memakai psycopg asli dari requirements.txt).
"""
from __future__ import annotations

import json
import os
import re
import subprocess

PSQL_ARGS = os.environ.get("PG_SHIM_ARGS", "-h /tmp -p 55432 -U sv -d svtest").split()


def _lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _bind(sql: str, params) -> str:
    params = list(params or [])
    out, i, in_str = [], 0, False
    j = 0
    while j < len(sql):
        ch = sql[j]
        if ch == "'":
            in_str = not in_str
        if not in_str and sql.startswith("%s", j):
            out.append(_lit(params[i]))
            i += 1
            j += 2
            continue
        out.append(ch)
        j += 1
    return "".join(out)


def _run(sql: str) -> str:
    p = subprocess.run(["psql", *PSQL_ARGS, "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"PG error: {p.stderr.strip()}\nSQL: {sql[:500]}")
    return p.stdout


class Cursor:
    def __init__(self):
        self.description = None
        self.rowcount = -1
        self._rows = []

    def execute(self, sql, params=()):
        q = _bind(sql, params).strip().rstrip(";")
        head = q.lstrip("(").split(None, 1)[0].upper()
        returning = re.search(r"\bRETURNING\b", q, re.I)
        if head in ("SELECT", "WITH") or returning:
            if returning:
                wrapped = f"WITH t AS ({q}) SELECT row_to_json(t) FROM t"
            else:
                wrapped = f"SELECT row_to_json(t) FROM ({q}) t"
            out = _run(wrapped)
            objs = [json.loads(line) for line in out.splitlines() if line.strip()]
            if objs:
                cols = list(objs[0].keys())
            else:
                cols = self._cols(q) if not returning else ["id"]
            self.description = [(c,) for c in cols]
            self._rows = [tuple(o.get(c) for c in cols) for o in objs]
            self.rowcount = len(self._rows)
        else:
            if head in ("UPDATE", "DELETE", "INSERT"):
                out = _run(f"WITH t AS ({q} RETURNING 1) SELECT count(*) FROM t")
                self.rowcount = int(out.strip() or 0)
            else:
                _run(q)
                self.rowcount = -1
            self.description = None
            self._rows = []

    @staticmethod
    def _cols(q):
        out = subprocess.run(["psql", *PSQL_ARGS, "-X", "-q", "-A", "-F", "\x1f", "-c", q + " LIMIT 0"], capture_output=True, text=True).stdout
        first = out.splitlines()[0] if out else ""
        return first.split("\x1f") if first else []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class Conn:
    def cursor(self):
        return Cursor()

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def connect(url, autocommit=False):
    return Conn()
