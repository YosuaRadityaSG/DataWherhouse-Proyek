"""Seeder deterministik OLTP CockroachDB (9 master + transaksi skala 1.000.000+ baris, 5% kotor).

Menggunakan streaming batch + COPY FROM STDIN agar seeding >= 1.000.000 baris ke
cluster CockroachDB 3-node secure berjalan cepat dan hemat RAM.

Menjalankan:
    python scripts/seed_oltp.py --reset                # Default 120.000 header/trx (~1.080.000 baris OLTP)
    python scripts/seed_oltp.py --reset --count 1000   # Skala kecil untuk pengujian cepat
"""

from __future__ import annotations

import argparse
import json
import sys
import time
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


def insert_rows_batch(conn, table_name: str, rows: list[dict], chunk_size: int = 500) -> int:
    """Menyisipkan daftar dictionary ke tabel CockroachDB secara batch (aman untuk single & Composite PK)."""
    if not rows:
        return 0
    cols = list(rows[0].keys())
    col_sql = ", ".join(cols)
    placeholders = ", ".join(["%s"] * len(cols))
    sql = f"INSERT INTO {table_name} ({col_sql}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
    total = 0
    with conn.cursor() as cur:
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            params = [tuple(r[c] for c in cols) for r in batch]
            cur.executemany(sql, params)
            total += len(batch)
    return total


def copy_rows_fast(conn, table_name: str, rows: list[dict], chunk_size: int = 10000) -> int:
    """Menyisipkan banyak baris ke CockroachDB sangat cepat via COPY FROM STDIN (fallback ke INSERT jika mock)."""
    if not rows:
        return 0
    cols = list(rows[0].keys())
    col_sql = ", ".join(cols)
    total = 0
    with conn.cursor() as cur:
        if not hasattr(cur, "copy"):
            return insert_rows_batch(conn, table_name, rows)
        for i in range(0, len(rows), chunk_size):
            batch = rows[i : i + chunk_size]
            with cur.copy(f"COPY {table_name} ({col_sql}) FROM STDIN") as copy:
                for r in batch:
                    copy.write_row(tuple(r[c] for c in cols))
            conn.commit()
            total += len(batch)
    return total


def build_seed_payload(
    count_per_trx: int = 1000,
    dirty_ratio: float = 0.05,
    seed: int = DEFAULT_SEED,
    large_scale: bool | None = None,
) -> dict:
    """Membangun seluruh payload master dan transaksi di memori (dipakai unit test & skala kecil)."""
    masters = generate_master_data(seed=seed)
    use_large = (count_per_trx >= 10000) if large_scale is None else large_scale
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
            large_scale=use_large,
        )
        trx_bundles[trx_type] = bundle
    return {"masters": masters, "transactions": trx_bundles}


def _fast_clear_table(conn, table_name: str, batch_size: int = 20000) -> None:
    """Menghapus isi tabel dalam batch agar tidak terkena batas transaksi besar CockroachDB."""
    with conn.cursor() as cur:
        # Coba DELETE bertahap untuk tabel besar
        while True:
            cur.execute(f"DELETE FROM {table_name} LIMIT {batch_size}")
            deleted = cur.rowcount
            conn.commit()
            if deleted is None or deleted < batch_size:
                break


def run_seed(
    reset: bool = False,
    dry_run: bool = False,
    count_per_trx: int = 120000,
    dirty_ratio: float = 0.05,
    chunk_headers: int = 10000,
) -> dict:
    """Menjalankan seeding OLTP (streaming chunk + COPY FROM STDIN untuk mendukung >= 1.000.000 baris)."""
    t0 = time.perf_counter()
    masters = generate_master_data(seed=DEFAULT_SEED)
    use_large = count_per_trx >= 10000

    if dry_run:
        payload = build_seed_payload(count_per_trx=count_per_trx, dirty_ratio=dirty_ratio, large_scale=use_large)
        total_rows = sum(len(v) for v in payload["masters"].values()) + sum(
            b["stats"]["total_headers"] + b["stats"]["total_details"] for b in payload["transactions"].values()
        )
        return {
            "masters": {tbl: len(rows) for tbl, rows in payload["masters"].items()},
            "transactions": {trx: b["stats"] for trx, b in payload["transactions"].items()},
            "total_rows_generated": total_rows,
            "dry_run": True,
        }

    cfg = get_settings()
    init_oltp_schema(cfg)

    trx_stats: dict[str, dict] = {}
    sample_bundles: dict[str, dict] = {}
    total_inserted_rows = 0

    with get_oltp_connection(cfg) as conn:
        if reset:
            print("Membersihkan tabel OLTP lama...", flush=True)
            for tbl in reversed(ALL_OLTP_TABLES):
                _fast_clear_table(conn, tbl)

        for tbl, rows in masters.items():
            total_inserted_rows += insert_rows_batch(conn, tbl, rows)
        conn.commit()

        for idx, trx_type in enumerate(TRANSACTION_TYPES):
            t_trx = time.perf_counter()
            hdr_total = 0
            det_total = 0
            dirty_total = 0
            dirty_breakdown_agg: dict[str, int] = {}
            seq_cursor = 1
            remaining = count_per_trx
            chunk_idx = 0

            while remaining > 0:
                this_chunk = min(chunk_headers, remaining)
                bundle = generate_transactions(
                    trx_type=trx_type,
                    count=this_chunk,
                    dirty_ratio=dirty_ratio,
                    masters=masters,
                    seed=DEFAULT_SEED + (idx + 1) * 10000 + chunk_idx,
                    start_seq=seq_cursor,
                    use_current_ts=False,
                    large_scale=use_large,
                )
                if chunk_idx == 0:
                    sample_bundles[trx_type] = {
                        "headers": bundle["headers"][:5],
                        "details": bundle["details"][:20],
                    }

                if reset:
                    copy_rows_fast(conn, f"trx_{trx_type}_header", bundle["headers"])
                    copy_rows_fast(conn, f"trx_{trx_type}_detail", bundle["details"])
                else:
                    insert_rows_batch(conn, f"trx_{trx_type}_header", bundle["headers"])
                    insert_rows_batch(conn, f"trx_{trx_type}_detail", bundle["details"])
                    conn.commit()

                st = bundle["stats"]
                hdr_total += st["total_headers"]
                det_total += st["total_details"]
                dirty_total += st["dirty_headers"]
                for k, v in st["dirty_breakdown"].items():
                    dirty_breakdown_agg[k] = dirty_breakdown_agg.get(k, 0) + v

                seq_cursor += this_chunk
                remaining -= this_chunk
                chunk_idx += 1

            total_inserted_rows += hdr_total + det_total
            trx_stats[trx_type] = {
                "total_headers": hdr_total,
                "total_details": det_total,
                "dirty_headers": dirty_total,
                "dirty_ratio_actual": round(dirty_total / max(1, hdr_total), 4),
                "dirty_breakdown": dirty_breakdown_agg,
                "elapsed_sec": round(time.perf_counter() - t_trx, 2),
            }
            print(
                f"  [SEED {trx_type}] {hdr_total:,} header + {det_total:,} detail "
                f"(kotor={dirty_total:,} / {trx_stats[trx_type]['dirty_ratio_actual']*100:.2f}%) "
                f"dalam {trx_stats[trx_type]['elapsed_sec']}s",
                flush=True,
            )

        # Tabel operasional (kontrak penyimpanan & contoh pemeriksaan barang)
        from backend.warehouse_service import seed_sample_contracts, seed_sample_inspections

        kontrak_cnt = seed_sample_contracts(conn, masters)
        pemeriksaan_cnt = seed_sample_inspections(conn, sample_bundles, masters)
        total_inserted_rows += kontrak_cnt + pemeriksaan_cnt
        conn.commit()

    return {
        "masters": {tbl: len(rows) for tbl, rows in masters.items()},
        "transactions": trx_stats,
        "kontrak_contoh": kontrak_cnt,
        "pemeriksaan_contoh": pemeriksaan_cnt,
        "total_oltp_rows_seeded": total_inserted_rows,
        "elapsed_sec": round(time.perf_counter() - t0, 2),
        "dry_run": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seeder deterministik OLTP CockroachDB (Mendukung >= 1.000.000 baris)")
    parser.add_argument("--reset", action="store_true", help="Hapus isi tabel OLTP sebelum seed (menggunakan COPY cepat)")
    parser.add_argument("--dry-run", action="store_true", help="Generate di memori dan tampilkan statistik tanpa menulis ke CockroachDB")
    parser.add_argument(
        "--count",
        type=int,
        default=120000,
        help="Jumlah transaksi header per jenis (default: 120000 -> ~1.080.000 total baris OLTP)",
    )
    parser.add_argument("--dirty-ratio", type=float, default=0.05, help="Proporsi data kotor (default: 0.05)")
    parser.add_argument("--chunk-headers", type=int, default=10000, help="Ukuran batch streaming header per COPY (default: 10000)")
    args = parser.parse_args()

    try:
        res = run_seed(
            reset=args.reset,
            dry_run=args.dry_run,
            count_per_trx=args.count,
            dirty_ratio=args.dirty_ratio,
            chunk_headers=args.chunk_headers,
        )
        print(json.dumps(res, indent=2, default=str))
    except ConfigurationError as exc:
        print(f"[KONFIGURASI BELUM SIAP] {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
