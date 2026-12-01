"""Seeder deterministik OLTP CockroachDB (9 master + 5x1000 transaksi, ~5% kotor).

Menjalankan:
    python scripts/seed_oltp.py [--reset] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Tambahkan root proyek ke sys.path agar bisa dijalankan langsung dari CLI
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.config import ConfigurationError, get_settings
from etl.db_init import (
    ALL_OLTP_TABLES,
    TRANSACTION_TYPES,
    get_oltp_connection,
    init_oltp_schema,
)
from scripts.dirty_generator import DEFAULT_SEED, generate_master_data, generate_transactions


def insert_rows_batch(conn, table_name: str, rows: list[dict], chunk_size: int = 250) -> int:
    """Menyisipkan daftar dictionary ke tabel CockroachDB secara batch."""
    if not rows:
        return 0
    cols = list(rows[0].keys())
    col_sql = ", ".join(cols)
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"INSERT INTO {table_name} ({col_sql}) VALUES ({placeholders}) ON CONFLICT (id) DO NOTHING"
    total = 0
    with conn.cursor() as cur:
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            params = [tuple(r[c] for c in cols) for r in batch]
            cur.executemany(sql, params)
            total += len(batch)
    return total


def build_seed_payload(count_per_trx: int = 1000, dirty_ratio: float = 0.05, seed: int = DEFAULT_SEED) -> dict:
    """Membangun seluruh payload master dan 5 jenis transaksi di memori."""
    masters = generate_master_data(seed=seed)
    trx_bundles = {}
    for idx, trx_type in enumerate(TRANSACTION_TYPES):
        bundle = generate_transactions(
            trx_type=trx_type,
            count=count_per_trx,
            dirty_ratio=dirty_ratio,
            masters=masters,
            seed=seed + (idx + 1) * 100,
            start_seq=1,
            use_current_ts=False,
        )
        trx_bundles[trx_type] = bundle
    return {"masters": masters, "transactions": trx_bundles}


def run_seed(reset: bool = False, dry_run: bool = False, count_per_trx: int = 1000, dirty_ratio: float = 0.05) -> dict:
    payload = build_seed_payload(count_per_trx=count_per_trx, dirty_ratio=dirty_ratio)

    summary = {
        "masters": {tbl: len(rows) for tbl, rows in payload["masters"].items()},
        "transactions": {trx: b["stats"] for trx, b in payload["transactions"].items()},
        "dry_run": dry_run,
    }

    if dry_run:
        return summary

    cfg = get_settings()
    init_oltp_schema(cfg)

    with get_oltp_connection(cfg) as conn:
        if reset:
            # Gunakan DELETE FROM (bukan TRUNCATE DDL per tabel dalam 1 transaksi)
            # agar cepat & tidak macet pada job schema-change CockroachDB v26.
            for tbl in reversed(ALL_OLTP_TABLES):
                conn.execute(f"DELETE FROM {tbl}")
            conn.commit()

        for tbl, rows in payload["masters"].items():
            insert_rows_batch(conn, tbl, rows)

        for trx_type, bundle in payload["transactions"].items():
            insert_rows_batch(conn, f"trx_{trx_type}_header", bundle["headers"])
            insert_rows_batch(conn, f"trx_{trx_type}_detail", bundle["details"])

        # Tabel operasional (kontrak penyimpanan & contoh pemeriksaan barang)
        from backend.warehouse_service import seed_sample_contracts, seed_sample_inspections

        summary["kontrak_contoh"] = seed_sample_contracts(conn, payload["masters"])
        summary["pemeriksaan_contoh"] = seed_sample_inspections(conn, payload["transactions"], payload["masters"])

        conn.commit()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Seeder deterministik OLTP CockroachDB")
    parser.add_argument("--reset", action="store_true", help="Truncate semua tabel OLTP sebelum seed")
    parser.add_argument("--dry-run", action="store_true", help="Generate di memori dan tampilkan statistik tanpa menulis ke CockroachDB")
    parser.add_argument("--count", type=int, default=1000, help="Jumlah transaksi header per jenis (default: 1000)")
    parser.add_argument("--dirty-ratio", type=float, default=0.05, help="Proporsi data kotor (default: 0.05)")
    args = parser.parse_args()

    try:
        res = run_seed(reset=args.reset, dry_run=args.dry_run, count_per_trx=args.count, dirty_ratio=args.dirty_ratio)
        print(json.dumps(res, indent=2, default=str))
    except ConfigurationError as exc:
        print(f"[KONFIGURASI BELUM SIAP] {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
