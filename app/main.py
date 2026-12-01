"""Titik masuk aplikasi SIVERENJA (ASGI)."""
from __future__ import annotations

import contextlib
import threading
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, jobs, routes_ba, routes_core, routes_docs, routes_master, routes_verif
from .db import get_db
from .seed import seed_base
from .web import error_page

STATIC_DIR = Path(__file__).resolve().parent / "static"


class SecurityHeaders:
    """Header keamanan (pure ASGI agar tidak mengganggu streaming/form)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def _send(message):
            if message["type"] == "http.response.start":
                h = message.setdefault("headers", [])
                existing = {k.lower() for k, _ in h}
                add = {
                    b"x-content-type-options": b"nosniff",
                    b"x-frame-options": b"SAMEORIGIN",
                    b"referrer-policy": b"same-origin",
                    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
                    b"content-security-policy": (b"default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                                 b"script-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'"),
                }
                if config.settings.cookie_secure:
                    add[b"strict-transport-security"] = b"max-age=31536000; includeSubDomains"
                for k, v in add.items():
                    if k not in existing:
                        h.append((k, v))
            await send(message)

        await self.app(scope, receive, _send)


_init_lock = threading.Lock()
_initialized = False


def ensure_initialized() -> None:
    """Migrasi + data dasar, sekali per proses (dipanggil dari lifespan, atau request pertama di serverless)."""
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        get_db().migrate()
        seed_base()
        config.settings.storage_dir.mkdir(parents=True, exist_ok=True)
        _initialized = True


class ServerlessSupport:
    """Untuk Vercel: inisialisasi saat request pertama (lifespan tidak dijamin berjalan) dan
    memproses antrian pekerjaan setelah request yang mengubah data (tidak ada thread worker)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if not _initialized:
            await run_in_threadpool(ensure_initialized)
        await self.app(scope, receive, send)
        if config.settings.jobs_inline and scope.get("method") == "POST":
            try:
                await run_in_threadpool(jobs.process_pending, 20)
            except Exception:
                import traceback

                traceback.print_exc()


@contextlib.asynccontextmanager
async def lifespan(app):
    await run_in_threadpool(ensure_initialized)
    if config.settings.run_worker:
        jobs.start_worker()
    yield
    jobs.stop_worker()


async def not_found(request: Request, exc):
    if request.url.path.startswith("/static/"):
        return PlainTextResponse("Tidak ditemukan", status_code=404)
    return error_page(request, 404, "Halaman tidak ditemukan.")


async def server_error(request: Request, exc):
    import traceback

    traceback.print_exc()
    return error_page(request, 500, "Terjadi kesalahan pada server. Silakan coba lagi atau hubungi administrator.")


async def health(request: Request):
    return PlainTextResponse("ok")


def create_app() -> Starlette:
    routes = [Route("/sehat", health), Mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static"),
              *routes_core.routes, *routes_master.routes, *routes_docs.routes, *routes_verif.routes, *routes_ba.routes]
    return Starlette(debug=False, routes=routes, lifespan=lifespan,
                     middleware=[Middleware(ServerlessSupport), Middleware(SecurityHeaders), Middleware(GZipMiddleware, minimum_size=2000)],
                     exception_handlers={404: not_found, 500: server_error})


app = create_app()
