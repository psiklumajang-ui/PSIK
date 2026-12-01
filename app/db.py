"""Lapisan akses database tipis untuk SQLite (pengembangan/uji) dan PostgreSQL (produksi).

Semua query memakai placeholder `?` dan parameter terikat (aman dari SQL injection);
untuk PostgreSQL placeholder dikonversi menjadi `%s`.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import config

_local = threading.local()
MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


class Row(dict):
    """Baris hasil query yang dapat diakses sebagai dict maupun atribut."""

    def __getattr__(self, item):
        try:
            return self[item]
        except KeyError as e:
            raise AttributeError(item) from e


class Database:
    def __init__(self, url: str):
        self.url = url
        self.is_pg = url.startswith(("postgres://", "postgresql://"))
        self._lock = threading.RLock()

    # -- koneksi -----------------------------------------------------------
    def _connect(self):
        if self.is_pg:
            import psycopg  # type: ignore

            return psycopg.connect(self.url, autocommit=False)
        path = self.url.replace("sqlite:///", "", 1)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30, check_same_thread=False)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 30000")
        return conn

    def conn(self):
        key = f"conn_{id(self)}"
        c = getattr(_local, key, None)
        if c is None:
            c = self._connect()
            setattr(_local, key, c)
        return c

    def close_thread_conn(self):
        key = f"conn_{id(self)}"
        c = getattr(_local, key, None)
        if c is not None:
            try:
                c.close()
            finally:
                setattr(_local, key, None)

    def _sql(self, sql: str) -> str:
        if self.is_pg:
            # ganti ? yang bukan di dalam string literal
            out, in_str = [], False
            for ch in sql:
                if ch == "'":
                    in_str = not in_str
                if ch == "?" and not in_str:
                    out.append("%s")
                else:
                    out.append(ch)
            return "".join(out)
        return sql

    # -- eksekusi ----------------------------------------------------------
    def _cursor(self, sql: str, params: Iterable[Any] = ()):
        c = self.conn()
        cur = c.cursor()
        cur.execute(self._sql(sql), tuple(params))
        return cur

    @staticmethod
    def _rows(cur) -> list[Row]:
        if cur.description is None:
            return []
        cols = [d[0] for d in cur.description]
        return [Row(zip(cols, r)) for r in cur.fetchall()]

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[Row]:
        with self._lock:
            cur = self._cursor(sql, params)
            rows = self._rows(cur)
            self._autocommit()
            return rows

    def one(self, sql: str, params: Iterable[Any] = ()) -> Row | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        r = self.one(sql, params)
        if r is None:
            return None
        return next(iter(r.values()))

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self._lock:
            cur = self._cursor(sql, params)
            n = cur.rowcount
            self._autocommit()
            return n

    def insert(self, table: str, data: dict[str, Any]) -> int:
        _check_ident(table)
        cols = list(data.keys())
        for c in cols:
            _check_ident(c)
        sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)}) RETURNING id"
        with self._lock:
            cur = self._cursor(sql, [data[c] for c in cols])
            new_id = cur.fetchone()[0]
            self._autocommit()
            return new_id

    def update(self, table: str, row_id: Any, data: dict[str, Any], key: str = "id") -> int:
        _check_ident(table)
        _check_ident(key)
        if not data:
            return 0
        for c in data:
            _check_ident(c)
        sets = ", ".join(f"{c} = ?" for c in data)
        return self.execute(f"UPDATE {table} SET {sets} WHERE {key} = ?", [*data.values(), row_id])

    # -- transaksi ---------------------------------------------------------
    def _autocommit(self):
        if getattr(_local, f"tx_{id(self)}", 0) == 0:
            self.conn().commit()

    @contextmanager
    def transaction(self):
        key = f"tx_{id(self)}"
        depth = getattr(_local, key, 0)
        setattr(_local, key, depth + 1)
        try:
            yield self
            if depth == 0:
                self.conn().commit()
        except BaseException:
            if depth == 0:
                self.conn().rollback()
            raise
        finally:
            setattr(_local, key, depth)

    # -- migrasi -----------------------------------------------------------
    def migrate(self) -> list[str]:
        pk = "BIGSERIAL PRIMARY KEY" if self.is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        applied: set[str] = set()
        try:
            applied = {r["versi"] for r in self.all("SELECT versi FROM schema_migrations")}
        except Exception:
            self.conn().rollback()
        done = []
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if f.stem in applied:
                continue
            sql = f.read_text(encoding="utf-8").replace("{PK}", pk).replace("{BLOB}", "BYTEA" if self.is_pg else "BLOB")
            with self._lock:
                c = self.conn()
                if self.is_pg:
                    c.cursor().execute(sql)
                else:
                    c.executescript(sql)
                c.cursor().execute(self._sql("INSERT INTO schema_migrations (versi, diterapkan_pada) VALUES (?, ?)"), (f.stem, now()))
                c.commit()
            done.append(f.stem)
        return done


_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _check_ident(name: str) -> None:
    if not _IDENT.match(name):
        raise ValueError(f"Identifier tidak valid: {name!r}")


_db: Database | None = None


def get_db() -> Database:
    global _db
    if _db is None or _db.url != config.settings.database_url:
        _db = Database(config.settings.database_url)
    return _db


def reset_db() -> None:
    global _db
    if _db is not None:
        _db.close_thread_conn()
    _db = None
