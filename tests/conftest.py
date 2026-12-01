import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


USE_PG = os.environ.get("SV_TEST_PG") == "1"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    if USE_PG:  # jalankan suite terhadap PostgreSQL sungguhan (lihat tests/pg_shim.py)
        import subprocess

        from tests import pg_shim

        sys.modules["psycopg"] = pg_shim
        args = ["-h", "/tmp", "-p", "55432", "-U", "sv"]
        subprocess.run(["dropdb", *args, "--if-exists", "svtest"], check=True)
        subprocess.run(["createdb", *args, "svtest"], check=True)
        monkeypatch.setenv("DATABASE_URL", "postgresql://sv@localhost:55432/svtest")
    else:
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'uji.db'}")
    monkeypatch.setenv("SIVERENJA_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("SIVERENJA_RUN_WORKER", "0")
    monkeypatch.setenv("SIVERENJA_ADMIN_PASSWORD", "AdminUji2028!")
    monkeypatch.setenv("SIVERENJA_OCR_ENABLED", "0")
    from app import config, db

    config.reload_settings()
    db.reset_db()
    db.get_db().migrate()
    from app.seed import seed_base, seed_demo

    seed_base(verbose=False)
    demo = seed_demo()
    yield demo
    db.reset_db()


class Client:
    def __init__(self, tc):
        self.tc = tc
        self.csrf = None

    def login(self, username, password):
        r = self.tc.post("/login", data={"username": username, "password": password, "next": "/"}, follow_redirects=False)
        assert r.status_code == 303, r.text[:500]
        self.refresh_csrf()
        return r

    def refresh_csrf(self, path="/"):
        r = self.tc.get(path)
        m = re.search(r'name="csrf" content="([^"]+)"', r.text)
        self.csrf = m.group(1) if m else None

    def get(self, *a, **k):
        return self.tc.get(*a, **k)

    def post(self, url, data=None, files=None, **k):
        data = dict(data or {})
        data["csrf_token"] = self.csrf
        return self.tc.post(url, data=data, files=files, follow_redirects=k.pop("follow_redirects", False), **k)


@pytest.fixture()
def app_client(env):
    from starlette.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as tc:
        yield tc


@pytest.fixture()
def make_client(env):
    from starlette.testclient import TestClient

    from app.main import create_app

    app = create_app()
    clients = []

    def _make(username, password="UjiCoba2028!"):
        tc = TestClient(app)
        tc.__enter__()
        clients.append(tc)
        c = Client(tc)
        c.login(username, password)
        return c

    yield _make
    for tc in clients:
        tc.__exit__(None, None, None)
