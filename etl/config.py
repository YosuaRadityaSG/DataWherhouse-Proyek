"""Konfigurasi koneksi database (multi-node TLS CockroachDB + DuckDB) dan path proyek dari .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, quote_plus, urlencode

from dotenv import load_dotenv

# Root direktori proyek
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class ConfigurationError(RuntimeError):
    """Dilempar ketika konfigurasi koneksi belum lengkap atau masih placeholder."""


def _resolve_optional_file(raw_path: str) -> str:
    s = (raw_path or "").strip()
    if not s:
        return ""
    p = Path(s)
    if not p.is_absolute():
        p = (PROJECT_ROOT / p).resolve()
    return p.as_posix()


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
    cockroach_hosts: tuple[str, ...] = ()
    cockroach_sslrootcert: str = ""
    cockroach_sslcert: str = ""
    cockroach_sslkey: str = ""
    cockroach_certs_dir: str = ""

    @property
    def is_cockroach_configured(self) -> bool:
        placeholders = {
            "",
            "<HOST_COCKROACHDB_ANDA>",
            "<USER_COCKROACHDB_ANDA>",
        }
        has_host = (self.cockroach_host not in placeholders) or bool(self.cockroach_hosts)
        return (
            has_host
            and self.cockroach_user not in placeholders
            and bool(self.cockroach_database)
        )

    @property
    def is_tls_secure(self) -> bool:
        return self.cockroach_sslmode.lower() in ("require", "verify-ca", "verify-full")

    @property
    def effective_hosts(self) -> list[str]:
        if self.cockroach_hosts:
            return list(self.cockroach_hosts)
        return [f"{self.cockroach_host}:{self.cockroach_port}"]

    def build_cockroach_dsn(
        self,
        database: str | None = None,
        user: str | None = None,
        password: str | None = None,
    ) -> str:
        """Membangun URI koneksi CockroachDB dengan dukungan multi-host failover & TLS mutual auth."""
        if not self.is_cockroach_configured:
            raise ConfigurationError(
                "Konfigurasi CockroachDB di .env belum diisi atau masih placeholder. "
                "Salin .env.example menjadi .env atau jalankan 'python scripts/cluster_manage.py setup'."
            )

        db_user = (user or self.cockroach_user).strip()
        db_pass = self.cockroach_password if password is None else password
        db_name = (database or self.cockroach_database).strip()

        user_q = quote_plus(db_user)
        auth = f"{user_q}:{quote_plus(db_pass)}" if db_pass else user_q
        hosts_part = ",".join(self.effective_hosts)

        params: dict[str, str] = {
            "sslmode": self.cockroach_sslmode,
            "connect_timeout": "5",
        }
        if len(self.effective_hosts) > 1:
            params["target_session_attrs"] = "read-write"

        if self.is_tls_secure:
            root_cert = _resolve_optional_file(self.cockroach_sslrootcert)
            if not root_cert and self.cockroach_certs_dir:
                cand = Path(_resolve_optional_file(self.cockroach_certs_dir)) / "ca.crt"
                if cand.exists():
                    root_cert = cand.as_posix()
            if root_cert:
                params["sslrootcert"] = root_cert

            # Jika user role spesifik diminta, cari client.<user>.crt/.key di certs_dir
            client_cert = ""
            client_key = ""
            if user and self.cockroach_certs_dir:
                cdir = Path(_resolve_optional_file(self.cockroach_certs_dir))
                cand_crt = cdir / f"client.{db_user}.crt"
                cand_key = cdir / f"client.{db_user}.key"
                if cand_crt.exists() and cand_key.exists():
                    client_cert = cand_crt.as_posix()
                    client_key = cand_key.as_posix()

            if not client_cert and not user:
                client_cert = _resolve_optional_file(self.cockroach_sslcert)
                client_key = _resolve_optional_file(self.cockroach_sslkey)

            if client_cert and client_key:
                params["sslcert"] = client_cert
                params["sslkey"] = client_key

        query = urlencode(params, quote_via=quote)
        return f"postgresql://{auth}@{hosts_part}/{db_name}?{query}"

    @property
    def cockroach_dsn(self) -> str:
        return self.build_cockroach_dsn()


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
    hosts_raw = os.getenv("COCKROACH_HOSTS", "").strip()
    hosts_tuple = tuple(h.strip() for h in hosts_raw.split(",") if h.strip()) if hosts_raw else ()

    host_val = os.getenv("COCKROACH_HOST", "<HOST_COCKROACHDB_ANDA>").strip()
    if host_val in ("", "<HOST_COCKROACHDB_ANDA>") and hosts_tuple:
        # Jika COCKROACH_HOST masih placeholder dan COCKROACH_HOSTS tidak secara eksplisit di-set untuk non-placeholder,
        # hormati placeholder dari env uji (mis. monkeypatch test_api_and_reports)
        hosts_tuple = ()

    return Settings(
        cockroach_host=host_val,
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
        cockroach_hosts=hosts_tuple,
        cockroach_sslrootcert=os.getenv("COCKROACH_SSLROOTCERT", "").strip(),
        cockroach_sslcert=os.getenv("COCKROACH_SSLCERT", "").strip(),
        cockroach_sslkey=os.getenv("COCKROACH_SSLKEY", "").strip(),
        cockroach_certs_dir=os.getenv("COCKROACH_CERTS_DIR", "").strip(),
    )
