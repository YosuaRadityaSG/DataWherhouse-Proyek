"""Layanan Report Data Warehouse (HANYA membaca dari DuckDB DW Star Schema)."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import HTTPException

from etl.config import get_settings
from etl.db_init import TRANSACTION_TYPES, dw_session, init_dw_schema

# Konfigurasi query report per jenis transaksi (seluruhnya membaca dw.fact_* & dw.dim_*)
REPORT_SPECS: dict[str, dict[str, Any]] = {
    "inbound": {
        "title": "Laporan Barang Masuk (Inbound / Titipan Masuk)",
        "select": """
            SELECT
                f.source_detail_pk, f.no_dokumen, f.line_no,
                d.full_date AS tanggal, w.kode_warehouse, w.nama_warehouse,
                l.kode_lokasi, p.sku, p.nama_produk,
                p.historical_nama_kategori AS kategori_saat_trx,
                p.current_nama_kategori AS kategori_terkini,
                sup.kode_supplier, sup.nama_supplier, sup.kota AS kota_supplier,
                e.nama_karyawan AS petugas,
                f.status_dokumen AS status, f.kondisi_barang, f.satuan,
                f.qty_diterima AS qty, f.berat_total_kg AS berat_total_kg
            FROM dw.fact_inbound f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_location l ON f.location_sk = l.location_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
            JOIN dw.dim_supplier sup ON f.supplier_sk = sup.supplier_sk
            JOIN dw.dim_employee e ON f.employee_sk = e.employee_sk
        """,
        "status_col": "f.status_dokumen",
        "kpi_sql": """
            SELECT
                COUNT(DISTINCT f.no_dokumen) AS total_dokumen,
                COUNT(*) AS total_item,
                COALESCE(SUM(f.qty_diterima), 0) AS total_qty,
                COALESCE(SUM(f.berat_total_kg), 0) AS total_nilai
            FROM dw.fact_inbound f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
        "metric_expr": "f.berat_total_kg",
        "qty_expr": "f.qty_diterima",
        "from_join": """
            FROM dw.fact_inbound f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
    },
    "booking": {
        "title": "Laporan Booking Penitipan Barang di Warehouse",
        "select": """
            SELECT
                f.source_detail_pk, f.no_dokumen, f.line_no,
                d.full_date AS tanggal, ed.full_date AS tanggal_expired,
                w.kode_warehouse, w.nama_warehouse,
                l.kode_lokasi, p.sku, p.nama_produk,
                p.historical_berat_kg AS berat_satuan_saat_trx,
                p.current_berat_kg AS berat_satuan_terkini,
                c.kode_customer, c.nama_customer, c.tier_customer,
                e.nama_karyawan AS admin_gudang,
                f.status_booking AS status, f.prioritas, f.satuan,
                f.qty_booking AS qty, f.berat_booking_kg
            FROM dw.fact_booking f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_date ed ON f.expired_date_sk = ed.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_location l ON f.location_sk = l.location_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
            JOIN dw.dim_customer c ON f.customer_sk = c.customer_sk
            JOIN dw.dim_employee e ON f.employee_sk = e.employee_sk
        """,
        "status_col": "f.status_booking",
        "kpi_sql": """
            SELECT
                COUNT(DISTINCT f.no_dokumen) AS total_dokumen,
                COUNT(*) AS total_item,
                COALESCE(SUM(f.qty_booking), 0) AS total_qty,
                COALESCE(SUM(f.berat_booking_kg), 0) AS total_nilai
            FROM dw.fact_booking f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
        "metric_expr": "f.berat_booking_kg",
        "qty_expr": "f.qty_booking",
        "from_join": """
            FROM dw.fact_booking f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
    },
    "shipment": {
        "title": "Laporan Pengangkutan (Shipment / Transport)",
        "select": """
            SELECT
                f.source_detail_pk, f.no_dokumen, f.line_no,
                d.full_date AS tanggal, ed.full_date AS estimasi_tiba,
                w.kode_warehouse, w.nama_warehouse,
                l.kode_lokasi, p.sku, p.nama_produk,
                c.kode_customer, c.nama_customer, c.tier_customer,
                v.kode_kendaraan, v.no_plat, v.jenis_truk,
                dr.kode_driver, dr.nama_driver,
                e.nama_karyawan AS dispatcher,
                f.status_shipment AS status, f.satuan,
                f.qty_kirim AS qty, f.berat_kg, f.ongkos_kirim_alokasi
            FROM dw.fact_shipment f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_date ed ON f.estimasi_date_sk = ed.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_location l ON f.location_sk = l.location_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
            JOIN dw.dim_customer c ON f.customer_sk = c.customer_sk
            JOIN dw.dim_vehicle v ON f.vehicle_sk = v.vehicle_sk
            JOIN dw.dim_driver dr ON f.driver_sk = dr.driver_sk
            JOIN dw.dim_employee e ON f.employee_sk = e.employee_sk
        """,
        "status_col": "f.status_shipment",
        "kpi_sql": """
            SELECT
                COUNT(DISTINCT f.no_dokumen) AS total_dokumen,
                COUNT(*) AS total_item,
                COALESCE(SUM(f.qty_kirim), 0) AS total_qty,
                COALESCE(SUM(f.berat_kg), 0) AS total_nilai
            FROM dw.fact_shipment f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
        "metric_expr": "f.berat_kg",
        "qty_expr": "f.qty_kirim",
        "from_join": """
            FROM dw.fact_shipment f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_product p ON f.product_sk = p.product_sk
        """,
    },
    "contract": {
        "title": "Laporan Kontrak Jasa Penyimpanan Gudang (DW)",
        "has_product": False,
        "select": """
            SELECT
                f.source_contract_pk, f.no_kontrak AS no_dokumen,
                d.full_date AS tanggal, ed.full_date AS tanggal_selesai,
                w.kode_warehouse, w.nama_warehouse,
                c.kode_customer, c.nama_customer, c.tier_customer,
                f.status_kontrak AS status,
                f.kapasitas_unit, f.durasi_bulan,
                f.tarif_bulanan, f.total_nilai_kontrak, f.catatan
            FROM dw.fact_contract f
            JOIN dw.dim_date d ON f.start_date_sk = d.date_sk
            JOIN dw.dim_date ed ON f.end_date_sk = ed.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_customer c ON f.customer_sk = c.customer_sk
        """,
        "status_col": "f.status_kontrak",
        "search_clause": "(f.no_kontrak ILIKE ? OR c.nama_customer ILIKE ?)",
        "order_by": "d.full_date DESC, f.no_kontrak DESC",
        "kpi_sql": """
            SELECT
                COUNT(DISTINCT f.no_kontrak) AS total_dokumen,
                COUNT(*) AS total_item,
                COALESCE(SUM(f.kapasitas_unit), 0) AS total_qty,
                COALESCE(SUM(f.total_nilai_kontrak), 0) AS total_nilai
            FROM dw.fact_contract f
            JOIN dw.dim_date d ON f.start_date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_customer c ON f.customer_sk = c.customer_sk
        """,
        "metric_expr": "f.total_nilai_kontrak",
        "qty_expr": "f.kapasitas_unit",
        "from_join": """
            FROM dw.fact_contract f
            JOIN dw.dim_date d ON f.start_date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
            JOIN dw.dim_customer c ON f.customer_sk = c.customer_sk
        """,
        "top_group_cols": ("c.kode_customer", "c.nama_customer"),
    },
    "inspection": {
        "title": "Laporan Pemeriksaan & Verifikasi Barang (DW)",
        "has_product": False,
        "select": """
            SELECT
                f.source_inspection_pk, f.no_dokumen,
                d.full_date AS tanggal,
                w.kode_warehouse, w.nama_warehouse,
                f.trx_type, f.hasil AS status, f.hasil_otomatis,
                f.diperiksa_oleh,
                f.jumlah_item_diperiksa, f.jumlah_item_tidak_sesuai,
                f.catatan
            FROM dw.fact_inspection f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
        """,
        "status_col": "f.hasil",
        "search_clause": "(f.no_dokumen ILIKE ? OR f.diperiksa_oleh ILIKE ?)",
        "order_by": "d.full_date DESC, f.trx_timestamp DESC, f.no_dokumen DESC",
        "kpi_sql": """
            SELECT
                COUNT(DISTINCT f.no_dokumen) AS total_dokumen,
                COUNT(*) AS total_item,
                COALESCE(SUM(f.jumlah_item_diperiksa), 0) AS total_qty,
                COALESCE(SUM(f.is_sesuai), 0) AS total_nilai
            FROM dw.fact_inspection f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
        """,
        "metric_expr": "f.is_sesuai",
        "qty_expr": "f.jumlah_item_diperiksa",
        "from_join": """
            FROM dw.fact_inspection f
            JOIN dw.dim_date d ON f.date_sk = d.date_sk
            JOIN dw.dim_warehouse w ON f.warehouse_sk = w.warehouse_sk
        """,
        "top_group_cols": ("UPPER(f.trx_type)", "f.hasil"),
    },
}


def _build_where(
    spec: dict[str, Any],
    start_date: str | None,
    end_date: str | None,
    kode_warehouse: str | None,
    sku: str | None,
    status: str | None,
    search: str | None,
) -> tuple[str, list[Any]]:
    clauses = ["d.date_sk > 0"]
    params: list[Any] = []
    if start_date:
        clauses.append("d.full_date >= CAST(? AS DATE)")
        params.append(start_date)
    if end_date:
        clauses.append("d.full_date <= CAST(? AS DATE)")
        params.append(end_date)
    if kode_warehouse:
        clauses.append("w.kode_warehouse = ?")
        params.append(kode_warehouse.strip().upper())
    if sku and spec.get("has_product", True):
        clauses.append("p.sku = ?")
        params.append(sku.strip().upper())
    if status:
        clauses.append(f"{spec['status_col']} = ?")
        params.append(status.strip().upper())
    if search:
        search_clause = spec.get("search_clause", "(f.no_dokumen ILIKE ? OR p.nama_produk ILIKE ?)")
        clauses.append(search_clause)
        like_q = f"%{search.strip()}%"
        params.extend([like_q, like_q])
    return " WHERE " + " AND ".join(clauses), params


def get_report_filters() -> dict[str, Any]:
    """Mengambil daftar filter dimensi HANYA dari DuckDB DW."""
    cfg = get_settings()
    init_dw_schema(cfg)
    with dw_session(cfg) as dc:
        whs = dc.execute(
            """
            SELECT DISTINCT kode_warehouse, nama_warehouse, kota
            FROM dw.dim_warehouse
            WHERE warehouse_sk > 0 AND is_current = TRUE
            ORDER BY kode_warehouse
            """
        ).fetchall()
        prods = dc.execute(
            """
            SELECT DISTINCT sku, nama_produk, current_nama_kategori, current_berat_kg
            FROM dw.dim_product
            WHERE product_sk > 0 AND is_current = TRUE
            ORDER BY sku
            """
        ).fetchall()
    return {
        "warehouses": [{"kode_warehouse": r[0], "nama_warehouse": r[1], "kota": r[2]} for r in whs],
        "products": [
            {
                "sku": r[0],
                "nama_produk": r[1],
                "kategori": r[2],
                "current_berat_kg": float(r[3]),
            }
            for r in prods
        ],
    }


def get_dw_overview() -> dict[str, Any]:
    """Ringkasan seluruh Star Schema & demonstrasi riwayat SCD 2/6 dari DuckDB DW."""
    cfg = get_settings()
    init_dw_schema(cfg)
    with dw_session(cfg) as dc:
        fact_totals = {}
        for t in TRANSACTION_TYPES:
            fact_totals[t] = dc.execute(f"SELECT COUNT(*) FROM dw.fact_{t}").fetchone()[0]
        fact_totals["contract"] = dc.execute("SELECT COUNT(*) FROM dw.fact_contract").fetchone()[0]
        fact_totals["inspection"] = dc.execute("SELECT COUNT(*) FROM dw.fact_inspection").fetchone()[0]

        scd6_history_rel = dc.execute(
            """
            SELECT
                product_sk, sku, nama_produk,
                current_nama_kategori, current_berat_kg,
                historical_nama_kategori, historical_berat_kg,
                previous_nama_kategori, previous_berat_kg,
                strftime(timezone('UTC', effective_from), '%Y-%m-%dT%H:%M:%SZ') AS effective_from,
                strftime(timezone('UTC', effective_to), '%Y-%m-%dT%H:%M:%SZ') AS effective_to,
                is_current, version
            FROM dw.dim_product
            WHERE sku IN (
                SELECT sku FROM dw.dim_product WHERE product_sk > 0 GROUP BY sku HAVING COUNT(*) > 1
            )
            ORDER BY sku, version
            LIMIT 50
            """
        )
        scd6_cols = [d[0] for d in scd6_history_rel.description]
        scd6_history = [dict(zip(scd6_cols, r)) for r in scd6_history_rel.fetchall()]

        scd2_counts = {}
        for dim, nk in [
            ("dim_supplier", "kode_supplier"),
            ("dim_customer", "kode_customer"),
            ("dim_location", "kode_lokasi"),
            ("dim_employee", "kode_karyawan"),
        ]:
            rel = dc.execute(
                f"""
                SELECT {nk} AS kode, COUNT(*) AS versions
                FROM dw.{dim}
                WHERE {nk} <> 'UNKNOWN'
                GROUP BY {nk}
                HAVING COUNT(*) > 1
                ORDER BY versions DESC, kode
                LIMIT 20
                """
            )
            scd2_counts[dim] = [{"kode": r[0], "versions": r[1]} for r in rel.fetchall()]

    return {
        "fact_totals": fact_totals,
        "scd6_product_versions": scd6_history,
        "scd2_multi_version_entities": scd2_counts,
    }


def query_transaction_report(
    trx_type: str,
    start_date: str | None = None,
    end_date: str | None = None,
    kode_warehouse: str | None = None,
    sku: str | None = None,
    status: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Query report detail, KPI, dan agregasi grafik HANYA dari DuckDB DW."""
    if trx_type not in REPORT_SPECS:
        raise HTTPException(status_code=404, detail=f"Jenis report tidak dikenal: {trx_type}")

    spec = REPORT_SPECS[trx_type]
    where_sql, params = _build_where(spec, start_date, end_date, kode_warehouse, sku, status, search)
    cfg = get_settings()
    init_dw_schema(cfg)

    with dw_session(cfg) as dc:
        kpi_row = dc.execute(spec["kpi_sql"] + where_sql, params).fetchone()
        kpi = {
            "total_dokumen": int(kpi_row[0]),
            "total_item": int(kpi_row[1]),
            "total_qty": float(kpi_row[2]),
            "total_nilai": float(kpi_row[3]),
        }

        # Grafik 1: Tren per Tahun (atau per Bulan jika rentang <= 1 tahun)
        trend_rel = dc.execute(
            f"""
            SELECT
                strftime(d.full_date, '%Y-%m') AS periode,
                COUNT(*) AS jumlah_item,
                COALESCE(SUM({spec['qty_expr']}), 0) AS total_qty,
                COALESCE(SUM({spec['metric_expr']}), 0) AS total_nilai
            {spec['from_join']}
            {where_sql}
            GROUP BY 1
            ORDER BY 1 ASC
            LIMIT 120
            """,
            params,
        )
        trend_series = [
            {
                "periode": r[0],
                "jumlah_item": int(r[1]),
                "total_qty": float(r[2]),
                "total_nilai": float(r[3]),
            }
            for r in trend_rel.fetchall()
        ]

        # Grafik 2: Breakdown per Warehouse
        wh_rel = dc.execute(
            f"""
            SELECT
                w.kode_warehouse,
                w.nama_warehouse,
                COUNT(*) AS jumlah_item,
                COALESCE(SUM({spec['qty_expr']}), 0) AS total_qty,
                COALESCE(SUM({spec['metric_expr']}), 0) AS total_nilai
            {spec['from_join']}
            {where_sql}
            GROUP BY 1, 2
            ORDER BY total_nilai DESC
            """,
            params,
        )
        by_warehouse = [
            {
                "kode_warehouse": r[0],
                "nama_warehouse": r[1],
                "jumlah_item": int(r[2]),
                "total_qty": float(r[3]),
                "total_nilai": float(r[4]),
            }
            for r in wh_rel.fetchall()
        ]

        # Grafik 3: Top 8 Produk (atau Customer/Jenis Transaksi untuk report operasional)
        grp_code_col, grp_name_col = spec.get("top_group_cols", ("p.sku", "p.nama_produk"))
        prod_rel = dc.execute(
            f"""
            SELECT
                {grp_code_col} AS kode,
                {grp_name_col} AS nama,
                COALESCE(SUM({spec['qty_expr']}), 0) AS total_qty,
                COALESCE(SUM({spec['metric_expr']}), 0) AS total_nilai
            {spec['from_join']}
            {where_sql}
            GROUP BY 1, 2
            ORDER BY total_nilai DESC
            LIMIT 8
            """,
            params,
        )
        top_products = [
            {
                "sku": r[0],
                "nama_produk": r[1],
                "total_qty": float(r[2]),
                "total_nilai": float(r[3]),
            }
            for r in prod_rel.fetchall()
        ]

        # Tabel detail terpaginasi
        order_by = spec.get("order_by", "d.full_date DESC, f.no_dokumen DESC, f.line_no ASC")
        rows_rel = dc.execute(
            f"{spec['select']} {where_sql} ORDER BY {order_by} LIMIT ? OFFSET ?",
            params + [limit, offset],
        )
        cols = [d[0] for d in rows_rel.description]
        rows = [dict(zip(cols, r)) for r in rows_rel.fetchall()]

    return {
        "trx_type": trx_type,
        "title": spec["title"],
        "kpi": kpi,
        "trend_series": trend_series,
        "by_warehouse": by_warehouse,
        "top_products": top_products,
        "columns": cols,
        "rows": rows,
        "total_rows": kpi["total_item"],
    }


def export_report_csv(
    trx_type: str,
    start_date: str | None = None,
    end_date: str | None = None,
    kode_warehouse: str | None = None,
    sku: str | None = None,
    status: str | None = None,
    search: str | None = None,
) -> str:
    """Export seluruh hasil report terfilter ke format CSV HANYA dari DuckDB DW."""
    if trx_type not in REPORT_SPECS:
        raise HTTPException(status_code=404, detail=f"Jenis report tidak dikenal: {trx_type}")

    spec = REPORT_SPECS[trx_type]
    where_sql, params = _build_where(spec, start_date, end_date, kode_warehouse, sku, status, search)
    cfg = get_settings()

    with dw_session(cfg) as dc:
        order_by = spec.get("order_by", "d.full_date DESC, f.no_dokumen DESC, f.line_no ASC")
        rel = dc.execute(
            f"{spec['select']} {where_sql} ORDER BY {order_by}",
            params,
        )
        cols = [d[0] for d in rel.description]
        data = rel.fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for row in data:
        writer.writerow(row)
    return buf.getvalue()


# =============================================================================
# FACT TABLE EXPLORER (Raw Star Schema Fact Tables di DuckDB DW)
# =============================================================================

FACT_TABLE_SPECS: dict[str, dict[str, Any]] = {
    "fact_inbound": {
        "table": "dw.fact_inbound",
        "label": "Fact Inbound (Barang Masuk)",
        "report_key": "inbound",
        "grain": "1 baris per item detail dokumen barang masuk",
        "pk": "source_detail_pk",
        "surrogate_keys": {
            "date_sk": "dw.dim_date",
            "warehouse_sk": "dw.dim_warehouse",
            "location_sk": "dw.dim_location",
            "product_sk": "dw.dim_product",
            "supplier_sk": "dw.dim_supplier",
            "employee_sk": "dw.dim_employee",
        },
        "measures": ["qty_diterima", "berat_total_kg"],
        "search_cols": ["no_dokumen", "source_detail_pk", "no_surat_jalan", "status_dokumen", "_batch_id"],
        "order_by": "trx_timestamp DESC, no_dokumen DESC, line_no ASC",
    },
    "fact_booking": {
        "table": "dw.fact_booking",
        "label": "Fact Booking (Hak Milik & Reservasi)",
        "report_key": "booking",
        "grain": "1 baris per item detail dokumen booking penitipan barang",
        "pk": "source_detail_pk",
        "surrogate_keys": {
            "date_sk": "dw.dim_date",
            "expired_date_sk": "dw.dim_date",
            "warehouse_sk": "dw.dim_warehouse",
            "location_sk": "dw.dim_location",
            "product_sk": "dw.dim_product",
            "customer_sk": "dw.dim_customer",
            "employee_sk": "dw.dim_employee",
        },
        "measures": ["qty_booking", "berat_booking_kg"],
        "search_cols": ["no_dokumen", "source_detail_pk", "status_booking", "prioritas", "_batch_id"],
        "order_by": "trx_timestamp DESC, no_dokumen DESC, line_no ASC",
    },
    "fact_shipment": {
        "table": "dw.fact_shipment",
        "label": "Fact Shipment (Pengangkutan / Kirim)",
        "report_key": "shipment",
        "grain": "1 baris per item detail dokumen pengiriman barang",
        "pk": "source_detail_pk",
        "surrogate_keys": {
            "date_sk": "dw.dim_date",
            "estimasi_date_sk": "dw.dim_date",
            "warehouse_sk": "dw.dim_warehouse",
            "location_sk": "dw.dim_location",
            "product_sk": "dw.dim_product",
            "customer_sk": "dw.dim_customer",
            "vehicle_sk": "dw.dim_vehicle",
            "driver_sk": "dw.dim_driver",
            "employee_sk": "dw.dim_employee",
        },
        "measures": ["qty_kirim", "berat_kg", "ongkos_kirim_alokasi"],
        "search_cols": ["no_dokumen", "source_detail_pk", "status_shipment", "_batch_id"],
        "order_by": "trx_timestamp DESC, no_dokumen DESC, line_no ASC",
    },
    "fact_contract": {
        "table": "dw.fact_contract",
        "label": "Fact Kontrak Sewa Gudang",
        "report_key": "contract",
        "grain": "1 baris per dokumen kontrak penyimpanan gudang",
        "pk": "source_contract_pk",
        "surrogate_keys": {
            "start_date_sk": "dw.dim_date",
            "end_date_sk": "dw.dim_date",
            "warehouse_sk": "dw.dim_warehouse",
            "customer_sk": "dw.dim_customer",
        },
        "measures": ["kapasitas_unit", "durasi_bulan", "tarif_bulanan", "total_nilai_kontrak"],
        "search_cols": ["no_kontrak", "source_contract_pk", "status_kontrak", "_batch_id"],
        "order_by": "trx_timestamp DESC, no_kontrak DESC",
    },
    "fact_inspection": {
        "table": "dw.fact_inspection",
        "label": "Fact Pemeriksaan Barang",
        "report_key": "inspection",
        "grain": "1 baris per pemeriksaan / verifikasi dokumen transaksi",
        "pk": "source_inspection_pk",
        "surrogate_keys": {
            "date_sk": "dw.dim_date",
            "warehouse_sk": "dw.dim_warehouse",
        },
        "measures": ["jumlah_item_diperiksa", "jumlah_item_tidak_sesuai", "is_sesuai"],
        "search_cols": ["no_dokumen", "source_inspection_pk", "trx_type", "hasil", "diperiksa_oleh", "_batch_id"],
        "order_by": "trx_timestamp DESC, no_dokumen DESC",
    },
}


def _classify_fact_column(col_name: str, spec: dict[str, Any]) -> tuple[str, str | None]:
    if col_name == spec["pk"]:
        return "PK", None
    if col_name in spec["surrogate_keys"]:
        return "FK Surrogate Key", spec["surrogate_keys"][col_name]
    if col_name in spec["measures"]:
        return "Measure", None
    if col_name.startswith("_"):
        return "Audit ETL", None
    return "Degenerate Dim", None


def _build_fact_search(spec: dict[str, Any], search: str | None) -> tuple[str, list[Any]]:
    if not search or not search.strip():
        return "", []
    like_q = f"%{search.strip()}%"
    clauses = [f"CAST({col} AS VARCHAR) ILIKE ?" for col in spec["search_cols"]]
    return " WHERE (" + " OR ".join(clauses) + ")", [like_q] * len(clauses)


def _fetch_fact_summaries(dc: Any) -> list[dict[str, Any]]:
    items = []
    for fact_name, spec in FACT_TABLE_SPECS.items():
        cnt = int(dc.execute(f"SELECT COUNT(*) FROM {spec['table']}").fetchone()[0])
        items.append(
            {
                "fact_name": fact_name,
                "table": spec["table"],
                "label": spec["label"],
                "report_key": spec["report_key"],
                "grain": spec["grain"],
                "pk": spec["pk"],
                "row_count": cnt,
                "surrogate_key_count": len(spec["surrogate_keys"]),
                "measure_count": len(spec["measures"]),
                "surrogate_keys": spec["surrogate_keys"],
                "measures": spec["measures"],
            }
        )
    return items


def list_fact_tables() -> dict[str, Any]:
    """Daftar seluruh Fact Tables aktif pada Star Schema DuckDB DW."""
    cfg = get_settings()
    init_dw_schema(cfg)
    with dw_session(cfg) as dc:
        tables = _fetch_fact_summaries(dc)
    return {"tables": tables}


def query_fact_table(
    fact_name: str,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Membaca baris mentah dan skema sebuah Fact Table HANYA dari DuckDB DW."""
    if fact_name not in FACT_TABLE_SPECS:
        raise HTTPException(status_code=404, detail=f"Fact table tidak dikenal: {fact_name}")

    spec = FACT_TABLE_SPECS[fact_name]
    where_sql, params = _build_fact_search(spec, search)
    cfg = get_settings()
    init_dw_schema(cfg)

    with dw_session(cfg) as dc:
        tables = _fetch_fact_summaries(dc)
        total_all_rows = next((t["row_count"] for t in tables if t["fact_name"] == fact_name), 0)
        total_rows = int(
            dc.execute(f"SELECT COUNT(*) FROM {spec['table']}{where_sql}", params).fetchone()[0]
        )

        desc_rows = dc.execute(f"DESCRIBE {spec['table']}").fetchall()
        schema = []
        for r in desc_rows:
            col_name, col_type = r[0], r[1]
            role, ref = _classify_fact_column(col_name, spec)
            schema.append(
                {
                    "name": col_name,
                    "type": col_type,
                    "role": role,
                    "ref": ref,
                }
            )

        rows_rel = dc.execute(
            f"SELECT * FROM {spec['table']}{where_sql} ORDER BY {spec['order_by']} LIMIT ? OFFSET ?",
            params + [limit, offset],
        )
        cols = [d[0] for d in rows_rel.description]
        rows = [dict(zip(cols, r)) for r in rows_rel.fetchall()]

    return {
        "fact_name": fact_name,
        "table": spec["table"],
        "label": spec["label"],
        "report_key": spec["report_key"],
        "grain": spec["grain"],
        "pk": spec["pk"],
        "surrogate_keys": spec["surrogate_keys"],
        "measures": spec["measures"],
        "tables": tables,
        "schema": schema,
        "columns": cols,
        "rows": rows,
        "total_rows": total_rows,
        "total_all_rows": total_all_rows,
    }


def export_fact_table_csv(
    fact_name: str,
    search: str | None = None,
) -> str:
    """Export seluruh baris Fact Table terfilter ke format CSV HANYA dari DuckDB DW."""
    if fact_name not in FACT_TABLE_SPECS:
        raise HTTPException(status_code=404, detail=f"Fact table tidak dikenal: {fact_name}")

    spec = FACT_TABLE_SPECS[fact_name]
    where_sql, params = _build_fact_search(spec, search)
    cfg = get_settings()
    init_dw_schema(cfg)

    with dw_session(cfg) as dc:
        rel = dc.execute(
            f"SELECT * FROM {spec['table']}{where_sql} ORDER BY {spec['order_by']}",
            params,
        )
        cols = [d[0] for d in rel.description]
        data = rel.fetchall()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for row in data:
        writer.writerow(row)
    return buf.getvalue()
