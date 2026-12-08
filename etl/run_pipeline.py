"""Orchestrator Pipeline ETL End-to-End: OLTP CockroachDB -> DuckDB Lake -> DuckDB DW."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.clean_lake import clean_lake_layer
from etl.config import ConfigurationError, Settings, get_settings
from etl.db_init import (
    DUCKDB_LOCK,
    TRANSACTION_TYPES,
    dw_session,
    init_dw_schema,
    init_lake_schema,
    lake_session,
)
from etl.extract_oltp import extract_incremental_to_lake
from etl.load_dw_etlt import run_dw_etlt


def compute_reconciliation(settings: Settings | None = None) -> dict[str, Any]:
    """Menghitung metrik rekonsiliasi antara raw, clean, dq_rejects, dan dw.fact_*."""
    cfg = settings or get_settings()
    with lake_session(cfg) as lc, dw_session(cfg) as dc:
        per_trx = {}
        sum_raw_det = 0
        sum_clean_det = 0
        sum_reject_det = 0
        sum_fact = 0

        for trx_type in TRANSACTION_TYPES:
            raw_h = lc.execute(f"SELECT COUNT(*) FROM raw.trx_{trx_type}_header WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
            clean_h = lc.execute(f"SELECT COUNT(*) FROM clean.trx_{trx_type}_header").fetchone()[0]
            rej_h = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE source_table = ? AND is_resolved = FALSE", [f"trx_{trx_type}_header"]).fetchone()[0]

            raw_d = lc.execute(f"SELECT COUNT(*) FROM raw.trx_{trx_type}_detail WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
            clean_d = lc.execute(f"SELECT COUNT(*) FROM clean.trx_{trx_type}_detail").fetchone()[0]
            rej_d = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE source_table = ? AND is_resolved = FALSE", [f"trx_{trx_type}_detail"]).fetchone()[0]

            fact_cnt = dc.execute(f"SELECT COUNT(*) FROM dw.fact_{trx_type}").fetchone()[0]

            sum_raw_det += raw_d
            sum_clean_det += clean_d
            sum_reject_det += rej_d
            sum_fact += fact_cnt

            per_trx[trx_type] = {
                "raw_headers_active": raw_h,
                "clean_headers": clean_h,
                "rejected_headers": rej_h,
                "raw_details_active": raw_d,
                "clean_details": clean_d,
                "rejected_details": rej_d,
                "dw_fact_rows": fact_cnt,
                "fact_equals_clean": fact_cnt == clean_d,
                "diff_equals_rejects": (raw_d - fact_cnt) == rej_d,
            }

        op_reconciliation = {}
        for op_key, raw_tbl, fact_tbl in [
            ("contract", "kontrak_penyimpanan", "fact_contract"),
            ("inspection", "trx_pemeriksaan", "fact_inspection"),
        ]:
            raw_op = lc.execute(f"SELECT COUNT(*) FROM raw.{raw_tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
            clean_op = lc.execute(f"SELECT COUNT(*) FROM clean.{raw_tbl}").fetchone()[0]
            rej_op = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE source_table = ? AND is_resolved = FALSE", [raw_tbl]).fetchone()[0]
            fact_op = dc.execute(f"SELECT COUNT(*) FROM dw.{fact_tbl}").fetchone()[0]
            op_reconciliation[op_key] = {
                "source_table": raw_tbl,
                "raw_active": raw_op,
                "clean_rows": clean_op,
                "rejected_rows": rej_op,
                "dw_fact_rows": fact_op,
                "fact_equals_clean": fact_op == clean_op,
                "diff_equals_rejects": (raw_op - fact_op) == rej_op,
            }

        total_rejects_all = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE is_resolved = FALSE").fetchone()[0]
        total_rejects_resolved = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE is_resolved = TRUE").fetchone()[0]
        total_dirty_fixed_events = lc.execute("SELECT COUNT(*) FROM meta.dq_dirty_events").fetchone()[0]
        archived_deleted_facts = dc.execute("SELECT COUNT(*) FROM dw.fact_deleted_history").fetchone()[0]
        return {
            "per_transaction": per_trx,
            "operational": op_reconciliation,
            "totals": {
                "raw_details_active": sum_raw_det,
                "clean_details": sum_clean_det,
                "rejected_details": sum_reject_det,
                "dw_fact_rows": sum_fact,
                "dw_operational_fact_rows": sum(v["dw_fact_rows"] for v in op_reconciliation.values()),
                "archived_deleted_facts": archived_deleted_facts,
                "total_dq_rejects_all_levels": total_rejects_all,
                "total_dq_rejects_resolved_history": total_rejects_resolved,
                "total_dirty_attr_fixed": total_dirty_fixed_events,
                "fact_equals_clean": sum_fact == sum_clean_det and all(v["fact_equals_clean"] for v in op_reconciliation.values()),
                "detail_diff_equals_detail_rejects": (sum_raw_det - sum_fact) == sum_reject_det and all(v["diff_equals_rejects"] for v in op_reconciliation.values()),
            },
        }


def run_full_pipeline(force_reprocess: bool = False, settings: Settings | None = None, oltp_conn=None) -> dict[str, Any]:
    """Menjalankan pipeline ETL incremental lengkap dari CockroachDB ke Lake dan DW."""
    cfg = settings or get_settings()
    with DUCKDB_LOCK:
        init_lake_schema(cfg)
        init_dw_schema(cfg)

        batch_id = f"BATCH-{datetime.now(tz=timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
        started_at = datetime.now(tz=timezone.utc)

        with lake_session(cfg) as lc:
            lc.execute(
                """
                INSERT INTO meta.etl_log
                (batch_id, run_type, status, started_at, rows_extracted, rows_cleaned, rows_rejected, rows_loaded_dw)
                VALUES (?, ?, 'RUNNING', ?, 0, 0, 0, 0)
                """,
                [batch_id, "FORCE_REPROCESS" if force_reprocess else "INCREMENTAL", started_at],
            )

        try:
            ext_res = extract_incremental_to_lake(batch_id=batch_id, settings=cfg, oltp_conn=oltp_conn)
            rows_extracted = ext_res["total_extracted"]

            # Jalankan cleaning & ETLT hanya jika ada data baru/berubah atau force_reprocess
            if rows_extracted > 0 or force_reprocess:
                clean_res = clean_lake_layer(batch_id=batch_id, settings=cfg, force_reprocess=force_reprocess)
                dw_res = run_dw_etlt(batch_id=batch_id, settings=cfg)
                rows_cleaned = sum(v["clean_details"] for v in clean_res["transactions"].values()) + sum(
                    v["clean_rows"] for v in clean_res.get("operational", {}).values()
                )
                rows_rejected = clean_res["total_rejected_rows"]
                rows_loaded_dw = dw_res["total_fact_rows"]
            else:
                clean_res = {"skipped": True, "reason": "Tidak ada data baru atau perubahan dari OLTP"}
                dw_res = {"skipped": True, "reason": "Tidak ada perubahan di layer clean"}
                rows_cleaned = 0
                rows_rejected = 0
                rows_loaded_dw = 0

            finished_at = datetime.now(tz=timezone.utc)
            reconciliation = compute_reconciliation(cfg)

            details_payload = {
                "extract": ext_res,
                "clean": clean_res,
                "dw": dw_res,
                "reconciliation": reconciliation["totals"],
            }

            with lake_session(cfg) as lc:
                lc.execute(
                    """
                    UPDATE meta.etl_log
                    SET status = 'SUCCESS',
                        finished_at = ?,
                        rows_extracted = ?,
                        rows_cleaned = ?,
                        rows_rejected = ?,
                        rows_loaded_dw = ?,
                        details_json = ?
                    WHERE batch_id = ?
                    """,
                    [
                        finished_at,
                        rows_extracted,
                        rows_cleaned,
                        rows_rejected,
                        rows_loaded_dw,
                        json.dumps(details_payload, default=str),
                        batch_id,
                    ],
                )

            return {
                "batch_id": batch_id,
                "status": "SUCCESS",
                "started_at": started_at.isoformat(),
                "finished_at": finished_at.isoformat(),
                "rows_extracted": rows_extracted,
                "rows_cleaned": rows_cleaned,
                "rows_rejected": rows_rejected,
                "rows_loaded_dw": rows_loaded_dw,
                "extract": ext_res,
                "clean": clean_res,
                "dw": dw_res,
                "reconciliation": reconciliation,
            }
        except Exception as exc:
            finished_at = datetime.now(tz=timezone.utc)
            with lake_session(cfg) as lc:
                lc.execute(
                    """
                    UPDATE meta.etl_log
                    SET status = 'FAILED', finished_at = ?, error_message = ?
                    WHERE batch_id = ?
                    """,
                    [finished_at, str(exc), batch_id],
                )
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Jalankan pipeline ETL Incremental + Data Quality + DW ETLT")
    parser.add_argument("--force", action="store_true", help="Proses ulang layer clean dan DW meski tidak ada baris baru ditarik")
    args = parser.parse_args()

    try:
        res = run_full_pipeline(force_reprocess=args.force)
        print(json.dumps(res, indent=2, default=str))
    except ConfigurationError as exc:
        print(f"[KONFIGURASI BELUM SIAP] {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
