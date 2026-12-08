"""Pengujian khusus kriteria DD & DW tambahan:
1. Konfigurasi multi-host failover & TLS secure (tanpa --insecure).
2. Keberadaan optimasi Composite PK, UUID, dan Covering Index STORING pada DDL OLTP.
3. RBAC 4 role (login token, permission enforcement HTTP 403, dan DDL GRANT/REVOKE).
4. Penyimpanan histori Transform (meta.dq_dirty_events & meta.dq_rejects lintas-batch tidak terhapus)
   serta arsip soft-delete di Data Warehouse (dw.fact_deleted_history).
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import duckdb
from fastapi.testclient import TestClient

from backend.auth_service import ROLE_DEFINITIONS, login_user
from backend.main import app
from etl.config import PROJECT_ROOT, Settings
from etl.run_pipeline import run_full_pipeline
from scripts.dirty_generator import WIB, generate_transactions
from scripts.seed_oltp import build_seed_payload
from tests.test_etl_pipeline import _ConnAdapter, _create_oltp_test_db, _insert_oltp


def test_multihost_tls_dsn_configuration(tmp_path: Path):
    certs = tmp_path / "certs"
    certs.mkdir()
    for name in ("ca.crt", "client.root.crt", "client.root.key", "client.user_operator.crt", "client.user_operator.key"):
        (certs / name).write_text("dummy", encoding="utf-8")

    cfg = Settings(
        cockroach_host="127.0.0.1",
        cockroach_port=26257,
        cockroach_user="root",
        cockroach_password="",
        cockroach_database="warehouse_oltp",
        cockroach_sslmode="verify-full",
        duckdb_lake_path=tmp_path / "lake.duckdb",
        duckdb_dw_path=tmp_path / "dw.duckdb",
        backend_host="0.0.0.0",
        backend_port=8000,
        cors_origins=["*"],
        cockroach_hosts=("127.0.0.1:26257", "127.0.0.1:26258", "127.0.0.1:26259"),
        cockroach_sslrootcert=str(certs / "ca.crt"),
        cockroach_sslcert=str(certs / "client.root.crt"),
        cockroach_sslkey=str(certs / "client.root.key"),
        cockroach_certs_dir=str(certs),
    )

    assert cfg.is_tls_secure is True
    dsn_root = cfg.cockroach_dsn
    assert "127.0.0.1:26257,127.0.0.1:26258,127.0.0.1:26259" in dsn_root
    assert "sslmode=verify-full" in dsn_root
    assert "target_session_attrs=read-write" in dsn_root
    assert "client.root.crt" in dsn_root

    dsn_op = cfg.build_cockroach_dsn(user="user_operator")
    assert "user_operator@" in dsn_op
    assert "client.user_operator.crt" in dsn_op
    assert "client.user_operator.key" in dsn_op


def test_oltp_ddl_contains_storing_composite_pk_uuid_and_roles():
    ddl1 = (PROJECT_ROOT / "db" / "oltp" / "01_schema_oltp.sql").read_text(encoding="utf-8")
    ddl2 = (PROJECT_ROOT / "db" / "oltp" / "02_schema_operasional.sql").read_text(encoding="utf-8")
    ddl3 = (PROJECT_ROOT / "db" / "oltp" / "03_roles_and_grants.sql").read_text(encoding="utf-8")

    assert "gen_random_uuid()" in ddl1
    assert "PRIMARY KEY (header_id, id)" in ddl1
    assert "PRIMARY KEY (kode_warehouse, id)" in ddl1
    assert "STORING (" in ddl1
    assert "PRIMARY KEY (trx_type, header_id, id)" in ddl2
    assert "STORING (" in ddl2

    for role_name in ("role_admin_gudang", "role_operator_gudang", "role_petugas_checker", "role_etl_analyst"):
        assert role_name in ddl3
    for user_name in ("user_admin", "user_operator", "user_checker", "user_analyst"):
        assert user_name in ddl3


def test_rbac_login_and_endpoint_access_matrix():
    client = TestClient(app)

    roles_res = client.get("/api/auth/roles")
    assert roles_res.status_code == 200
    assert len(roles_res.json()["roles"]) == 4

    # Login gagal dengan password salah
    bad = client.post("/api/auth/login", json={"username": "user_admin", "password": "wrong"})
    assert bad.status_code == 401

    tokens = {}
    for role_key, spec in ROLE_DEFINITIONS.items():
        res = client.post("/api/auth/login", json={"username": spec["db_user"], "password": spec["demo_password"]})
        assert res.status_code == 200, res.text
        tokens[role_key] = res.json()["access_token"]

    # 1. etl_analyst: boleh baca /api/auth/me, ditolak (403) saat POST transaksi / POST produk / POST kontrak / POST spam
    h_analyst = {"Authorization": f"Bearer {tokens['etl_analyst']}"}
    assert client.get("/api/auth/me", headers=h_analyst).json()["user"]["role"] == "etl_analyst"
    assert client.post("/api/transactions/inbound", headers=h_analyst, json={"header": {}, "details": [{}]}).status_code == 403
    assert client.post("/api/products", headers=h_analyst, json={"nama_produk": "X", "kode_kategori": "KAT-ELEK", "berat_kg": 1}).status_code == 403
    assert client.post("/api/spam", headers=h_analyst, json={}).status_code == 403

    # 2. petugas_checker: ditolak (403) saat POST transaksi, DELETE transaksi, POST kontrak, POST etl/run
    h_checker = {"Authorization": f"Bearer {tokens['petugas_checker']}"}
    assert client.post("/api/transactions/inbound", headers=h_checker, json={"header": {}, "details": [{}]}).status_code == 403
    assert client.delete("/api/transactions/inbound/00000000-0000-0000-0000-000000000000", headers=h_checker).status_code == 403
    assert client.post("/api/etl/run", headers=h_checker, json={}).status_code == 403

    # 3. operator_gudang: ditolak (403) saat DELETE transaksi, POST produk, POST kontrak, POST etl/run, POST check
    h_operator = {"Authorization": f"Bearer {tokens['operator_gudang']}"}
    assert client.delete("/api/transactions/inbound/00000000-0000-0000-0000-000000000000", headers=h_operator).status_code == 403
    assert client.post("/api/products", headers=h_operator, json={"nama_produk": "X", "kode_kategori": "KAT-ELEK", "berat_kg": 1}).status_code == 403
    assert client.post("/api/contracts", headers=h_operator, json={"kode_customer": "C", "kode_warehouse": "W", "tanggal_mulai": "2026-01-01"}).status_code == 403
    assert client.post("/api/etl/run", headers=h_operator, json={}).status_code == 403
    assert client.post(
        "/api/transactions/inbound/00000000-0000-0000-0000-000000000000/check",
        headers=h_operator,
        json={"hasil": "SESUAI", "diperiksa_oleh": "Op"},
    ).status_code == 403


def test_cross_batch_dq_history_and_dw_deleted_archive(tmp_path: Path):
    """Membuktikan histori transform (dq_dirty_events & dq_rejects) tidak terhapus antar batch,
    dan baris fact yang di-soft-delete diarsipkan di dw.fact_deleted_history (0 data hilang)."""
    oltp_raw = _create_oltp_test_db(tmp_path / "oltp_hist.duckdb")
    oltp_adapter = _ConnAdapter(oltp_raw)
    settings = Settings(
        cockroach_host="127.0.0.1",
        cockroach_port=26257,
        cockroach_user="root",
        cockroach_password="",
        cockroach_database="warehouse_oltp",
        cockroach_sslmode="disable",
        duckdb_lake_path=tmp_path / "lake_hist.duckdb",
        duckdb_dw_path=tmp_path / "dw_hist.duckdb",
        backend_host="127.0.0.1",
        backend_port=8000,
        cors_origins=["*"],
    )

    payload = build_seed_payload(count_per_trx=40, dirty_ratio=0.10)
    for tbl, rows in payload["masters"].items():
        _insert_oltp(oltp_raw, tbl, rows)
    for trx_type, bundle in payload["transactions"].items():
        _insert_oltp(oltp_raw, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(oltp_raw, f"trx_{trx_type}_detail", bundle["details"])

    # Batch 1
    res1 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    b1 = res1["batch_id"]
    with duckdb.connect(str(settings.duckdb_lake_path), read_only=True) as lc:
        b1_dirty_events = lc.execute("SELECT COUNT(*) FROM meta.dq_dirty_events WHERE batch_id = ?", [b1]).fetchone()[0]
        b1_rejects = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE batch_id = ?", [b1]).fetchone()[0]
    assert b1_dirty_events > 0
    assert b1_rejects > 0

    # Batch 2: tambah transaksi kotor baru + soft-delete 1 transaksi valid
    t2 = datetime(2026, 11, 25, 10, 0, 0, tzinfo=WIB)
    del_hdr_id = oltp_raw.execute(
        "SELECT id FROM trx_inbound_header WHERE no_dokumen LIKE 'INB-%' LIMIT 1"
    ).fetchone()[0]
    oltp_raw.execute("UPDATE trx_inbound_header SET is_deleted = TRUE, updated_at = ? WHERE id = ?", [t2, del_hdr_id])
    oltp_raw.execute("UPDATE trx_inbound_detail SET is_deleted = TRUE, updated_at = ? WHERE header_id = ?", [t2, del_hdr_id])

    dirty_batch = generate_transactions(
        trx_type="inbound",
        count=10,
        dirty_ratio=0.80,
        masters=payload["masters"],
        seed=77777,
        start_seq=88001,
        date_start=date(2026, 11, 24),
        date_end=date(2026, 11, 24),
    )
    for h in dirty_batch["headers"]:
        h["created_at"] = t2
        h["updated_at"] = t2
    for d in dirty_batch["details"]:
        d["created_at"] = t2
        d["updated_at"] = t2
    _insert_oltp(oltp_raw, "trx_inbound_header", dirty_batch["headers"])
    _insert_oltp(oltp_raw, "trx_inbound_detail", dirty_batch["details"])

    res2 = run_full_pipeline(settings=settings, oltp_conn=oltp_adapter)
    b2 = res2["batch_id"]
    assert res2["clean"]["mode"] == "INCREMENTAL"
    assert res2["reconciliation"]["totals"]["fact_equals_clean"] is True
    assert res2["reconciliation"]["totals"]["detail_diff_equals_detail_rejects"] is True

    # Pastikan histori Batch 1 di meta.dq_dirty_events & meta.dq_rejects MASIH ADA berdampingan dengan Batch 2!
    with duckdb.connect(str(settings.duckdb_lake_path), read_only=True) as lc:
        b1_events_after = lc.execute("SELECT COUNT(*) FROM meta.dq_dirty_events WHERE batch_id = ?", [b1]).fetchone()[0]
        b2_events_after = lc.execute("SELECT COUNT(*) FROM meta.dq_dirty_events WHERE batch_id = ?", [b2]).fetchone()[0]
        b1_rej_after = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE batch_id = ?", [b1]).fetchone()[0]
        assert b1_events_after == b1_dirty_events
        assert b2_events_after > 0
        assert b1_rej_after == b1_rejects

    # Pastikan baris fact yang di-soft-delete terarsip di dw.fact_deleted_history (0 data hilang!)
    with duckdb.connect(str(settings.duckdb_dw_path), read_only=True) as dc:
        archived_cnt = dc.execute("SELECT COUNT(*) FROM dw.fact_deleted_history WHERE fact_table = 'dw.fact_inbound'").fetchone()[0]
        assert archived_cnt >= 1

    oltp_raw.close()
