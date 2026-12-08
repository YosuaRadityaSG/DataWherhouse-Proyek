"""Pengujian endpoint Backend FastAPI (ETL Control, Data Quality, Report 5 Transaksi, & Export CSV)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from etl.config import get_settings
from etl.db_init import TRANSACTION_TYPES
from etl.run_pipeline import run_full_pipeline
from scripts.dirty_generator import WIB
from scripts.seed_oltp import build_seed_payload
from tests.test_etl_pipeline import _ConnAdapter, _create_oltp_test_db, _insert_oltp


def test_backend_api_reports_dq_and_csv(tmp_path: Path, monkeypatch):
    lake_path = tmp_path / "warehouse_lake.duckdb"
    dw_path = tmp_path / "warehouse_dw.duckdb"
    monkeypatch.setenv("DUCKDB_LAKE_PATH", str(lake_path))
    monkeypatch.setenv("DUCKDB_DW_PATH", str(dw_path))
    monkeypatch.setenv("COCKROACH_HOST", "<HOST_COCKROACHDB_ANDA>")
    monkeypatch.setenv("COCKROACH_USER", "<USER_COCKROACHDB_ANDA>")

    # Populate Lake & DW memakai 100 header per transaksi (~5% kotor) untuk uji API cepat
    oltp_raw = _create_oltp_test_db(tmp_path / "oltp_api_test.duckdb")
    oltp_adapter = _ConnAdapter(oltp_raw)
    payload = build_seed_payload(count_per_trx=100, dirty_ratio=0.05)
    for tbl, rows in payload["masters"].items():
        _insert_oltp(oltp_raw, tbl, rows)
    for trx_type, bundle in payload["transactions"].items():
        _insert_oltp(oltp_raw, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(oltp_raw, f"trx_{trx_type}_detail", bundle["details"])

    # Seed contoh kontrak & pemeriksaan agar report DW contract & inspection juga terisi
    from backend.warehouse_service import seed_sample_contracts, seed_sample_inspections
    seed_sample_contracts(oltp_adapter, payload["masters"])
    seed_sample_inspections(oltp_adapter, payload["transactions"], payload["masters"])

    cfg = get_settings()
    run_full_pipeline(settings=cfg, oltp_conn=oltp_adapter)

    # Picu perubahan SCD6 pada 1 produk agar /api/reports/overview menguji multi-versi (cegah OverflowError 9999)
    oltp_raw.execute(
        "UPDATE master_produk SET berat_kg = 25.500, updated_at = ? WHERE sku = 'SKU-0001'",
        [datetime(2026, 11, 24, 14, 0, 0, tzinfo=WIB)],
    )
    run_full_pipeline(settings=cfg, oltp_conn=oltp_adapter)
    oltp_raw.close()

    client = TestClient(app)

    # 1. Health & ETL Status
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "OK"
    assert h.json()["oltp"]["configured"] is False

    etl_st = client.get("/api/etl/status")
    assert etl_st.status_code == 200
    st_body = etl_st.json()
    assert len(st_body["watermarks"]) == 17
    assert st_body["reconciliation"]["totals"]["fact_equals_clean"] is True
    assert st_body["reconciliation"]["totals"]["detail_diff_equals_detail_rejects"] is True

    # 2. Data Quality Summary
    dq = client.get("/api/dq/summary")
    assert dq.status_code == 200
    dq_body = dq.json()
    assert dq_body["summary"]["total_rejected_rows"] > 0
    assert dq_body["summary"]["total_dirty_found"] > dq_body["summary"]["total_rejected_rows"]

    # 3. DW Overview (termasuk SCD6 multi-versi + fact operasional contract & inspection) & Report Filters
    ov = client.get("/api/reports/overview")
    assert ov.status_code == 200
    assert len(ov.json()["scd6_product_versions"]) >= 2
    for trx_type in TRANSACTION_TYPES:
        assert ov.json()["fact_totals"][trx_type] > 0
    assert ov.json()["fact_totals"]["contract"] > 0
    assert ov.json()["fact_totals"]["inspection"] > 0

    flt = client.get("/api/reports/filters")
    assert flt.status_code == 200
    assert len(flt.json()["warehouses"]) == 5
    assert len(flt.json()["products"]) == 40

    # 4. Semua 5 Halaman Report Transaksi + 2 Report DW Operasional & Export CSV
    for trx_type in TRANSACTION_TYPES:
        rep = client.get(f"/api/reports/{trx_type}?kode_warehouse=WH-JKT-01")
        assert rep.status_code == 200
        rep_json = rep.json()
        assert rep_json["kpi"]["total_item"] > 0
        assert len(rep_json["trend_series"]) > 0
        assert len(rep_json["by_warehouse"]) >= 1
        assert len(rep_json["rows"]) > 0

        csv_res = client.get(f"/api/reports/{trx_type}/export.csv?kode_warehouse=WH-JKT-01")
        assert csv_res.status_code == 200
        assert "no_dokumen" in csv_res.text

    for op_rep in ("contract", "inspection"):
        rep = client.get(f"/api/reports/{op_rep}")
        assert rep.status_code == 200
        assert rep.json()["kpi"]["total_item"] > 0
        csv_res = client.get(f"/api/reports/{op_rep}/export.csv")
        assert csv_res.status_code == 200
        assert "no_dokumen" in csv_res.text

    # 4b. Fact Table Explorer endpoints (5 fact tables aktif + CSV export)
    facts_list = client.get("/api/reports/facts")
    assert facts_list.status_code == 200
    fact_names = [t["fact_name"] for t in facts_list.json()["tables"]]
    assert fact_names == [
        "fact_inbound",
        "fact_booking",
        "fact_shipment",
        "fact_contract",
        "fact_inspection",
    ]
    for fname in fact_names:
        f_res = client.get(f"/api/reports/facts/{fname}?limit=10")
        assert f_res.status_code == 200
        f_body = f_res.json()
        assert f_body["total_rows"] > 0
        assert len(f_body["rows"]) > 0
        assert len(f_body["schema"]) == len(f_body["columns"])
        f_csv = client.get(f"/api/reports/facts/{fname}/export.csv")
        assert f_csv.status_code == 200
        assert "_batch_id" in f_csv.text

    assert client.get("/api/reports/facts/fact_stock_opname").status_code == 404

    # 5. OLTP endpoint harus memberi HTTP 503 informatif ketika CockroachDB masih placeholder
    oltp_res = client.get("/api/transactions/inbound")
    assert oltp_res.status_code == 503
