"""Script verifikasi menyeluruh seluruh kriteria DD & DW proyek Data Warehouse Gudang.

Memverifikasi:
1. DD #1 & #5 (Bonus): Cluster minimal 3 node terhubung (>= 2 aktif) dalam mode TLS secure (tanpa --insecure).
2. DD #2: Optimasi query dengan Covering Index STORING, Composite PK, dan UUID (+ bukti EXPLAIN).
3. DD #3: 4 Role RBAC CockroachDB (user_admin, user_operator, user_checker, user_analyst) & GRANT/REVOKE live.
4. DD #4 & #6: Minimal 2 tabel OLTP (17 aktif) & jumlah data >= 1.000.000 baris (~5% kotor).
5. DW #1: Data Swamp (raw.*) ditarik secara incremental & idempoten (run ke-2 menarik 0 baris).
6. DW #2: Transform memeriksa & memperbaiki data rusak serta menyimpan histori lintas-batch.
7. DW #3: Star Schema DW, SCD Tipe 2 & Tipe 6, rekonsiliasi lossless + arsip soft-delete (0 data hilang).
8. DW #4: 5 Laporan Analitik BI membaca hanya dari DuckDB DW.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.cluster_service import get_cluster_status, verify_live_db_rbac
from backend.report_service import REPORT_SPECS, query_transaction_report
from etl.config import ConfigurationError, get_settings
from etl.db_init import TRANSACTION_TYPES, dw_session, lake_session
from etl.run_pipeline import compute_reconciliation, run_full_pipeline
from scripts.seed_oltp import run_seed
from scripts.simulate_changes import run_simulation


def main() -> None:
    cfg = get_settings()
    report: dict = {"cockroach_configured": cfg.is_cockroach_configured}

    if not cfg.is_cockroach_configured:
        print(
            "[INFO] CockroachDB di .env belum diisi (masih placeholder). "
            "Verifikasi live OLTP dilewati; memeriksa DuckDB Lake & DW lokal..."
        )
        with lake_session(cfg) as lc, dw_session(cfg) as dc:
            report["local_lake_tables"] = lc.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema IN ('meta','raw','clean')"
            ).fetchone()[0]
            report["local_dw_tables"] = dc.execute(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema IN ('stg','dw')"
            ).fetchone()[0]
        report["reconciliation"] = compute_reconciliation(cfg)
        print(json.dumps(report, indent=2, default=str))
        return

    cluster = get_cluster_status()
    report["dd_cluster"] = {
        "connected": cluster["connected"],
        "tls_secure": cluster["tls_secure"],
        "sslmode": cluster["sslmode"],
        "live_nodes": cluster["live_nodes"],
        "total_nodes": cluster["total_nodes"],
        "meets_cluster_criteria": cluster["meets_cluster_criteria"],
        "total_oltp_rows": cluster["total_oltp_rows"],
        "meets_1m_criteria": cluster["meets_1m_criteria"],
        "storing_index_count": len(cluster["storing_indexes"]),
        "composite_pk_count": len(cluster["composite_pks"]),
    }

    if cluster["total_oltp_rows"] == 0:
        report["seed"] = run_seed(reset=True, count_per_trx=120000, dirty_ratio=0.05)

    report["dd_rbac_live"] = verify_live_db_rbac()

    etl_run_1 = run_full_pipeline(settings=cfg)
    etl_run_2 = run_full_pipeline(settings=cfg)
    assert etl_run_2["rows_extracted"] == 0, f"Run ke-2 harus menarik 0 baris, dapat {etl_run_2['rows_extracted']}"

    sim_res = run_simulation(new_trx_per_type=5, dirty_ratio=0.4)
    etl_run_3 = run_full_pipeline(settings=cfg)

    with dw_session(cfg) as dc:
        scd6 = dc.execute(
            "SELECT COUNT(*) FROM (SELECT sku FROM dw.dim_product WHERE product_sk > 0 GROUP BY sku HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        scd2_sup = dc.execute(
            "SELECT COUNT(*) FROM (SELECT kode_supplier FROM dw.dim_supplier WHERE supplier_sk > 0 GROUP BY kode_supplier HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        scd2_cust = dc.execute(
            "SELECT COUNT(*) FROM (SELECT kode_customer FROM dw.dim_customer WHERE customer_sk > 0 GROUP BY kode_customer HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        archived_del = dc.execute("SELECT COUNT(*) FROM dw.fact_deleted_history").fetchone()[0]

    with lake_session(cfg) as lc:
        distinct_dq_batches = lc.execute("SELECT COUNT(DISTINCT batch_id) FROM meta.dq_dirty_events").fetchone()[0]

    bi_reports = {}
    for rep_key in REPORT_SPECS:
        rep = query_transaction_report(rep_key, limit=5)
        bi_reports[rep_key] = rep["kpi"]

    report.update({
        "etl_run_1_extracted": etl_run_1["rows_extracted"],
        "etl_run_2_extracted_idempotent": etl_run_2["rows_extracted"],
        "simulation": sim_res,
        "etl_run_3_extracted": etl_run_3["rows_extracted"],
        "etl_run_3_clean_mode": etl_run_3["clean"].get("mode"),
        "distinct_dq_history_batches": distinct_dq_batches,
        "archived_deleted_facts": archived_del,
        "reconciliation": etl_run_3["reconciliation"]["totals"],
        "scd_multi_version_entities": {
            "dim_product_scd6": scd6,
            "dim_supplier_scd2": scd2_sup,
            "dim_customer_scd2": scd2_cust,
        },
        "bi_reports_5": bi_reports,
    })
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    try:
        main()
    except ConfigurationError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(2)
