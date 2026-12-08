"""Layanan Kontrol ETL & Monitoring Data Quality (membaca DuckDB Lake & rekonsiliasi DW)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
import psycopg

from backend.oltp_service import check_oltp_health
from etl.config import ConfigurationError, get_settings
from etl.db_init import (
    ALL_OLTP_TABLES,
    OPERATIONAL_TABLES,
    TRANSACTION_TYPES,
    dw_session,
    init_dw_schema,
    init_lake_schema,
    lake_session,
)
from etl.run_pipeline import compute_reconciliation, run_full_pipeline


def trigger_etl(force_reprocess: bool = False) -> dict[str, Any]:
    cfg = get_settings()
    try:
        return run_full_pipeline(force_reprocess=force_reprocess, settings=cfg)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail=f"ETL gagal terhubung ke CockroachDB ({cfg.cockroach_host}:{cfg.cockroach_port}): {exc}",
        ) from exc


def get_etl_status() -> dict[str, Any]:
    cfg = get_settings()
    init_lake_schema(cfg)
    init_dw_schema(cfg)

    with lake_session(cfg) as lc:
        watermarks_rel = lc.execute(
            """
            SELECT source_table, last_updated_at, last_source_pk, last_batch_id,
                   rows_extracted_last, total_rows_extracted, updated_at
            FROM meta.etl_watermark
            ORDER BY source_table
            """
        )
        wm_cols = [d[0] for d in watermarks_rel.description]
        active_tables = set(ALL_OLTP_TABLES)
        watermarks = [dict(zip(wm_cols, r)) for r in watermarks_rel.fetchall() if r[0] in active_tables]

        logs_rel = lc.execute(
            """
            SELECT batch_id, run_type, status, started_at, finished_at,
                   rows_extracted, rows_cleaned, rows_rejected, rows_loaded_dw, error_message
            FROM meta.etl_log
            ORDER BY started_at DESC
            LIMIT 25
            """
        )
        log_cols = [d[0] for d in logs_rel.description]
        logs = [dict(zip(log_cols, r)) for r in logs_rel.fetchall()]

        table_counts = []
        for tbl in ALL_OLTP_TABLES:
            raw_total = lc.execute(f"SELECT COUNT(*) FROM raw.{tbl}").fetchone()[0]
            raw_active = lc.execute(f"SELECT COUNT(*) FROM raw.{tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
            clean_cnt = lc.execute(f"SELECT COUNT(*) FROM clean.{tbl}").fetchone()[0]
            rej_cnt = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE source_table = ? AND is_resolved = FALSE", [tbl]).fetchone()[0]
            table_counts.append({
                "table_name": tbl,
                "raw_total": raw_total,
                "raw_active": raw_active,
                "clean_rows": clean_cnt,
                "reject_rows": rej_cnt,
            })

    reconciliation = compute_reconciliation(cfg)

    with dw_session(cfg) as dc:
        scd_summary = {}
        for dim in ["dim_warehouse", "dim_location", "dim_product", "dim_supplier", "dim_customer", "dim_employee", "dim_vehicle", "dim_driver"]:
            sk_col = dim.replace("dim_", "") + "_sk"
            nk_col = dim.replace("dim_", "") + "_id_nk"
            total_vers = dc.execute(f"SELECT COUNT(*) FROM dw.{dim} WHERE {sk_col} > 0").fetchone()[0]
            multi_vers = dc.execute(
                f"SELECT COUNT(*) FROM (SELECT {nk_col} FROM dw.{dim} WHERE {sk_col} > 0 GROUP BY {nk_col} HAVING COUNT(*) > 1)"
            ).fetchone()[0]
            scd_summary[dim] = {"total_rows": total_vers, "entities_with_history": multi_vers}

    return {
        "oltp_health": check_oltp_health(),
        "watermarks": watermarks,
        "logs": logs,
        "table_counts": table_counts,
        "reconciliation": reconciliation,
        "scd_summary": scd_summary,
    }


def get_dq_summary(source_table: str | None = None, rule_code: str | None = None, limit: int = 100) -> dict[str, Any]:
    cfg = get_settings()
    init_lake_schema(cfg)

    with lake_session(cfg) as lc:
        total_rejects = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE is_resolved = FALSE").fetchone()[0]
        total_resolved_rejects = lc.execute("SELECT COUNT(*) FROM meta.dq_rejects WHERE is_resolved = TRUE").fetchone()[0]
        total_dirty_attr_fixed = lc.execute("SELECT COUNT(*) FROM meta.dq_dirty_events").fetchone()[0]

        # Hitung jumlah baris clean unik yang mengalami perbaikan (is_dirty_fixed = TRUE)
        fixed_rows_count = 0
        for t in TRANSACTION_TYPES:
            fixed_rows_count += lc.execute(f"SELECT COUNT(*) FROM clean.trx_{t}_header WHERE is_dirty_fixed = TRUE").fetchone()[0]
            fixed_rows_count += lc.execute(f"SELECT COUNT(*) FROM clean.trx_{t}_detail WHERE is_dirty_fixed = TRUE").fetchone()[0]
        for op_tbl in OPERATIONAL_TABLES:
            fixed_rows_count += lc.execute(f"SELECT COUNT(*) FROM clean.{op_tbl} WHERE is_dirty_fixed = TRUE").fetchone()[0]

        by_rule_rejects_rel = lc.execute(
            """
            SELECT rule_code, COUNT(*) AS total
            FROM meta.dq_rejects
            WHERE is_resolved = FALSE
            GROUP BY rule_code
            ORDER BY total DESC
            """
        )
        by_rule_rejects = [{"rule_code": r[0], "total": r[1]} for r in by_rule_rejects_rel.fetchall()]

        by_rule_fixed_rel = lc.execute(
            """
            SELECT rule_code, COUNT(*) AS total
            FROM meta.dq_dirty_events
            GROUP BY rule_code
            ORDER BY total DESC
            """
        )
        by_rule_fixed = [{"rule_code": r[0], "total": r[1]} for r in by_rule_fixed_rel.fetchall()]

        by_table_rel = lc.execute(
            """
            SELECT source_table, record_level, COUNT(*) AS rejected_count
            FROM meta.dq_rejects
            WHERE is_resolved = FALSE
            GROUP BY source_table, record_level
            ORDER BY rejected_count DESC
            """
        )
        by_table_rejects = [
            {"source_table": r[0], "record_level": r[1], "rejected_count": r[2]}
            for r in by_table_rel.fetchall()
        ]

        # Daftar rejects dengan filter opsional
        where_parts = ["is_resolved = FALSE"]
        params: list[Any] = []
        if source_table:
            where_parts.append("source_table = ?")
            params.append(source_table)
        if rule_code:
            where_parts.append("rule_code = ?")
            params.append(rule_code)

        rej_rel = lc.execute(
            f"""
            SELECT reject_id, batch_id, source_table, record_level, source_pk, no_dokumen,
                   rule_code, reject_reason, raw_payload, rejected_at
            FROM meta.dq_rejects
            WHERE {' AND '.join(where_parts)}
            ORDER BY rejected_at DESC
            LIMIT ?
            """,
            params + [limit],
        )
        rej_cols = [d[0] for d in rej_rel.description]
        rejects = [dict(zip(rej_cols, r)) for r in rej_rel.fetchall()]

        fixed_rel = lc.execute(
            """
            SELECT event_id, batch_id, source_table, source_pk, column_name,
                   rule_code, dirty_value, clean_value, cleaned_at
            FROM meta.dq_dirty_events
            ORDER BY cleaned_at DESC
            LIMIT 100
            """
        )
        fix_cols = [d[0] for d in fixed_rel.description]
        dirty_events = [dict(zip(fix_cols, r)) for r in fixed_rel.fetchall()]

        dq_log_rel = lc.execute(
            """
            SELECT log_id, batch_id, table_name, rule_code, rule_category, rule_description, affected_rows, executed_at
            FROM meta.dq_log
            ORDER BY executed_at DESC
            LIMIT 100
            """
        )
        log_cols = [d[0] for d in dq_log_rel.description]
        dq_logs = [dict(zip(log_cols, r)) for r in dq_log_rel.fetchall()]

        mapping_rel = lc.execute(
            "SELECT mapping_id, domain, dirty_value, clean_value, is_active FROM meta.dq_typo_mapping ORDER BY mapping_id"
        )
        map_cols = [d[0] for d in mapping_rel.description]
        typo_mappings = [dict(zip(map_cols, r)) for r in mapping_rel.fetchall()]

    return {
        "summary": {
            "total_dirty_found": fixed_rows_count + total_rejects,
            "total_fixed_rows": fixed_rows_count,
            "total_fixed_attributes": total_dirty_attr_fixed,
            "total_rejected_rows": total_rejects,
            "total_resolved_rejects": total_resolved_rejects,
            "total_historical_rejects": total_rejects + total_resolved_rejects,
        },
        "by_rule_rejects": by_rule_rejects,
        "by_rule_fixed": by_rule_fixed,
        "by_table_rejects": by_table_rejects,
        "rejects": rejects,
        "dirty_events": dirty_events,
        "dq_logs": dq_logs,
        "typo_mappings": typo_mappings,
    }
