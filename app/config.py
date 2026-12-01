"""Konfigurasi aplikasi dari environment variables."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _bool(name: str, default: bool) -> bool:
    v = _env(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "ya", "yes", "on")


class Settings:
    def __init__(self) -> None:
        self.app_name = "SIVERENJA"
        self.env = _env("SIVERENJA_ENV", "development")
        # Vercel (serverless): disk hanya /tmp & sementara, tanpa thread latar belakang, tanpa Tesseract.
        self.serverless = bool(_env("VERCEL"))
        data_dir = Path("/tmp/siverenja") if self.serverless else BASE_DIR / "data"
        # sqlite:///path/to/file.db  atau  postgresql://user:pass@host:5432/db
        self.database_url = _env("DATABASE_URL", _env("POSTGRES_URL", f"sqlite:///{data_dir / 'siverenja.db'}"))
        self.storage_dir = Path(_env("SIVERENJA_STORAGE_DIR", str(data_dir / "storage")))
        # Lokasi berkas unggahan: "disk" (direktori storage_dir) atau "db" (tabel berkas_blob di database)
        self.storage_backend = _env("SIVERENJA_STORAGE_BACKEND", "db" if self.serverless else "disk")
        # Proses antrian pekerjaan langsung setelah request selesai (tanpa worker terpisah)
        self.jobs_inline = _bool("SIVERENJA_JOBS_INLINE", self.serverless)
        self.secret_key = _env("SIVERENJA_SECRET_KEY", "dev-only-ganti-di-produksi")
        self.session_hours = int(_env("SIVERENJA_SESSION_HOURS", "8"))
        self.cookie_secure = _bool("SIVERENJA_COOKIE_SECURE", self.env == "production")
        self.max_upload_mb = int(_env("SIVERENJA_MAX_UPLOAD_MB", "4" if self.serverless else "25"))  # Vercel: batas body 4,5 MB
        self.max_unzipped_mb = int(_env("SIVERENJA_MAX_UNZIPPED_MB", "200"))
        self.run_worker = _bool("SIVERENJA_RUN_WORKER", not self.serverless)
        self.ocr_enabled = _bool("SIVERENJA_OCR_ENABLED", not self.serverless)
        self.ocr_lang = _env("SIVERENJA_OCR_LANG", "ind+eng")
        # Konfigurasi AI (opsional). Kunci API hanya dari environment.
        self.ai_api_key = _env("SIVERENJA_AI_API_KEY")
        self.ai_base_url = _env("SIVERENJA_AI_BASE_URL", "https://api.anthropic.com")
        self.ai_provider = _env("SIVERENJA_AI_PROVIDER", "anthropic")  # anthropic | openai
        self.ai_model = _env("SIVERENJA_AI_MODEL", "")
        self.ai_timeout = int(_env("SIVERENJA_AI_TIMEOUT", "90"))
        self.initial_admin_password = _env("SIVERENJA_ADMIN_PASSWORD")

        if self.env == "production" and self.secret_key.startswith("dev-only"):
            raise RuntimeError("SIVERENJA_SECRET_KEY wajib diisi pada lingkungan produksi.")

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith(("postgres://", "postgresql://"))


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
