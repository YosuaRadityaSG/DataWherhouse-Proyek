"""Simulasi perubahan master data, transaksi baru, update, dan soft-delete di OLTP.

Digunakan untuk mendemonstrasikan:
1. Incremental extraction berbasis updated_at & is_deleted.
2. SCD Tipe 2 pada dim_supplier, dim_customer, dim_location, dim_employee.
3. SCD Tipe 6 pada dim_product (perubahan berat_kg/kategori).
4. As-of join transaksi baru ke versi dimensi terbaru.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.config import ConfigurationError, get_settings
from etl.db_init import TRANSACTION_TYPES, get_oltp_connection
from scripts.dirty_generator import WIB, generate_transactions
from scripts.seed_oltp import insert_rows_batch


def _load_masters_from_oltp(conn) -> dict[str, list[dict]]:
    """Membaca data master aktif saat ini dari CockroachDB."""
    tables = [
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
    masters: dict[str, list[dict]] = {}
    with conn.cursor() as cur:
        for tbl in tables:
            cur.execute(f"SELECT * FROM {tbl} WHERE is_deleted = false ORDER BY kode_warehouse" if tbl == "master_warehouse" else f"SELECT * FROM {tbl} WHERE is_deleted = false")
            cols = [desc.name for desc in cur.description]
            masters[tbl] = [dict(zip(cols, row)) for row in cur.fetchall()]
    return masters


def run_simulation(new_trx_per_type: int = 5, dirty_ratio: float = 0.0) -> dict:
    cfg = get_settings()
    now_ts = datetime.now(tz=WIB)
    changes_summary: dict[str, list[dict]] = {
        "produk_updated": [],
        "supplier_updated": [],
        "customer_updated": [],
        "employee_updated": [],
        "location_updated": [],
        "trx_updated": [],
        "trx_soft_deleted": [],
        "new_transactions": [],
    }

    with get_oltp_connection(cfg) as conn:
        with conn.cursor() as cur:
            # 1. Perubahan berat_kg & kategori produk -> memicu SCD Tipe 6 pada dim_product
            cur.execute(
                """
                SELECT sku, nama_produk, kode_kategori, berat_kg
                FROM master_produk
                WHERE is_deleted = false
                ORDER BY sku
                LIMIT 3
                """
            )
            prods = cur.fetchall()
            for idx, (sku, nama, kode_kat, berat) in enumerate(prods):
                new_berat = (Decimal(str(berat)) * Decimal("1.20")).quantize(Decimal("0.001"))
                new_kat = "KAT-OTOM" if idx == 0 and kode_kat != "KAT-OTOM" else kode_kat
                cur.execute(
                    """
                    UPDATE master_produk
                    SET berat_kg = %s, kode_kategori = %s, updated_at = %s
                    WHERE sku = %s
                    """,
                    (new_berat, new_kat, now_ts, sku),
                )
                changes_summary["produk_updated"].append(
                    {"sku": sku, "old_berat_kg": str(berat), "new_berat_kg": str(new_berat), "new_kat": new_kat}
                )

            # 2. Perubahan alamat & kota supplier -> memicu SCD Tipe 2 dim_supplier
            cur.execute("SELECT kode_supplier, alamat, kota FROM master_supplier WHERE is_deleted = false ORDER BY kode_supplier LIMIT 2")
            for kode_sup, alamat, kota in cur.fetchall():
                new_alamat = f"Jl. Logistik Baru No. 88 (Relokasi {now_ts.strftime('%H:%M')})"
                new_kota = "Bekasi" if kota != "Bekasi" else "Tangerang"
                cur.execute(
                    "UPDATE master_supplier SET alamat = %s, kota = %s, updated_at = %s WHERE kode_supplier = %s",
                    (new_alamat, new_kota, now_ts, kode_sup),
                )
                changes_summary["supplier_updated"].append({"kode_supplier": kode_sup, "new_kota": new_kota})

            # 3. Perubahan tier customer -> memicu SCD Tipe 2 dim_customer
            cur.execute("SELECT kode_customer, tier_customer FROM master_customer WHERE is_deleted = false ORDER BY kode_customer LIMIT 2")
            for kode_cust, tier in cur.fetchall():
                new_tier = "PLATINUM" if tier != "PLATINUM" else "VIP_ENTERPRISE"
                cur.execute(
                    "UPDATE master_customer SET tier_customer = %s, updated_at = %s WHERE kode_customer = %s",
                    (new_tier, now_ts, kode_cust),
                )
                changes_summary["customer_updated"].append({"kode_customer": kode_cust, "old_tier": tier, "new_tier": new_tier})

            # 4. Mutasi penempatan karyawan -> memicu SCD Tipe 2 dim_employee
            cur.execute("SELECT kode_karyawan, kode_warehouse, jabatan FROM master_karyawan WHERE is_deleted = false ORDER BY kode_karyawan LIMIT 2")
            for kode_emp, wh, jab in cur.fetchall():
                new_wh = "WH-SBY-01" if wh != "WH-SBY-01" else "WH-JKT-01"
                new_jab = f"Senior {jab}" if not jab.startswith("Senior") else jab
                cur.execute(
                    "UPDATE master_karyawan SET kode_warehouse = %s, jabatan = %s, updated_at = %s WHERE kode_karyawan = %s",
                    (new_wh, new_jab, now_ts, kode_emp),
                )
                changes_summary["employee_updated"].append({"kode_karyawan": kode_emp, "new_wh": new_wh, "new_jabatan": new_jab})

            # 5. Perubahan kapasitas lokasi -> memicu SCD Tipe 2 dim_location
            cur.execute("SELECT kode_lokasi, kapasitas_unit FROM master_lokasi WHERE is_deleted = false ORDER BY kode_lokasi LIMIT 2")
            for kode_loc, kap in cur.fetchall():
                new_kap = int(kap) + 250
                cur.execute(
                    "UPDATE master_lokasi SET kapasitas_unit = %s, updated_at = %s WHERE kode_lokasi = %s",
                    (new_kap, now_ts, kode_loc),
                )
                changes_summary["location_updated"].append({"kode_lokasi": kode_loc, "new_kapasitas": new_kap})

            # 6. Update catatan pada 1 transaksi inbound & soft-delete 1 transaksi inbound
            cur.execute("SELECT id, no_dokumen FROM trx_inbound_header WHERE is_deleted = false ORDER BY created_at ASC LIMIT 2")
            inb_rows = cur.fetchall()
            if len(inb_rows) >= 1:
                cur.execute(
                    "UPDATE trx_inbound_header SET catatan = %s, updated_at = %s WHERE id = %s",
                    ("Diperbarui saat simulasi incremental", now_ts, inb_rows[0][0]),
                )
                changes_summary["trx_updated"].append({"table": "trx_inbound_header", "no_dokumen": inb_rows[0][1]})
            if len(inb_rows) >= 2:
                del_id = inb_rows[1][0]
                cur.execute("UPDATE trx_inbound_header SET is_deleted = true, updated_at = %s WHERE id = %s", (now_ts, del_id))
                cur.execute("UPDATE trx_inbound_detail SET is_deleted = true, updated_at = %s WHERE header_id = %s", (now_ts, del_id))
                changes_summary["trx_soft_deleted"].append({"table": "trx_inbound_header", "no_dokumen": inb_rows[1][1]})

        conn.commit()

        # 7. Tambahkan transaksi baru bertanggal hari ini (updated_at > now_ts) agar as-of join menempel ke versi SCD terbaru
        masters = _load_masters_from_oltp(conn)
        trx_ts = now_ts + timedelta(seconds=2)
        for idx, trx_type in enumerate(TRANSACTION_TYPES):
            bundle = generate_transactions(
                trx_type=trx_type,
                count=new_trx_per_type,
                dirty_ratio=dirty_ratio,
                masters=masters,
                seed=int(now_ts.timestamp()) + idx,
                start_seq=90001,
                date_start=date(2026, 11, 24),
                date_end=date(2026, 11, 24),
                base_audit_ts=trx_ts,
                use_current_ts=True,
            )
            # Pastikan timestamp transaksi setelah perubahan master
            for h in bundle["headers"]:
                h["created_at"] = trx_ts
                h["updated_at"] = trx_ts
            for d in bundle["details"]:
                d["created_at"] = trx_ts
                d["updated_at"] = trx_ts
            insert_rows_batch(conn, f"trx_{trx_type}_header", bundle["headers"])
            insert_rows_batch(conn, f"trx_{trx_type}_detail", bundle["details"])
            changes_summary["new_transactions"].append(
                {"trx_type": trx_type, "headers": len(bundle["headers"]), "details": len(bundle["details"])}
            )
        conn.commit()

    return changes_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulasi perubahan master SCD dan transaksi incremental")
    parser.add_argument("--new-trx", type=int, default=5, help="Jumlah transaksi baru per jenis (default: 5)")
    parser.add_argument("--dirty-ratio", type=float, default=0.0, help="Proporsi kotor pada transaksi simulasi (default: 0.0)")
    args = parser.parse_args()

    try:
        res = run_simulation(new_trx_per_type=args.new_trx, dirty_ratio=args.dirty_ratio)
        print(json.dumps(res, indent=2, default=str))
    except ConfigurationError as exc:
        print(f"[KONFIGURASI BELUM SIAP] {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
