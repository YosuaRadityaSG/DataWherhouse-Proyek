"""Langkah 1 ETL: Incremental Extract dari CockroachDB (OLTP) ke DuckDB Data Lake (layer raw).

Menggunakan keyset pagination bertahap (chunk 50.000 baris) + INSERT OR REPLACE
agar ekstraksi >= 1.000.000 baris berjalan hemat RAM dan tetap idempoten.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import duckdb

from etl.config import Settings, get_settings
from etl.db_init import ALL_OLTP_TABLES, bulk_insert_duckdb, get_lake_connection, get_oltp_connection

EXTRACT_CHUNK_SIZE = 50000


def _get_watermark(lake_conn: duckdb.DuckDBPyConnection, table_name: str) -> tuple[datetime | None, str | None]:
    row = lake_conn.execute(
        "SELECT last_updated_at, last_source_pk FROM meta.etl_watermark WHERE source_table = ?",
        [table_name],
    ).fetchone()
    if not row:
        return None, None
    return row[0], row[1]


def _serialize_raw_value(col_name: str, val: Any) -> Any:
    if col_name in ("created_at", "updated_at"):
        return val
    if col_name == "is_deleted":
        return bool(val) if val is not None else False
    if col_name == "line_no":
        return int(val) if val is not None else 1
    if val is None:
        return None
    return str(val)


def extract_incremental_to_lake(
    batch_id: str,
    settings: Settings | None = None,
    oltp_conn=None,
    lake_conn: duckdb.DuckDBPyConnection | None = None,
    chunk_size: int = EXTRACT_CHUNK_SIZE,
) -> dict[str, Any]:
    """Menarik perubahan data (insert, update, soft-delete) secara incremental ke raw.*."""
    cfg = settings or get_settings()
    ingested_at = datetime.now(tz=timezone.utc)

    own_oltp = oltp_conn is None
    own_lake = lake_conn is None

    if own_oltp:
        oltp_conn = get_oltp_connection(cfg)
    if own_lake:
        lake_conn = get_lake_connection(cfg)

    per_table_counts: dict[str, int] = {}
    total_extracted = 0

    try:
        for table_name in ALL_OLTP_TABLES:
            cur_upd, cur_pk = _get_watermark(lake_conn, table_name)

            # Ambil nama kolom target pada tabel raw di DuckDB sekali per tabel
            raw_cols_info = lake_conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'raw' AND table_name = ?
                ORDER BY ordinal_position
                """,
                [table_name],
            ).fetchall()
            raw_cols = [r[0] for r in raw_cols_info]

            table_extracted = 0

            while True:
                with oltp_conn.cursor() as cur:
                    if cur_upd is None:
                        cur.execute(
                            f"SELECT * FROM {table_name} ORDER BY updated_at ASC, id ASC LIMIT %s",
                            (chunk_size,),
                        )
                    else:
                        cur.execute(
                            f"""
                            SELECT * FROM {table_name}
                            WHERE (updated_at > %s)
                               OR (updated_at = %s AND id::STRING > %s)
                            ORDER BY updated_at ASC, id ASC
                            LIMIT %s
                            """,
                            (cur_upd, cur_upd, cur_pk or "", chunk_size),
                        )
                    rows = cur.fetchall()
                    src_cols = [desc.name for desc in cur.description]

                batch_count = len(rows)
                if batch_count == 0:
                    break

                idx_id = src_cols.index("id")
                idx_upd = src_cols.index("updated_at")
                col_pos = {name: i for i, name in enumerate(src_cols)}

                prepared_rows = []
                max_upd = cur_upd
                max_pk = cur_pk

                for r in rows:
                    source_pk = str(r[idx_id])
                    row_upd = r[idx_upd]
                    if max_upd is None or row_upd > max_upd or (row_upd == max_upd and source_pk > (max_pk or "")):
                        max_upd = row_upd
                        max_pk = source_pk

                    out_row = []
                    for rc in raw_cols:
                        if rc == "_source_pk":
                            out_row.append(source_pk)
                        elif rc == "_batch_id":
                            out_row.append(batch_id)
                        elif rc == "_ingested_at":
                            out_row.append(ingested_at)
                        else:
                            out_row.append(_serialize_raw_value(rc, r[col_pos[rc]]))
                    prepared_rows.append(tuple(out_row))

                # Upsert idempoten di DuckDB raw.* berdasarkan _source_pk (PRIMARY KEY)
                lake_conn.execute("BEGIN TRANSACTION")
                try:
                    bulk_insert_duckdb(
                        lake_conn,
                        f"raw.{table_name}",
                        prepared_rows,
                        columns=raw_cols,
                        or_replace=True,
                    )
                    prev_total_row = lake_conn.execute(
                        "SELECT COALESCE(total_rows_extracted, 0) FROM meta.etl_watermark WHERE source_table = ?",
                        [table_name],
                    ).fetchone()
                    prev_total = prev_total_row[0] if prev_total_row else 0

                    lake_conn.execute(
                        """
                        INSERT OR REPLACE INTO meta.etl_watermark
                        (source_table, last_updated_at, last_source_pk, last_batch_id, rows_extracted_last, total_rows_extracted, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        [table_name, max_upd, max_pk, batch_id, table_extracted + batch_count, prev_total + batch_count, ingested_at],
                    )
                    lake_conn.execute("COMMIT")
                except Exception:
                    lake_conn.execute("ROLLBACK")
                    raise

                table_extracted += batch_count
                cur_upd = max_upd
                cur_pk = max_pk

                if batch_count < chunk_size:
                    break

            per_table_counts[table_name] = table_extracted
            total_extracted += table_extracted

            if table_extracted == 0:
                has_wm = lake_conn.execute(
                    "SELECT 1 FROM meta.etl_watermark WHERE source_table = ?",
                    [table_name],
                ).fetchone()
                if not has_wm:
                    lake_conn.execute(
                        """
                        INSERT INTO meta.etl_watermark
                        (source_table, last_updated_at, last_source_pk, last_batch_id, rows_extracted_last, total_rows_extracted, updated_at)
                        VALUES (?, NULL, NULL, ?, 0, 0, ?)
                        """,
                        [table_name, batch_id, ingested_at],
                    )

        return {
            "batch_id": batch_id,
            "total_extracted": total_extracted,
            "per_table": per_table_counts,
        }
    finally:
        if own_oltp and oltp_conn is not None:
            oltp_conn.close()
        if own_lake and lake_conn is not None:
            lake_conn.close()
