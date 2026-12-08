"""Utilitas koneksi dan inisialisasi skema DuckDB (Lake & DW) serta OLTP (CockroachDB)."""

from __future__ import annotations

from contextlib import contextmanager
import csv
from datetime import date, datetime
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable, Iterator

import duckdb
import psycopg

from etl.config import PROJECT_ROOT, Settings, get_settings

# Lock agar akses DuckDB aman terhadap konkurensi request di FastAPI
DUCKDB_LOCK = threading.RLock()
_INITIALIZED_LAKE_PATHS: set[Path] = set()
_INITIALIZED_DW_PATHS: set[Path] = set()

# Daftar tabel sumber di OLTP CockroachDB beserta urutan dependensinya
MASTER_TABLES: list[str] = [
    "master_warehouse",
    "master_lokasi",
    "master_kategori_produk",
    "master_produk",
    "master_supplier",
    "master_customer",
    "master_karyawan",
    "master_kendaraan",
    "master_driver",
]

TRANSACTION_TYPES: list[str] = [
    "inbound",
    "booking",
    "shipment",
]

TRX_HEADER_TABLES: list[str] = [f"trx_{t}_header" for t in TRANSACTION_TYPES]
TRX_DETAIL_TABLES: list[str] = [f"trx_{t}_detail" for t in TRANSACTION_TYPES]
OPERATIONAL_TABLES: list[str] = ["kontrak_penyimpanan", "trx_pemeriksaan"]
ALL_OLTP_TABLES: list[str] = MASTER_TABLES + TRX_HEADER_TABLES + TRX_DETAIL_TABLES + OPERATIONAL_TABLES


def get_oltp_connection(
    settings: Settings | None = None,
    db_user: str | None = None,
    db_password: str | None = None,
) -> psycopg.Connection:
    """Membuka koneksi ke CockroachDB (multi-node TLS / role user) berdasarkan konfigurasi .env."""
    cfg = settings or get_settings()
    dsn = cfg.build_cockroach_dsn(user=db_user, password=db_password)
    return psycopg.connect(dsn, autocommit=False)


def get_lake_connection(
    settings: Settings | None = None, read_only: bool = False
) -> duckdb.DuckDBPyConnection:
    """Membuka koneksi DuckDB untuk Data Lake."""
    cfg = settings or get_settings()
    return duckdb.connect(str(cfg.duckdb_lake_path), read_only=read_only)


def get_dw_connection(
    settings: Settings | None = None, read_only: bool = False
) -> duckdb.DuckDBPyConnection:
    """Membuka koneksi DuckDB untuk Data Warehouse."""
    cfg = settings or get_settings()
    return duckdb.connect(str(cfg.duckdb_dw_path), read_only=read_only)


@contextmanager
def lake_session(settings: Settings | None = None) -> Iterator[duckdb.DuckDBPyConnection]:
    """Context manager aman untuk Data Lake DuckDB (thread-safe & explicit close)."""
    cfg = settings or get_settings()
    with DUCKDB_LOCK:
        conn = duckdb.connect(str(cfg.duckdb_lake_path), read_only=False)
        try:
            yield conn
        finally:
            conn.close()


@contextmanager
def dw_session(settings: Settings | None = None) -> Iterator[duckdb.DuckDBPyConnection]:
    """Context manager aman untuk Data Warehouse DuckDB (thread-safe & explicit close)."""
    cfg = settings or get_settings()
    with DUCKDB_LOCK:
        conn = duckdb.connect(str(cfg.duckdb_dw_path), read_only=False)
        try:
            yield conn
        finally:
            conn.close()


_CSV_NULL_TAG = "__DUCK_NULL_9f8a__"


def _format_csv_val(val: Any) -> str:
    if val is None:
        return _CSV_NULL_TAG
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (datetime, date)):
        return val.isoformat()
    return str(val)


def bulk_insert_duckdb(
    conn: duckdb.DuckDBPyConnection,
    table_ref: str,
    rows: list[tuple],
    columns: list[str] | None = None,
    chunk_size: int = 250,
    or_replace: bool = False,
) -> int:
    """Menyisipkan banyak baris ke DuckDB secara cepat via read_csv sementara (atau VALUES untuk batch kecil)."""
    if not rows:
        return 0

    insert_kw = "INSERT OR REPLACE INTO" if or_replace else "INSERT INTO"
    col_part = f" ({', '.join(columns)})" if columns else ""

    if len(rows) <= 30:
        num_cols = len(rows[0])
        row_ph = "(" + ",".join(["?"] * num_cols) + ")"
        values_sql = ",".join([row_ph] * len(rows))
        flat_params = [val for r in rows for val in r]
        conn.execute(f"{insert_kw} {table_ref}{col_part} VALUES {values_sql}", flat_params)
        return len(rows)

    desc_rows = conn.execute(f"DESCRIBE {table_ref}").fetchall()
    type_by_col = {r[0]: r[1] for r in desc_rows}
    ordered_cols = columns if columns else [r[0] for r in desc_rows]
    col_types_sql = ", ".join(f"'{c}': '{type_by_col[c]}'" for c in ordered_cols)

    # delete=False + close sebelum dibaca DuckDB: di Windows file NamedTemporaryFile
    # yang masih terbuka tidak dapat dibuka ulang oleh proses/library lain.
    tmpf = tempfile.NamedTemporaryFile(
        "w", suffix=".csv", newline="", encoding="utf-8", delete=False
    )
    tmp_path = Path(tmpf.name)
    try:
        with tmpf:
            writer = csv.writer(tmpf, quoting=csv.QUOTE_ALL)
            for row in rows:
                writer.writerow([_format_csv_val(v) for v in row])
        # Gunakan forward slash agar path Windows aman di dalam literal SQL DuckDB
        escaped_file = tmp_path.as_posix().replace("'", "''")
        conn.execute(
            f"""
            {insert_kw} {table_ref}{col_part}
            SELECT * FROM read_csv(
                '{escaped_file}',
                header=false,
                auto_detect=false,
                columns={{{col_types_sql}}},
                nullstr='{_CSV_NULL_TAG}',
                quote='"',
                escape='"'
            )
            """
        )
    finally:
        tmp_path.unlink(missing_ok=True)
    return len(rows)


def _execute_sql_files(conn: duckdb.DuckDBPyConnection, paths: Iterable[Path]) -> None:
    for path in paths:
        sql_text = path.read_text(encoding="utf-8")
        conn.execute(sql_text)


def init_lake_schema(settings: Settings | None = None) -> None:
    """Inisialisasi skema meta, raw, clean, dan seed mapping typo pada DuckDB Lake."""
    cfg = settings or get_settings()
    lake_path = cfg.duckdb_lake_path.resolve()
    with DUCKDB_LOCK:
        if lake_path in _INITIALIZED_LAKE_PATHS and lake_path.exists():
            return
        with lake_session(cfg) as conn:
            _execute_sql_files(
                conn,
                [
                    PROJECT_ROOT / "db" / "lake" / "01_schema_lake.sql",
                    PROJECT_ROOT / "db" / "lake" / "02_seed_dq_mapping.sql",
                ],
            )
        _INITIALIZED_LAKE_PATHS.add(lake_path)


def init_dw_schema(settings: Settings | None = None) -> None:
    """Inisialisasi skema stg, dw, dim_date, dan unknown member (-1) pada DuckDB DW."""
    cfg = settings or get_settings()
    dw_path = cfg.duckdb_dw_path.resolve()
    with DUCKDB_LOCK:
        if dw_path in _INITIALIZED_DW_PATHS and dw_path.exists():
            return
        with dw_session(cfg) as conn:
            _execute_sql_files(
                conn,
                [
                    PROJECT_ROOT / "db" / "dw" / "01_schema_dw.sql",
                    PROJECT_ROOT / "db" / "dw" / "02_seed_dim_date_and_unknown.sql",
                ],
            )
            # Hindari OverflowError pytz di zona waktu UTC+7 terhadap 9999-12-31 23:59:59+00
            for dim in [
                "dim_warehouse", "dim_location", "dim_product", "dim_supplier",
                "dim_customer", "dim_employee", "dim_vehicle", "dim_driver",
            ]:
                conn.execute(
                    f"""
                    UPDATE dw.{dim}
                    SET effective_to = TIMESTAMPTZ '9999-12-30 23:59:59+00'
                    WHERE effective_to >= TIMESTAMPTZ '9999-12-31 00:00:00+00'
                    """
                )
        _INITIALIZED_DW_PATHS.add(dw_path)


def _split_sql_statements(sql_text: str) -> list[str]:
    stmts: list[str] = []
    for raw in sql_text.split(";"):
        lines = [ln for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if not stmt:
            continue
        up = stmt.upper()
        if up.startswith("CREATE DATABASE") or up.startswith("SET DATABASE"):
            continue
        stmts.append(stmt)
    return stmts


def init_oltp_schema(settings: Settings | None = None, apply_roles: bool = True) -> None:
    """Menjalankan DDL OLTP (tabel, Composite PK, STORING index, dan RBAC roles) pada CockroachDB."""
    cfg = settings or get_settings()
    ddl_paths = [
        PROJECT_ROOT / "db" / "oltp" / "01_schema_oltp.sql",
        PROJECT_ROOT / "db" / "oltp" / "02_schema_operasional.sql",
    ]
    roles_path = PROJECT_ROOT / "db" / "oltp" / "03_roles_and_grants.sql"
    if apply_roles and roles_path.exists():
        ddl_paths.append(roles_path)

    # CockroachDB membutuhkan CREATE DATABASE di luar transaksi eksplisit (autocommit=True)
    with psycopg.connect(cfg.build_cockroach_dsn(database="defaultdb"), autocommit=True) as admin_conn:
        admin_conn.execute(f"CREATE DATABASE IF NOT EXISTS {cfg.cockroach_database}")

    with psycopg.connect(cfg.cockroach_dsn, autocommit=True) as conn:
        for path in ddl_paths:
            sql_text = path.read_text(encoding="utf-8").replace("__DB_NAME__", cfg.cockroach_database)
            for stmt in _split_sql_statements(sql_text):
                conn.execute(stmt)
