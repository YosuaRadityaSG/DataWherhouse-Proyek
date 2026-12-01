"""Konfigurasi koneksi database dan path proyek dari file .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

# Root direktori proyek
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class ConfigurationError(RuntimeError):
    """Dilempar ketika konfigurasi koneksi belum lengkap atau masih placeholder."""


@dataclass(frozen=True)
class Settings:
    cockroach_host: str
    cockroach_port: int
    cockroach_user: str
    cockroach_password: str
    cockroach_database: str
    cockroach_sslmode: str
    duckdb_lake_path: Path
    duckdb_dw_path: Path
    backend_host: str
    backend_port: int
    cors_origins: list[str]

    @property
    def is_cockroach_configured(self) -> bool:
        placeholders = {
            "",
            "<HOST_COCKROACHDB_ANDA>",
            "<USER_COCKROACHDB_ANDA>",
        }
        return (
            self.cockroach_host not in placeholders
            and self.cockroach_user not in placeholders
            and bool(self.cockroach_database)
        )

    @property
    def cockroach_dsn(self) -> str:
        if not self.is_cockroach_configured:
            raise ConfigurationError(
                "Konfigurasi CockroachDB di .env belum diisi atau masih placeholder. "
                "Salin .env.example menjadi .env lalu isi COCKROACH_HOST, COCKROACH_PORT, "
                "COCKROACH_USER, dan COCKROACH_DATABASE."
            )
        user = quote_plus(self.cockroach_user)
        if self.cockroach_password:
            auth = f"{user}:{quote_plus(self.cockroach_password)}"
        else:
            auth = user
        return (
            f"postgresql://{auth}@{self.cockroach_host}:{self.cockroach_port}/"
            f"{self.cockroach_database}?sslmode={self.cockroach_sslmode}"
        )


def _resolve_path(raw_path: str) -> Path:
    p = Path(raw_path)
    if not p.is_absolute():
        p = (PROJECT_ROOT / p).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    cors_raw = os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    return Settings(
        cockroach_host=os.getenv("COCKROACH_HOST", "<HOST_COCKROACHDB_ANDA>").strip(),
        cockroach_port=int(os.getenv("COCKROACH_PORT", "26257")),
        cockroach_user=os.getenv("COCKROACH_USER", "<USER_COCKROACHDB_ANDA>").strip(),
        cockroach_password=os.getenv("COCKROACH_PASSWORD", ""),
        cockroach_database=os.getenv("COCKROACH_DATABASE", "warehouse_oltp").strip(),
        cockroach_sslmode=os.getenv("COCKROACH_SSLMODE", "disable").strip(),
        duckdb_lake_path=_resolve_path(
            os.getenv("DUCKDB_LAKE_PATH", "./data/warehouse_lake.duckdb")
        ),
        duckdb_dw_path=_resolve_path(
            os.getenv("DUCKDB_DW_PATH", "./data/warehouse_dw.duckdb")
        ),
        backend_host=os.getenv("BACKEND_HOST", "0.0.0.0").strip(),
        backend_port=int(os.getenv("BACKEND_PORT", "8000")),
        cors_origins=[o.strip() for o in cors_raw.split(",") if o.strip()],
    )
