"""Langkah 3 ETL (ETLT): Lake clean.* -> DW stg.* -> Transform SCD Tipe 2, SCD Tipe 6, & Fact As-Of Join."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import duckdb

from etl.config import Settings, get_settings
from etl.db_init import TRANSACTION_TYPES, get_dw_connection

# Konfigurasi tabel SCD Tipe 2 yang seragam (parameterized, tanpa duplikasi logika)
SCD2_SPECS: list[dict[str, Any]] = [
    {
        "dim_table": "dw.dim_warehouse",
        "stg_table": "stg.dim_warehouse_src",
        "sk_col": "warehouse_sk",
        "seq_name": "dw.seq_warehouse_sk",
        "nk_col": "warehouse_id_nk",
        "cols": ["kode_warehouse", "nama_warehouse", "kota", "alamat", "kapasitas_total", "status_aktif"],
    },
    {
        "dim_table": "dw.dim_location",
        "stg_table": "stg.dim_location_src",
        "sk_col": "location_sk",
        "seq_name": "dw.seq_location_sk",
        "nk_col": "location_id_nk",
        "cols": ["kode_lokasi", "kode_warehouse", "nama_warehouse", "zona", "lorong", "rak", "bin", "kapasitas_unit", "status_aktif"],
    },
    {
        "dim_table": "dw.dim_supplier",
        "stg_table": "stg.dim_supplier_src",
        "sk_col": "supplier_sk",
        "seq_name": "dw.seq_supplier_sk",
        "nk_col": "supplier_id_nk",
        "cols": ["kode_supplier", "nama_supplier", "alamat", "kota", "telepon", "email", "kategori_pemasok"],
    },
    {
        "dim_table": "dw.dim_customer",
        "stg_table": "stg.dim_customer_src",
        "sk_col": "customer_sk",
        "seq_name": "dw.seq_customer_sk",
        "nk_col": "customer_id_nk",
        "cols": ["kode_customer", "nama_customer", "tier_customer", "alamat", "kota", "telepon"],
    },
    {
        "dim_table": "dw.dim_employee",
        "stg_table": "stg.dim_employee_src",
        "sk_col": "employee_sk",
        "seq_name": "dw.seq_employee_sk",
        "nk_col": "employee_id_nk",
        "cols": ["kode_karyawan", "nama_karyawan", "jabatan", "departemen", "kode_warehouse", "status_aktif"],
    },
    {
        "dim_table": "dw.dim_vehicle",
        "stg_table": "stg.dim_vehicle_src",
        "sk_col": "vehicle_sk",
        "seq_name": "dw.seq_vehicle_sk",
        "nk_col": "vehicle_id_nk",
        "cols": ["kode_kendaraan", "no_plat", "jenis_truk", "kapasitas_kg", "status_kendaraan"],
    },
    {
        "dim_table": "dw.dim_driver",
        "stg_table": "stg.dim_driver_src",
        "sk_col": "driver_sk",
        "seq_name": "dw.seq_driver_sk",
        "nk_col": "driver_id_nk",
        "cols": ["kode_driver", "nama_driver", "no_sim", "telepon", "status_driver"],
    },
]


def _stage_from_lake_to_dw(dw_conn: duckdb.DuckDBPyConnection, batch_id: str) -> None:
    """E-T-L: Extract dari lake.clean.*, transformasi ringan (hash & metrik), Load ke dw_db.stg.*."""
    stg_tables = [
        "stg.dim_warehouse_src", "stg.dim_location_src", "stg.dim_product_src",
        "stg.dim_supplier_src", "stg.dim_customer_src", "stg.dim_employee_src",
        "stg.dim_vehicle_src", "stg.dim_driver_src",
        "stg.fact_inbound_src", "stg.fact_stock_opname_src", "stg.fact_booking_src",
        "stg.fact_sorting_src", "stg.fact_shipment_src",
        "stg.fact_contract_src", "stg.fact_inspection_src",
    ]
    for tbl in stg_tables:
        dw_conn.execute(f"DELETE FROM {tbl}")

    # Load Dimensi Staging
    dw_conn.execute("""
        INSERT INTO stg.dim_warehouse_src
        SELECT
            _source_pk, kode_warehouse, nama_warehouse, kota, alamat, kapasitas_total, status_aktif,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_warehouse, nama_warehouse, kota, alamat, kapasitas_total::VARCHAR, status_aktif))
        FROM lake_db.clean.master_warehouse
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_location_src
        SELECT
            l._source_pk, l.kode_lokasi, l.kode_warehouse, COALESCE(w.nama_warehouse, l.kode_warehouse),
            l.zona, l.lorong, l.rak, l.bin, l.kapasitas_unit, l.status_aktif,
            l.source_updated_at, l.is_deleted,
            md5(concat_ws('|', l.kode_lokasi, l.kode_warehouse, COALESCE(w.nama_warehouse, ''), l.zona, l.lorong, l.rak, l.bin, l.kapasitas_unit::VARCHAR, l.status_aktif))
        FROM lake_db.clean.master_lokasi l
        LEFT JOIN lake_db.clean.master_warehouse w ON l.kode_warehouse = w.kode_warehouse
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_product_src
        SELECT
            p._source_pk, p.sku, p.nama_produk, p.satuan_standar, p.berat_kg,
            p.kode_kategori, COALESCE(k.nama_kategori, p.kode_kategori), p.status_aktif,
            GREATEST(p.source_updated_at, COALESCE(k.source_updated_at, p.source_updated_at)),
            p.is_deleted,
            md5(concat_ws('|', p.sku, p.nama_produk, p.satuan_standar, p.berat_kg::VARCHAR, p.kode_kategori, COALESCE(k.nama_kategori, ''), p.status_aktif))
        FROM lake_db.clean.master_produk p
        LEFT JOIN lake_db.clean.master_kategori_produk k ON p.kode_kategori = k.kode_kategori
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_supplier_src
        SELECT
            _source_pk, kode_supplier, nama_supplier, alamat, kota, telepon, email, kategori_pemasok,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_supplier, nama_supplier, alamat, kota, COALESCE(telepon,''), COALESCE(email,''), kategori_pemasok))
        FROM lake_db.clean.master_supplier
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_customer_src
        SELECT
            _source_pk, kode_customer, nama_customer, tier_customer, alamat, kota, telepon,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_customer, nama_customer, tier_customer, alamat, kota, COALESCE(telepon,'')))
        FROM lake_db.clean.master_customer
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_employee_src
        SELECT
            _source_pk, kode_karyawan, nama_karyawan, jabatan, departemen, kode_warehouse, status_aktif,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_karyawan, nama_karyawan, jabatan, departemen, kode_warehouse, status_aktif))
        FROM lake_db.clean.master_karyawan
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_vehicle_src
        SELECT
            _source_pk, kode_kendaraan, no_plat, jenis_truk, kapasitas_kg, status_kendaraan,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_kendaraan, no_plat, jenis_truk, kapasitas_kg::VARCHAR, status_kendaraan))
        FROM lake_db.clean.master_kendaraan
    """)

    dw_conn.execute("""
        INSERT INTO stg.dim_driver_src
        SELECT
            _source_pk, kode_driver, nama_driver, no_sim, telepon, status_driver,
            source_updated_at, is_deleted,
            md5(concat_ws('|', kode_driver, nama_driver, no_sim, COALESCE(telepon,''), status_driver))
        FROM lake_db.clean.master_driver
    """)

    # Load 5 Fact Staging (transform ringan: kalkulasi metrik berat penitipan & date_sk)
    dw_conn.execute(
        """
        INSERT INTO stg.fact_inbound_src
        SELECT
            d._source_pk, h._source_pk,
            CAST(strftime(h.tanggal_inbound, '%Y%m%d') AS INTEGER),
            h.kode_warehouse, d.kode_lokasi, d.sku, h.kode_supplier,
            COALESCE(h.kode_karyawan_penerima, 'UNKNOWN'),
            h.no_dokumen, d.line_no, h.no_surat_jalan, h.no_plat_pengirim,
            h.status_dokumen, d.kondisi_barang, d.satuan, h.trx_timestamp,
            d.qty, ROUND(d.qty * COALESCE(p.berat_kg, 1.000), 3), ?
        FROM lake_db.clean.trx_inbound_detail d
        JOIN lake_db.clean.trx_inbound_header h ON d.header_id = h._source_pk
        LEFT JOIN lake_db.clean.master_produk p ON d.sku = p.sku
        """,
        [batch_id],
    )

    dw_conn.execute(
        """
        INSERT INTO stg.fact_stock_opname_src
        SELECT
            d._source_pk, h._source_pk,
            CAST(strftime(h.tanggal_opname, '%Y%m%d') AS INTEGER),
            h.kode_warehouse, d.kode_lokasi, d.sku,
            COALESCE(h.kode_karyawan_petugas, 'UNKNOWN'),
            h.no_dokumen, d.line_no, h.status_opname, d.satuan, d.keterangan_selisih,
            h.trx_timestamp, d.qty_sistem, d.qty_fisik,
            (d.qty_fisik - d.qty_sistem),
            ROUND((d.qty_fisik - d.qty_sistem) * COALESCE(p.berat_kg, 1.000), 3), ?
        FROM lake_db.clean.trx_stock_opname_detail d
        JOIN lake_db.clean.trx_stock_opname_header h ON d.header_id = h._source_pk
        LEFT JOIN lake_db.clean.master_produk p ON d.sku = p.sku
        """,
        [batch_id],
    )

    dw_conn.execute(
        """
        INSERT INTO stg.fact_booking_src
        SELECT
            d._source_pk, h._source_pk,
            CAST(strftime(h.tanggal_booking, '%Y%m%d') AS INTEGER),
            CAST(strftime(h.tanggal_expired_booking, '%Y%m%d') AS INTEGER),
            h.kode_warehouse, d.kode_lokasi, d.sku, h.kode_customer,
            COALESCE(h.kode_karyawan_admin, 'UNKNOWN'),
            h.no_dokumen, d.line_no, h.status_booking, h.prioritas, d.satuan,
            h.trx_timestamp, d.qty_booking,
            ROUND(d.qty_booking * COALESCE(p.berat_kg, 1.000), 3), ?
        FROM lake_db.clean.trx_booking_detail d
        JOIN lake_db.clean.trx_booking_header h ON d.header_id = h._source_pk
        LEFT JOIN lake_db.clean.master_produk p ON d.sku = p.sku
        """,
        [batch_id],
    )

    dw_conn.execute(
        """
        INSERT INTO stg.fact_sorting_src
        SELECT
            d._source_pk, h._source_pk,
            CAST(strftime(h.tanggal_sorting, '%Y%m%d') AS INTEGER),
            h.kode_warehouse, d.kode_lokasi_asal, d.sku,
            COALESCE(h.kode_karyawan_sorter, 'UNKNOWN'),
            COALESCE(h.kode_kendaraan_target, 'UNKNOWN'),
            h.no_dokumen, d.line_no, h.no_booking_ref, d.no_koli,
            h.zona_staging, h.status_sorting, d.hasil_qc, d.satuan,
            h.trx_timestamp, d.qty_sorted, d.berat_total_kg, ?
        FROM lake_db.clean.trx_sorting_detail d
        JOIN lake_db.clean.trx_sorting_header h ON d.header_id = h._source_pk
        """,
        [batch_id],
    )

    dw_conn.execute(
        """
        INSERT INTO stg.fact_shipment_src
        WITH det_counts AS (
            SELECT header_id, COUNT(*) AS cnt FROM lake_db.clean.trx_shipment_detail GROUP BY header_id
        )
        SELECT
            d._source_pk, h._source_pk,
            CAST(strftime(h.tanggal_berangkat, '%Y%m%d') AS INTEGER),
            CAST(strftime(h.tanggal_tiba_estimasi, '%Y%m%d') AS INTEGER),
            h.kode_warehouse_asal, d.kode_lokasi_asal, d.sku, h.kode_customer,
            COALESCE(h.kode_kendaraan, 'UNKNOWN'),
            COALESCE(h.kode_driver, 'UNKNOWN'),
            COALESCE(h.kode_karyawan_dispatcher, 'UNKNOWN'),
            h.no_dokumen, d.line_no, h.status_shipment, d.satuan,
            h.trx_timestamp, d.qty_kirim, d.berat_kg,
            ROUND(h.ongkos_kirim / GREATEST(dc.cnt, 1), 2), ?
        FROM lake_db.clean.trx_shipment_detail d
        JOIN lake_db.clean.trx_shipment_header h ON d.header_id = h._source_pk
        JOIN det_counts dc ON d.header_id = dc.header_id
        """,
        [batch_id],
    )

    # Load 2 Fact Operasional Staging (Kontrak Penyimpanan & Pemeriksaan Barang)
    dw_conn.execute(
        """
        INSERT INTO stg.fact_contract_src
        SELECT
            _source_pk,
            CAST(strftime(tanggal_mulai, '%Y%m%d') AS INTEGER),
            CAST(strftime(tanggal_selesai, '%Y%m%d') AS INTEGER),
            kode_warehouse, kode_customer, no_kontrak, status_kontrak, catatan,
            trx_timestamp, kapasitas_unit, durasi_bulan, tarif_bulanan, total_nilai_kontrak, ?
        FROM lake_db.clean.kontrak_penyimpanan
        """,
        [batch_id],
    )

    dw_conn.execute(
        """
        INSERT INTO stg.fact_inspection_src
        SELECT
            _source_pk, header_id,
            CAST(strftime(tanggal_periksa, '%Y%m%d') AS INTEGER),
            COALESCE(kode_warehouse, 'UNKNOWN'),
            trx_type, no_dokumen, hasil, hasil_otomatis, diperiksa_oleh, catatan,
            trx_timestamp, jumlah_item_diperiksa, jumlah_item_tidak_sesuai,
            CASE WHEN hasil = 'SESUAI' THEN 1 ELSE 0 END, ?
        FROM lake_db.clean.trx_pemeriksaan
        """,
        [batch_id],
    )


def _apply_scd2(dw_conn: duckdb.DuckDBPyConnection, spec: dict[str, Any]) -> dict[str, int]:
    """Menerapkan SCD Tipe 2 secara idempoten dari stg ke dw.dim_*."""
    dim = spec["dim_table"]
    stg = spec["stg_table"]
    sk_col = spec["sk_col"]
    seq = spec["seq_name"]
    nk = spec["nk_col"]
    cols_sql = ", ".join(spec["cols"])
    src_cols_sql = ", ".join(f"s.{c}" for c in spec["cols"])

    # 1. Tutup baris aktif bila ada perubahan atribut atau di-delete di sumber
    changed = dw_conn.execute(
        f"""
        SELECT d.{nk}, d.version, s.source_updated_at, s.is_deleted
        FROM {dim} d
        JOIN {stg} s ON d.{nk} = s.{nk}
        WHERE d.{sk_col} > 0
          AND d.is_current = TRUE
          AND (d.record_hash <> s.record_hash OR s.is_deleted = TRUE)
        """
    ).fetchall()

    updated_versions = 0
    for nk_val, prev_ver, src_upd, is_del in changed:
        dw_conn.execute(
            f"""
            UPDATE {dim}
            SET effective_to = ?, is_current = FALSE
            WHERE {nk} = ? AND is_current = TRUE
            """,
            [src_upd, nk_val],
        )
        if not is_del:
            dw_conn.execute(
                f"""
                INSERT INTO {dim}
                ({sk_col}, {nk}, {cols_sql}, effective_from, effective_to, is_current, version, record_hash)
                SELECT
                    nextval('{seq}'), s.{nk}, {src_cols_sql},
                    s.source_updated_at, TIMESTAMPTZ '9999-12-30 23:59:59+00',
                    TRUE, ?, s.record_hash
                FROM {stg} s
                WHERE s.{nk} = ?
                """,
                [prev_ver + 1, nk_val],
            )
            updated_versions += 1

    # 2. Sisipkan NK baru yang belum pernah ada di DW (effective_from = 2010-01-01 agar historis 10 tahun masuk v1)
    new_cnt = dw_conn.execute(
        f"""
        SELECT COUNT(*)
        FROM {stg} s
        LEFT JOIN {dim} d ON s.{nk} = d.{nk}
        WHERE d.{nk} IS NULL AND s.is_deleted = FALSE
        """
    ).fetchone()[0]

    if new_cnt > 0:
        dw_conn.execute(
            f"""
            INSERT INTO {dim}
            ({sk_col}, {nk}, {cols_sql}, effective_from, effective_to, is_current, version, record_hash)
            SELECT
                nextval('{seq}'), s.{nk}, {src_cols_sql},
                TIMESTAMPTZ '2010-01-01 00:00:00+00',
                TIMESTAMPTZ '9999-12-30 23:59:59+00',
                TRUE, 1, s.record_hash
            FROM {stg} s
            LEFT JOIN {dim} d ON s.{nk} = d.{nk}
            WHERE d.{nk} IS NULL AND s.is_deleted = FALSE
            """
        )

    return {"inserted": int(new_cnt), "new_versions": int(updated_versions)}


def _apply_scd6_product(dw_conn: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Menerapkan SCD Tipe 6 (Hybrid Type 1 + 2 + 3) pada dw.dim_product (melacak kategori & berat_kg)."""
    changed = dw_conn.execute(
        """
        SELECT
            d.product_id_nk, d.version,
            d.historical_nama_kategori, d.historical_berat_kg,
            s.kode_kategori, s.nama_kategori, s.berat_kg,
            s.source_updated_at, s.is_deleted
        FROM dw.dim_product d
        JOIN stg.dim_product_src s ON d.product_id_nk = s.product_id_nk
        WHERE d.product_sk > 0
          AND d.is_current = TRUE
          AND (d.record_hash <> s.record_hash OR s.is_deleted = TRUE)
        """
    ).fetchall()

    new_versions = 0
    for nk_val, prev_ver, old_kat, old_berat, cur_kode_kat, cur_nama_kat, cur_berat, src_upd, is_del in changed:
        # Tutup versi lama (Type 2)
        dw_conn.execute(
            """
            UPDATE dw.dim_product
            SET effective_to = ?, is_current = FALSE
            WHERE product_id_nk = ? AND is_current = TRUE
            """,
            [src_upd, nk_val],
        )
        if not is_del:
            # Sisipkan versi baru dengan historical_* = baru dan previous_* = lama (Type 2 + 3)
            dw_conn.execute(
                """
                INSERT INTO dw.dim_product (
                    product_sk, product_id_nk, sku, nama_produk, satuan_standar, berat_kg,
                    current_kode_kategori, current_nama_kategori, current_berat_kg,
                    historical_kode_kategori, historical_nama_kategori, historical_berat_kg,
                    previous_nama_kategori, previous_berat_kg,
                    status_aktif, effective_from, effective_to, is_current, version, record_hash
                )
                SELECT
                    nextval('dw.seq_product_sk'), s.product_id_nk, s.sku, s.nama_produk, s.satuan_standar, s.berat_kg,
                    s.kode_kategori, s.nama_kategori, s.berat_kg,
                    s.kode_kategori, s.nama_kategori, s.berat_kg,
                    ?, ?,
                    s.status_aktif, s.source_updated_at, TIMESTAMPTZ '9999-12-30 23:59:59+00',
                    TRUE, ?, s.record_hash
                FROM stg.dim_product_src s
                WHERE s.product_id_nk = ?
                """,
                [old_kat, old_berat, prev_ver + 1, nk_val],
            )
            # Update current_* pada SEMUA versi SKU tersebut (Type 1)
            dw_conn.execute(
                """
                UPDATE dw.dim_product
                SET current_kode_kategori = ?,
                    current_nama_kategori = ?,
                    current_berat_kg = ?
                WHERE product_id_nk = ?
                """,
                [cur_kode_kat, cur_nama_kat, cur_berat, nk_val],
            )
            new_versions += 1

    # Produk baru
    new_cnt = dw_conn.execute(
        """
        SELECT COUNT(*)
        FROM stg.dim_product_src s
        LEFT JOIN dw.dim_product d ON s.product_id_nk = d.product_id_nk
        WHERE d.product_id_nk IS NULL AND s.is_deleted = FALSE
        """
    ).fetchone()[0]

    if new_cnt > 0:
        dw_conn.execute(
            """
            INSERT INTO dw.dim_product (
                product_sk, product_id_nk, sku, nama_produk, satuan_standar, berat_kg,
                current_kode_kategori, current_nama_kategori, current_berat_kg,
                historical_kode_kategori, historical_nama_kategori, historical_berat_kg,
                previous_nama_kategori, previous_berat_kg,
                status_aktif, effective_from, effective_to, is_current, version, record_hash
            )
            SELECT
                nextval('dw.seq_product_sk'), s.product_id_nk, s.sku, s.nama_produk, s.satuan_standar, s.berat_kg,
                s.kode_kategori, s.nama_kategori, s.berat_kg,
                s.kode_kategori, s.nama_kategori, s.berat_kg,
                NULL, NULL,
                s.status_aktif,
                TIMESTAMPTZ '2010-01-01 00:00:00+00',
                TIMESTAMPTZ '9999-12-30 23:59:59+00',
                TRUE, 1, s.record_hash
            FROM stg.dim_product_src s
            LEFT JOIN dw.dim_product d ON s.product_id_nk = d.product_id_nk
            WHERE d.product_id_nk IS NULL AND s.is_deleted = FALSE
            """
        )

    return {"inserted": int(new_cnt), "new_versions": int(new_versions)}


def _load_facts_as_of(dw_conn: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Transform akhir di DW: memuat 5 fact table via As-Of Join terhadap dimensi SCD, fallback -1."""
    loaded_at = datetime.now(tz=timezone.utc)
    fact_counts: dict[str, int] = {}

    # Hapus fact yang sudah di-soft-delete atau tertolak di clean lake
    for trx_type in TRANSACTION_TYPES:
        dw_conn.execute(
            f"""
            DELETE FROM dw.fact_{trx_type}
            WHERE source_detail_pk NOT IN (SELECT source_detail_pk FROM stg.fact_{trx_type}_src)
            """
        )
    dw_conn.execute(
        """
        DELETE FROM dw.fact_contract
        WHERE source_contract_pk NOT IN (SELECT source_contract_pk FROM stg.fact_contract_src)
        """
    )
    dw_conn.execute(
        """
        DELETE FROM dw.fact_inspection
        WHERE source_inspection_pk NOT IN (SELECT source_inspection_pk FROM stg.fact_inspection_src)
        """
    )

    # 1. fact_inbound
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_inbound
        SELECT
            f.source_detail_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(l.location_sk, -1),
            COALESCE(p.product_sk, -1),
            COALESCE(sup.supplier_sk, -1),
            COALESCE(e.employee_sk, -1),
            f.no_dokumen, f.line_no, f.no_surat_jalan, f.no_plat_pengirim,
            f.status_dokumen, f.kondisi_barang, f.satuan, f.trx_timestamp,
            f.qty_diterima, f.berat_total_kg,
            f._batch_id, ?
        FROM stg.fact_inbound_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_location l ON l.kode_lokasi = f.kode_lokasi AND l.location_sk > 0
            AND f.trx_timestamp >= l.effective_from AND f.trx_timestamp < l.effective_to
        LEFT JOIN dw.dim_product p ON p.sku = f.sku AND p.product_sk > 0
            AND f.trx_timestamp >= p.effective_from AND f.trx_timestamp < p.effective_to
        LEFT JOIN dw.dim_supplier sup ON sup.kode_supplier = f.kode_supplier AND sup.supplier_sk > 0
            AND f.trx_timestamp >= sup.effective_from AND f.trx_timestamp < sup.effective_to
        LEFT JOIN dw.dim_employee e ON e.kode_karyawan = f.kode_karyawan AND e.employee_sk > 0
            AND f.trx_timestamp >= e.effective_from AND f.trx_timestamp < e.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_detail_pk ORDER BY p.version DESC, w.version DESC) = 1
        """,
        [loaded_at],
    )

    # 2. fact_stock_opname
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_stock_opname
        SELECT
            f.source_detail_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(l.location_sk, -1),
            COALESCE(p.product_sk, -1),
            COALESCE(e.employee_sk, -1),
            f.no_dokumen, f.line_no, f.status_opname, f.satuan, f.keterangan_selisih,
            f.trx_timestamp, f.qty_sistem, f.qty_fisik, f.qty_selisih, f.berat_selisih_kg,
            f._batch_id, ?
        FROM stg.fact_stock_opname_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_location l ON l.kode_lokasi = f.kode_lokasi AND l.location_sk > 0
            AND f.trx_timestamp >= l.effective_from AND f.trx_timestamp < l.effective_to
        LEFT JOIN dw.dim_product p ON p.sku = f.sku AND p.product_sk > 0
            AND f.trx_timestamp >= p.effective_from AND f.trx_timestamp < p.effective_to
        LEFT JOIN dw.dim_employee e ON e.kode_karyawan = f.kode_karyawan AND e.employee_sk > 0
            AND f.trx_timestamp >= e.effective_from AND f.trx_timestamp < e.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_detail_pk ORDER BY p.version DESC, w.version DESC) = 1
        """,
        [loaded_at],
    )

    # 3. fact_booking
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_booking
        SELECT
            f.source_detail_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(ed.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(l.location_sk, -1),
            COALESCE(p.product_sk, -1),
            COALESCE(c.customer_sk, -1),
            COALESCE(e.employee_sk, -1),
            f.no_dokumen, f.line_no, f.status_booking, f.prioritas, f.satuan,
            f.trx_timestamp, f.qty_booking, f.berat_booking_kg,
            f._batch_id, ?
        FROM stg.fact_booking_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_date ed ON ed.date_sk = f.expired_date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_location l ON l.kode_lokasi = f.kode_lokasi AND l.location_sk > 0
            AND f.trx_timestamp >= l.effective_from AND f.trx_timestamp < l.effective_to
        LEFT JOIN dw.dim_product p ON p.sku = f.sku AND p.product_sk > 0
            AND f.trx_timestamp >= p.effective_from AND f.trx_timestamp < p.effective_to
        LEFT JOIN dw.dim_customer c ON c.kode_customer = f.kode_customer AND c.customer_sk > 0
            AND f.trx_timestamp >= c.effective_from AND f.trx_timestamp < c.effective_to
        LEFT JOIN dw.dim_employee e ON e.kode_karyawan = f.kode_karyawan AND e.employee_sk > 0
            AND f.trx_timestamp >= e.effective_from AND f.trx_timestamp < e.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_detail_pk ORDER BY p.version DESC, c.version DESC) = 1
        """,
        [loaded_at],
    )

    # 4. fact_sorting
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_sorting
        SELECT
            f.source_detail_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(l.location_sk, -1),
            COALESCE(p.product_sk, -1),
            COALESCE(e.employee_sk, -1),
            COALESCE(v.vehicle_sk, -1),
            f.no_dokumen, f.line_no, f.no_booking_ref, f.no_koli,
            f.zona_staging, f.status_sorting, f.hasil_qc, f.satuan,
            f.trx_timestamp, f.qty_sorted, f.berat_total_kg,
            f._batch_id, ?
        FROM stg.fact_sorting_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_location l ON l.kode_lokasi = f.kode_lokasi AND l.location_sk > 0
            AND f.trx_timestamp >= l.effective_from AND f.trx_timestamp < l.effective_to
        LEFT JOIN dw.dim_product p ON p.sku = f.sku AND p.product_sk > 0
            AND f.trx_timestamp >= p.effective_from AND f.trx_timestamp < p.effective_to
        LEFT JOIN dw.dim_employee e ON e.kode_karyawan = f.kode_karyawan AND e.employee_sk > 0
            AND f.trx_timestamp >= e.effective_from AND f.trx_timestamp < e.effective_to
        LEFT JOIN dw.dim_vehicle v ON v.kode_kendaraan = f.kode_kendaraan AND v.vehicle_sk > 0
            AND f.trx_timestamp >= v.effective_from AND f.trx_timestamp < v.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_detail_pk ORDER BY p.version DESC, w.version DESC) = 1
        """,
        [loaded_at],
    )

    # 5. fact_shipment
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_shipment
        SELECT
            f.source_detail_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(ed.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(l.location_sk, -1),
            COALESCE(p.product_sk, -1),
            COALESCE(c.customer_sk, -1),
            COALESCE(v.vehicle_sk, -1),
            COALESCE(dr.driver_sk, -1),
            COALESCE(e.employee_sk, -1),
            f.no_dokumen, f.line_no, f.status_shipment, f.satuan,
            f.trx_timestamp, f.qty_kirim, f.berat_kg, f.ongkos_kirim_alokasi,
            f._batch_id, ?
        FROM stg.fact_shipment_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_date ed ON ed.date_sk = f.estimasi_date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_location l ON l.kode_lokasi = f.kode_lokasi AND l.location_sk > 0
            AND f.trx_timestamp >= l.effective_from AND f.trx_timestamp < l.effective_to
        LEFT JOIN dw.dim_product p ON p.sku = f.sku AND p.product_sk > 0
            AND f.trx_timestamp >= p.effective_from AND f.trx_timestamp < p.effective_to
        LEFT JOIN dw.dim_customer c ON c.kode_customer = f.kode_customer AND c.customer_sk > 0
            AND f.trx_timestamp >= c.effective_from AND f.trx_timestamp < c.effective_to
        LEFT JOIN dw.dim_vehicle v ON v.kode_kendaraan = f.kode_kendaraan AND v.vehicle_sk > 0
            AND f.trx_timestamp >= v.effective_from AND f.trx_timestamp < v.effective_to
        LEFT JOIN dw.dim_driver dr ON dr.kode_driver = f.kode_driver AND dr.driver_sk > 0
            AND f.trx_timestamp >= dr.effective_from AND f.trx_timestamp < dr.effective_to
        LEFT JOIN dw.dim_employee e ON e.kode_karyawan = f.kode_karyawan AND e.employee_sk > 0
            AND f.trx_timestamp >= e.effective_from AND f.trx_timestamp < e.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_detail_pk ORDER BY p.version DESC, c.version DESC) = 1
        """,
        [loaded_at],
    )

    # 6. fact_contract (Kontrak Penyimpanan)
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_contract
        SELECT
            f.source_contract_pk,
            COALESCE(sd.date_sk, -1),
            COALESCE(ed.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            COALESCE(c.customer_sk, -1),
            f.no_kontrak, f.status_kontrak, f.catatan,
            f.trx_timestamp, f.kapasitas_unit, f.durasi_bulan, f.tarif_bulanan, f.total_nilai_kontrak,
            f._batch_id, ?
        FROM stg.fact_contract_src f
        LEFT JOIN dw.dim_date sd ON sd.date_sk = f.start_date_sk
        LEFT JOIN dw.dim_date ed ON ed.date_sk = f.end_date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        LEFT JOIN dw.dim_customer c ON c.kode_customer = f.kode_customer AND c.customer_sk > 0
            AND f.trx_timestamp >= c.effective_from AND f.trx_timestamp < c.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_contract_pk ORDER BY c.version DESC, w.version DESC) = 1
        """,
        [loaded_at],
    )

    # 7. fact_inspection (Pemeriksaan Barang per Transaksi)
    dw_conn.execute(
        """
        INSERT OR REPLACE INTO dw.fact_inspection
        SELECT
            f.source_inspection_pk, f.source_header_pk,
            COALESCE(dd.date_sk, -1),
            COALESCE(w.warehouse_sk, -1),
            f.trx_type, f.no_dokumen, f.hasil, f.hasil_otomatis, f.diperiksa_oleh, f.catatan,
            f.trx_timestamp, f.jumlah_item_diperiksa, f.jumlah_item_tidak_sesuai, f.is_sesuai,
            f._batch_id, ?
        FROM stg.fact_inspection_src f
        LEFT JOIN dw.dim_date dd ON dd.date_sk = f.date_sk
        LEFT JOIN dw.dim_warehouse w ON w.kode_warehouse = f.kode_warehouse AND w.warehouse_sk > 0
            AND f.trx_timestamp >= w.effective_from AND f.trx_timestamp < w.effective_to
        QUALIFY ROW_NUMBER() OVER (PARTITION BY f.source_inspection_pk ORDER BY w.version DESC) = 1
        """,
        [loaded_at],
    )

    for trx_type in TRANSACTION_TYPES:
        fact_counts[trx_type] = dw_conn.execute(f"SELECT COUNT(*) FROM dw.fact_{trx_type}").fetchone()[0]
    fact_counts["contract"] = dw_conn.execute("SELECT COUNT(*) FROM dw.fact_contract").fetchone()[0]
    fact_counts["inspection"] = dw_conn.execute("SELECT COUNT(*) FROM dw.fact_inspection").fetchone()[0]

    return fact_counts


def run_dw_etlt(
    batch_id: str,
    settings: Settings | None = None,
    dw_conn: duckdb.DuckDBPyConnection | None = None,
    lake_path_override: str | None = None,
) -> dict[str, Any]:
    """Menjalankan siklus penuh ETLT dari Data Lake (clean.*) ke Data Warehouse Star Schema."""
    cfg = settings or get_settings()
    own_conn = dw_conn is None
    if own_conn:
        dw_conn = get_dw_connection(cfg)

    lake_path = lake_path_override or str(cfg.duckdb_lake_path)

    try:
        escaped_path = lake_path.replace("'", "''")
        dw_conn.execute(f"ATTACH '{escaped_path}' AS lake_db (READ_ONLY)")
        try:
            dw_conn.execute("BEGIN TRANSACTION")
            try:
                _stage_from_lake_to_dw(dw_conn, batch_id)

                scd_stats: dict[str, Any] = {}
                for spec in SCD2_SPECS:
                    scd_stats[spec["dim_table"]] = _apply_scd2(dw_conn, spec)
                scd_stats["dw.dim_product"] = _apply_scd6_product(dw_conn)

                fact_counts = _load_facts_as_of(dw_conn)
                dw_conn.execute("COMMIT")
            except Exception:
                dw_conn.execute("ROLLBACK")
                raise
        finally:
            dw_conn.execute("DETACH lake_db")

        return {
            "batch_id": batch_id,
            "scd_stats": scd_stats,
            "fact_counts": fact_counts,
            "total_fact_rows": sum(fact_counts.values()),
        }
    finally:
        if own_conn and dw_conn is not None:
            dw_conn.close()
