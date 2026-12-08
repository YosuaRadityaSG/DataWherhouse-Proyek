"""Pengujian end-to-end pipeline ETL (Extract Incremental -> Clean Lake -> DW SCD2/SCD6 & Fact).

Menggunakan adapter DuckDB-OLTP sementara di pytest untuk mensimulasikan sumber CockroachDB
tanpa mengubah instance CockroachDB di mesin pengguna.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest

from etl.config import Settings
from etl.db_init import ALL_OLTP_TABLES, TRANSACTION_TYPES, bulk_insert_duckdb
from etl.run_pipeline import compute_reconciliation, run_full_pipeline
from scripts.dirty_generator import WIB, generate_transactions
from scripts.seed_oltp import build_seed_payload


class _CursorAdapter:
    """Adapter kursor minimal yang kompatibel dengan psycopg untuk pengujian lokal DuckDB OLTP."""

    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self._conn = conn
        self._rows = []
        self.description = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query: str, params=None):
        sql = query.replace("%s", "?").replace("id::STRING", "CAST(id AS VARCHAR)")
        rel = self._conn.execute(sql, list(params) if params else [])
        if rel.description:
            self.description = [SimpleNamespace(name=d[0]) for d in rel.description]
            self._rows = rel.fetchall()
        else:
            self.description = []
            self._rows = []

    def fetchall(self):
        return self._rows


class _ConnAdapter:
    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self._conn = conn

    def cursor(self):
        return _CursorAdapter(self._conn)

    def execute(self, query: str, params=None):
        sql = query.replace("%s", "?")
        return self._conn.execute(sql, list(params) if params else [])

    def commit(self):
        pass

    def close(self):
        self._conn.close()


def _create_oltp_test_db(path: Path) -> duckdb.DuckDBPyConnection:
    """Membuat skema OLTP tiruan (01 + 02 operasional) di DuckDB untuk simulasi sumber CockroachDB."""
    oltp_dir = Path(__file__).resolve().parent.parent / "db" / "oltp"
    ddl_paths = [oltp_dir / "01_schema_oltp.sql", oltp_dir / "02_schema_operasional.sql"]
    stmts = []
    for ddl_path in ddl_paths:
        raw_sql = ddl_path.read_text(encoding="utf-8")
        for raw_stmt in raw_sql.split(";"):
            clean_lines = [ln for ln in raw_stmt.splitlines() if ln.strip() and not ln.strip().startswith("--")]
            stmt = "\n".join(clean_lines).strip()
            if not stmt:
                continue
            up = stmt.upper()
            if up.startswith(("CREATE DATABASE", "SET DATABASE", "CREATE INDEX")):
                continue
            cleaned = (
                stmt.replace("UUID PRIMARY KEY DEFAULT gen_random_uuid()", "VARCHAR PRIMARY KEY")
                .replace("UUID NOT NULL DEFAULT gen_random_uuid()", "VARCHAR NOT NULL")
                .replace("UUID NOT NULL", "VARCHAR NOT NULL")
                .replace("STRING", "VARCHAR")
                .replace("DEFAULT now()", "")
            )
            stmts.append(cleaned + ";")
    conn = duckdb.connect(str(path))
    conn.execute("\n".join(stmts))
    return conn


def _insert_oltp(conn: duckdb.DuckDBPyConnection, table_name: str, rows: list[dict]):
    if not rows:
        return
    cols = list(rows[0].keys())
    tuples = [tuple(r[c] for c in cols) for r in rows]
    conn.execute("BEGIN TRANSACTION")
    bulk_insert_duckdb(conn, table_name, tuples, columns=cols)
    conn.execute("COMMIT")


def test_end_to_end_1000_rows_idempotent_and_scd(tmp_path: Path):
    oltp_raw_conn = _create_oltp_test_db(tmp_path / "oltp_test.duckdb")
    oltp_adapter = _ConnAdapter(oltp_raw_conn)

    settings = Settings(
        cockroach_host="127.0.0.1",
        cockroach_port=26257,
        cockroach_user="root",
        cockroach_password="",
        cockroach_database="warehouse_oltp",
        cockroach_sslmode="disable",
        duckdb_lake_path=tmp_path / "warehouse_lake.duckdb",
        duckdb_dw_path=tmp_path / "warehouse_dw.duckdb",
        backend_host="127.0.0.1",
        backend_port=8000,
        cors_origins=["*"],
    )

    # 1. Seed 3 x 1000 transaksi dengan ~5% kotor
    payload = build_seed_payload(count_per_trx=1000, dirty_ratio=0.05)
    for tbl, rows in payload["masters"].items():
        _insert_oltp(oltp_raw_conn, tbl, rows)
    for trx_type, bundle in payload["transactions"].items():
        _insert_oltp(oltp_raw_conn, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(oltp_raw_conn, f"trx_{trx_type}_detail", bundle["details"])
        assert len(bundle["headers"]) == 1000
        assert bundle["stats"]["dirty_headers"] == 50

    # 2. Run ETL pertama
    res1 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res1["status"] == "SUCCESS"
    assert res1["rows_extracted"] > 8000

    rec1 = res1["reconciliation"]
    assert rec1["totals"]["fact_equals_clean"] is True
    assert rec1["totals"]["detail_diff_equals_detail_rejects"] is True
    assert rec1["totals"]["total_dq_rejects_all_levels"] > 0
    assert rec1["totals"]["total_dirty_attr_fixed"] > 0

    for trx_type in TRANSACTION_TYPES:
        pt = rec1["per_transaction"][trx_type]
        assert pt["raw_headers_active"] == 1000
        assert pt["fact_equals_clean"] is True
        assert pt["diff_equals_rejects"] is True

    # 3. Run ETL ke-2 berturut-turut TANPA perubahan di OLTP -> harus 0 rows_extracted & 0 duplikat
    res2 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res2["status"] == "SUCCESS"
    assert res2["rows_extracted"] == 0
    assert res2["rows_loaded_dw"] == 0
    rec2 = res2["reconciliation"]
    assert rec2["totals"]["dw_fact_rows"] == rec1["totals"]["dw_fact_rows"]

    # 4. Simulasi perubahan master (SCD2 & SCD6) + transaksi baru + soft-delete
    t_change = datetime(2026, 11, 24, 14, 0, 0, tzinfo=WIB)
    t_trx_new = datetime(2026, 11, 24, 14, 5, 0, tzinfo=WIB)

    # Ubah berat_kg & kategori SKU-0001 (SCD6)
    oltp_raw_conn.execute(
        "UPDATE master_produk SET berat_kg = 35.500, kode_kategori = 'KAT-OTOM', updated_at = ? WHERE sku = 'SKU-0001'",
        [t_change],
    )
    # Ubah kota SUP-001 (SCD2)
    oltp_raw_conn.execute(
        "UPDATE master_supplier SET alamat = 'Jl. Baru SCD2 No. 99', kota = 'Bekasi', updated_at = ? WHERE kode_supplier = 'SUP-001'",
        [t_change],
    )
    # Ubah tier CUST-001 (SCD2)
    oltp_raw_conn.execute(
        "UPDATE master_customer SET tier_customer = 'VIP_PARTNER', updated_at = ? WHERE kode_customer = 'CUST-001'",
        [t_change],
    )
    # Ubah lokasi & karyawan (SCD2)
    oltp_raw_conn.execute(
        "UPDATE master_lokasi SET kapasitas_unit = 1500, updated_at = ? WHERE kode_lokasi = 'LOC-JKT-A01'",
        [t_change],
    )
    oltp_raw_conn.execute(
        "UPDATE master_karyawan SET kode_warehouse = 'WH-SBY-01', updated_at = ? WHERE kode_karyawan = 'EMP-001'",
        [t_change],
    )

    # Soft delete 1 transaksi inbound lama
    del_hdr_id = oltp_raw_conn.execute(
        "SELECT id FROM trx_inbound_header WHERE no_dokumen LIKE 'INB-%' LIMIT 1"
    ).fetchone()[0]
    oltp_raw_conn.execute("UPDATE trx_inbound_header SET is_deleted = TRUE, updated_at = ? WHERE id = ?", [t_change, del_hdr_id])
    oltp_raw_conn.execute("UPDATE trx_inbound_detail SET is_deleted = TRUE, updated_at = ? WHERE header_id = ?", [t_change, del_hdr_id])

    # Tambahkan 1 transaksi inbound baru memakai SKU-0001 & SUP-001 setelah t_change
    new_bundle = generate_transactions(
        trx_type="inbound",
        count=1,
        dirty_ratio=0.0,
        masters=payload["masters"],
        seed=999999,
        start_seq=99001,
        date_start=date(2026, 11, 24),
        date_end=date(2026, 11, 24),
    )
    new_hdr = new_bundle["headers"][0]
    new_hdr["kode_supplier"] = "SUP-001"
    new_hdr["created_at"] = t_trx_new
    new_hdr["updated_at"] = t_trx_new
    new_dets = new_bundle["details"]
    new_dets[0]["sku"] = "SKU-0001"
    for d in new_dets:
        d["created_at"] = t_trx_new
        d["updated_at"] = t_trx_new

    _insert_oltp(oltp_raw_conn, "trx_inbound_header", [new_hdr])
    _insert_oltp(oltp_raw_conn, "trx_inbound_detail", new_dets)

    # Run ETL ke-3 setelah perubahan
    res3 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res3["status"] == "SUCCESS"
    assert res3["rows_extracted"] > 0
    assert res3["reconciliation"]["totals"]["fact_equals_clean"] is True
    assert res3["reconciliation"]["totals"]["detail_diff_equals_detail_rejects"] is True

    # Verifikasi SCD2 dan SCD6 di DuckDB DW
    dw_conn = duckdb.connect(str(settings.duckdb_dw_path), read_only=True)
    try:
        # dim_product SCD6 harus punya 2 versi untuk SKU-0001
        prod_vers = dw_conn.execute(
            """
            SELECT version, is_current, current_berat_kg, historical_berat_kg, previous_berat_kg
            FROM dw.dim_product
            WHERE sku = 'SKU-0001'
            ORDER BY version
            """
        ).fetchall()
        assert len(prod_vers) == 2
        assert prod_vers[0][0] == 1 and prod_vers[0][1] is False
        assert prod_vers[1][0] == 2 and prod_vers[1][1] is True
        # Type 1: current_berat_kg harus sama-sama 35.500 di kedua versi!
        assert prod_vers[0][2] == Decimal("35.500")
        assert prod_vers[1][2] == Decimal("35.500")
        # Type 2 & 3: historical v1 == previous v2
        assert prod_vers[0][3] == prod_vers[1][4]
        assert prod_vers[1][3] == Decimal("35.500")

        # Cek SCD2 supplier, customer, location, employee masing-masing >1 versi dan hanya 1 is_current=TRUE
        for tbl, code_col, code_val in [
            ("dw.dim_supplier", "kode_supplier", "SUP-001"),
            ("dw.dim_customer", "kode_customer", "CUST-001"),
            ("dw.dim_location", "kode_lokasi", "LOC-JKT-A01"),
            ("dw.dim_employee", "kode_karyawan", "EMP-001"),
        ]:
            vers = dw_conn.execute(
                f"SELECT version, is_current FROM {tbl} WHERE {code_col} = ? ORDER BY version",
                [code_val],
            ).fetchall()
            assert len(vers) == 2
            assert vers[0] == (1, False)
            assert vers[1] == (2, True)

        # Verifikasi As-Of Join: transaksi baru menempel ke dim_product v2 & dim_supplier v2
        joined_ver = dw_conn.execute(
            """
            SELECT p.version, s.version
            FROM dw.fact_inbound f
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
            JOIN dw.dim_supplier s ON f.supplier_sk = s.supplier_sk
            WHERE f.source_detail_pk = ?
            """,
            [new_dets[0]["id"]],
        ).fetchone()
        assert joined_ver == (2, 2)

        # Verifikasi soft-deleted inbound header terhapus dari dw.fact_inbound
        deleted_cnt = dw_conn.execute(
            "SELECT COUNT(*) FROM dw.fact_inbound WHERE source_header_pk = ?",
            [del_hdr_id],
        ).fetchone()[0]
        assert deleted_cnt == 0
    finally:
        dw_conn.close()
        oltp_raw_conn.close()


def test_operational_tables_etl_and_dw_facts(tmp_path: Path):
    """Memastikan kontrak_penyimpanan dan trx_pemeriksaan masuk ETL incremental -> Lake -> DW Star Schema."""
    oltp_raw = _create_oltp_test_db(tmp_path / "oltp_op.duckdb")
    oltp_adapter = _ConnAdapter(oltp_raw)
    settings = Settings(
        cockroach_host="127.0.0.1",
        cockroach_port=26257,
        cockroach_user="root",
        cockroach_password="",
        cockroach_database="warehouse_oltp",
        cockroach_sslmode="disable",
        duckdb_lake_path=tmp_path / "warehouse_lake.duckdb",
        duckdb_dw_path=tmp_path / "warehouse_dw.duckdb",
        backend_host="127.0.0.1",
        backend_port=8000,
        cors_origins=["*"],
    )

    payload = build_seed_payload(count_per_trx=15, dirty_ratio=0.0)
    for tbl, rows in payload["masters"].items():
        _insert_oltp(oltp_raw, tbl, rows)
    for trx_type, bundle in payload["transactions"].items():
        _insert_oltp(oltp_raw, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(oltp_raw, f"trx_{trx_type}_detail", bundle["details"])

    t1 = datetime(2026, 6, 1, 10, 0, 0, tzinfo=WIB)
    ktr_valid_id = "11111111-1111-4111-8111-111111111111"
    ktr_bad_id = "22222222-2222-4222-8222-222222222222"
    _insert_oltp(
        oltp_raw,
        "kontrak_penyimpanan",
        [
            {
                "id": ktr_valid_id,
                "no_kontrak": " ktr-202606-0001 ",
                "kode_customer": "CUST-001",
                "kode_warehouse": "WH-JKT-01",
                "tanggal_mulai": date(2026, 6, 1),
                "tanggal_selesai": date(2026, 11, 30),
                "tarif_bulanan": Decimal("30000000.00"),
                "kapasitas_unit": 2500,
                "status_kontrak": "aktif",
                "catatan": "Sewa 6 bulan",
                "created_at": t1,
                "updated_at": t1,
                "is_deleted": False,
            },
            {
                "id": ktr_bad_id,
                "no_kontrak": "KTR-202606-BAD",
                "kode_customer": "CUST-FIKTIF",
                "kode_warehouse": "WH-JKT-01",
                "tanggal_mulai": date(2026, 6, 1),
                "tanggal_selesai": date(2026, 11, 30),
                "tarif_bulanan": Decimal("30000000.00"),
                "kapasitas_unit": 1000,
                "status_kontrak": "AKTIF",
                "catatan": "Customer fiktif harus masuk dq_rejects",
                "created_at": t1,
                "updated_at": t1,
                "is_deleted": False,
            },
        ],
    )

    inb_hdr = payload["transactions"]["inbound"]["headers"][0]
    cek_valid_id = "33333333-3333-4333-8333-333333333333"
    cek_bad_id = "44444444-4444-4444-8444-444444444444"
    _insert_oltp(
        oltp_raw,
        "trx_pemeriksaan",
        [
            {
                "id": cek_valid_id,
                "trx_type": "inbound",
                "header_id": inb_hdr["id"],
                "no_dokumen": inb_hdr["no_dokumen"],
                "hasil": "SESUAI",
                "hasil_otomatis": "LOLOS",
                "diperiksa_oleh": "budi santoso",
                "catatan": "Fisik lengkap",
                "detail_json": '[{"line_no":1,"qty_diperiksa":"50","sesuai":true}]',
                "diperiksa_at": t1,
                "created_at": t1,
                "updated_at": t1,
                "is_deleted": False,
            },
            {
                "id": cek_bad_id,
                "trx_type": "transaksi_ngawur",
                "header_id": inb_hdr["id"],
                "no_dokumen": inb_hdr["no_dokumen"],
                "hasil": "SESUAI",
                "hasil_otomatis": "LOLOS",
                "diperiksa_oleh": "Ani",
                "catatan": "Jenis trx tidak dikenal -> reject",
                "detail_json": "[]",
                "diperiksa_at": t1,
                "created_at": t1,
                "updated_at": t1,
                "is_deleted": False,
            },
        ],
    )

    res1 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res1["status"] == "SUCCESS"
    assert res1["reconciliation"]["totals"]["fact_equals_clean"] is True
    assert res1["reconciliation"]["totals"]["detail_diff_equals_detail_rejects"] is True
    assert res1["reconciliation"]["operational"]["contract"]["dw_fact_rows"] == 1
    assert res1["reconciliation"]["operational"]["contract"]["rejected_rows"] == 1
    assert res1["reconciliation"]["operational"]["inspection"]["dw_fact_rows"] == 1
    assert res1["reconciliation"]["operational"]["inspection"]["rejected_rows"] == 1

    # Idempotensi: run ulang tanpa perubahan -> 0 rows extracted
    res2 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res2["rows_extracted"] == 0

    with duckdb.connect(str(settings.duckdb_dw_path), read_only=True) as dc:
        fc = dc.execute(
            "SELECT no_kontrak, durasi_bulan, total_nilai_kontrak, warehouse_sk, customer_sk FROM dw.fact_contract"
        ).fetchone()
        assert fc[0] == "KTR-202606-0001"
        assert fc[1] == 6
        assert fc[2] == Decimal("180000000.00")
        assert fc[3] > 0 and fc[4] > 0

        fi = dc.execute(
            "SELECT trx_type, hasil, diperiksa_oleh, jumlah_item_diperiksa, warehouse_sk FROM dw.fact_inspection"
        ).fetchone()
        assert fi[0] == "inbound" and fi[1] == "SESUAI" and fi[2] == "Budi Santoso"
        assert fi[3] == 1 and fi[4] > 0

    # Soft delete kontrak valid -> hilang dari dw.fact_contract setelah ETL incremental
    t2 = datetime(2026, 6, 2, 10, 0, 0, tzinfo=WIB)
    oltp_raw.execute("UPDATE kontrak_penyimpanan SET is_deleted = TRUE, updated_at = ? WHERE id = ?", [t2, ktr_valid_id])
    res3 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    assert res3["rows_extracted"] == 1
    assert res3["reconciliation"]["operational"]["contract"]["dw_fact_rows"] == 0
    oltp_raw.close()
