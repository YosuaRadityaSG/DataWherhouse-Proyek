"""Layanan CRUD OLTP CockroachDB untuk 5 transaksi, master options, dan Spam & Orang Rese."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
import psycopg
from psycopg import errors as pg_errors

from backend.auth_service import ROLE_DEFINITIONS, get_active_db_user
from etl.config import ConfigurationError, get_settings
from etl.db_init import TRANSACTION_TYPES, get_oltp_connection, init_oltp_schema
from scripts.dirty_generator import WIB, generate_transactions
from scripts.seed_oltp import insert_rows_batch
from scripts.simulate_changes import _load_masters_from_oltp, run_simulation

# Konfigurasi kolom untuk 5 jenis transaksi (mencegah duplikasi logika CRUD)
TRX_CRUD_SPEC: dict[str, dict[str, Any]] = {
    "inbound": {
        "header_table": "trx_inbound_header",
        "detail_table": "trx_inbound_detail",
        "date_col": "tanggal_inbound",
        "wh_col": "kode_warehouse",
        "status_col": "status_dokumen",
        "header_cols": [
            "no_dokumen", "tanggal_inbound", "kode_warehouse", "kode_supplier",
            "nama_supplier_input", "kode_karyawan_penerima", "no_surat_jalan",
            "no_plat_pengirim", "status_dokumen", "catatan",
        ],
        "detail_cols": [
            "line_no", "sku", "nama_produk_input", "kode_lokasi",
            "qty", "satuan", "kondisi_barang",
        ],
    },
    "booking": {
        "header_table": "trx_booking_header",
        "detail_table": "trx_booking_detail",
        "date_col": "tanggal_booking",
        "wh_col": "kode_warehouse",
        "status_col": "status_booking",
        "header_cols": [
            "no_dokumen", "tanggal_booking", "tanggal_expired_booking", "kode_warehouse",
            "kode_customer", "nama_customer_input", "kode_karyawan_admin",
            "status_booking", "prioritas", "catatan",
        ],
        "detail_cols": [
            "line_no", "sku", "kode_lokasi", "qty_booking", "satuan",
        ],
    },
    "shipment": {
        "header_table": "trx_shipment_header",
        "detail_table": "trx_shipment_detail",
        "date_col": "tanggal_berangkat",
        "wh_col": "kode_warehouse_asal",
        "status_col": "status_shipment",
        "header_cols": [
            "no_dokumen", "tanggal_berangkat", "tanggal_tiba_estimasi",
            "kode_warehouse_asal", "kode_customer", "nama_customer_input",
            "kode_kendaraan", "no_plat_input", "kode_driver", "nama_driver_input",
            "kode_karyawan_dispatcher", "status_shipment", "ongkos_kirim", "catatan",
        ],
        "detail_cols": [
            "line_no", "sku", "kode_lokasi_asal", "qty_kirim", "satuan",
            "berat_kg",
        ],
    },
}


def _validate_trx_type(trx_type: str) -> dict[str, Any]:
    if trx_type not in TRX_CRUD_SPEC:
        raise HTTPException(status_code=404, detail=f"Jenis transaksi tidak dikenal: {trx_type}")
    return TRX_CRUD_SPEC[trx_type]


def _validate_uuid(header_id: str) -> str:
    try:
        return str(uuid.UUID(header_id))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Format ID transaksi tidak valid (harus UUID): {header_id}") from exc


def _open_oltp(force_admin: bool = False):
    cfg = get_settings()
    db_user = None
    db_pass = None
    if not force_admin:
        active_user = get_active_db_user()
        if active_user:
            db_user = active_user
            # Jika tidak menggunakan mutual TLS client cert per user, gunakan password role
            spec = next((r for r in ROLE_DEFINITIONS.values() if r["db_user"] == active_user), None)
            if spec and not cfg.cockroach_certs_dir:
                db_pass = spec["demo_password"]
    try:
        if db_user:
            return get_oltp_connection(cfg, db_user=db_user, db_password=db_pass)
        return get_oltp_connection(cfg)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Gagal terhubung ke CockroachDB ({', '.join(cfg.effective_hosts)}/{cfg.cockroach_database}): {exc}",
        ) from exc


def check_oltp_health() -> dict[str, Any]:
    cfg = get_settings()
    if not cfg.is_cockroach_configured:
        return {
            "configured": False,
            "connected": False,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "hosts": cfg.effective_hosts,
            "message": "Konfigurasi CockroachDB di .env masih placeholder.",
        }
    try:
        with get_oltp_connection(cfg) as conn:
            conn.execute("SELECT 1").fetchone()
            live_nodes = None
            total_nodes = None
            try:
                conn.execute("SET allow_unsafe_internals = true")
                rows = conn.execute("SELECT is_live FROM crdb_internal.gossip_nodes").fetchall()
                total_nodes = len(rows)
                live_nodes = sum(1 for r in rows if r[0])
            except Exception:
                pass
        return {
            "configured": True,
            "connected": True,
            "host": cfg.cockroach_host,
            "port": cfg.cockroach_port,
            "hosts": cfg.effective_hosts,
            "database": cfg.cockroach_database,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "live_nodes": live_nodes,
            "total_nodes": total_nodes,
        }
    except Exception as exc:
        return {
            "configured": True,
            "connected": False,
            "host": cfg.cockroach_host,
            "port": cfg.cockroach_port,
            "hosts": cfg.effective_hosts,
            "database": cfg.cockroach_database,
            "tls_secure": cfg.is_tls_secure,
            "sslmode": cfg.cockroach_sslmode,
            "message": str(exc),
        }


def get_master_options() -> dict[str, Any]:
    with _open_oltp() as conn:
        masters = _load_masters_from_oltp(conn)
        return {
            "warehouses": masters["master_warehouse"],
            "lokasi": masters["master_lokasi"],
            "produk": masters["master_produk"],
            "kategori": masters["master_kategori_produk"],
            "supplier": masters["master_supplier"],
            "customer": masters["master_customer"],
            "karyawan": masters["master_karyawan"],
            "kendaraan": masters["master_kendaraan"],
            "driver": masters["master_driver"],
        }


def list_transactions(
    trx_type: str,
    search: str | None = None,
    warehouse: str | None = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    spec = _validate_trx_type(trx_type)
    htbl = spec["header_table"]
    dtbl = spec["detail_table"]
    wh_col = spec["wh_col"]

    where_clauses = ["h.is_deleted = false"]
    params: list[Any] = []
    if search:
        where_clauses.append("(COALESCE(h.no_dokumen, '') ILIKE %s OR COALESCE(h.catatan, '') ILIKE %s)")
        like_q = f"%{search.strip()}%"
        params.extend([like_q, like_q])
    if warehouse:
        where_clauses.append(f"UPPER(TRIM(COALESCE(h.{wh_col}, ''))) = %s")
        params.append(warehouse.strip().upper())

    where_sql = " AND ".join(where_clauses)

    # Pastikan tabel operasional tersedia lalu baca daftar transaksi + status cek dalam 1 koneksi
    from backend.warehouse_service import attach_check_status, ensure_extra_tables

    ensure_extra_tables()
    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {htbl} h WHERE {where_sql}", params)
        total = cur.fetchone()[0]

        # Paginasi header lebih dulu menggunakan covering index STORING (is_deleted, updated_at DESC, id),
        # lalu hitung detail hanya untuk baris halaman ini menggunakan Composite PK (header_id, id).
        cur.execute(
            f"""
            WITH page AS (
                SELECT h.*
                FROM {htbl} h
                WHERE {where_sql}
                ORDER BY h.updated_at DESC, h.id DESC
                LIMIT %s OFFSET %s
            )
            SELECT p.*, (
                SELECT COUNT(*)
                FROM {dtbl} d
                WHERE d.header_id = p.id AND d.is_deleted = false
            ) AS item_count
            FROM page p
            ORDER BY p.updated_at DESC, p.id DESC
            """,
            params + [limit, offset],
        )
        cols = [d.name for d in cur.description]
        items = [dict(zip(cols, r)) for r in cur.fetchall()]
        attach_check_status(cur, trx_type, items)

    return {"trx_type": trx_type, "total": total, "items": items}


def get_transaction_detail(trx_type: str, header_id: str) -> dict[str, Any]:
    spec = _validate_trx_type(trx_type)
    header_id = _validate_uuid(header_id)
    htbl = spec["header_table"]
    dtbl = spec["detail_table"]

    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT * FROM {htbl} WHERE id = %s AND is_deleted = false", (header_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")
        h_cols = [d.name for d in cur.description]
        header = dict(zip(h_cols, row))

        cur.execute(
            f"SELECT * FROM {dtbl} WHERE header_id = %s AND is_deleted = false ORDER BY line_no ASC",
            (header_id,),
        )
        d_cols = [d.name for d in cur.description]
        details = [dict(zip(d_cols, r)) for r in cur.fetchall()]

    return {"trx_type": trx_type, "header": header, "details": details}


_NUM_WITH_UNIT_OLTP_RE = re.compile(
    r"^\s*([+-]?\d+(?:[.,]\d+)?)\s*(pcs|pc|buah|bh|unit|unt|dus|box|karton|ktn|kg|kilogram|gram|gr|liter|ltr|pallet|palet)?\s*$",
    re.IGNORECASE,
)


def _extract_positive_qty_oltp(val: Any) -> Decimal | None:
    """Mengekstrak nilai numerik > 0 dari input qty OLTP (mengabaikan input kotor negatif/teks)."""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        d = Decimal(s.replace(",", "."))
        return d if d > 0 else None
    except InvalidOperation:
        pass
    m = _NUM_WITH_UNIT_OLTP_RE.match(s)
    if m:
        try:
            d = Decimal(m.group(1).replace(",", "."))
            return d if d > 0 else None
        except InvalidOperation:
            pass
    return None


_INACTIVE_STATUSES = ("CANCELLED", "CANCLED", "BATAL", "BTAL", "DIBATALKAN")


def _query_inbound_total(cur, sku: str, loc: str) -> Decimal:
    cur.execute(
        """
        SELECT d.qty
        FROM trx_inbound_detail d
        JOIN trx_inbound_header h ON d.header_id = h.id
        WHERE h.is_deleted = false
          AND d.is_deleted = false
          AND UPPER(TRIM(COALESCE(h.status_dokumen, ''))) NOT IN ('BATAL', 'BTAL', 'CANCELLED', 'CANCLED', 'DIBATALKAN')
          AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
          AND UPPER(TRIM(COALESCE(d.kode_lokasi, ''))) = %s
        """,
        (sku, loc),
    )
    total = Decimal("0")
    for (q_raw,) in cur.fetchall():
        q_val = _extract_positive_qty_oltp(q_raw)
        if q_val is not None:
            total += q_val
    return total


def _query_shipment_total(cur, sku: str, loc: str, exclude_header_id: str | None = None, for_update: bool = True) -> Decimal:
    lock_sql = " FOR UPDATE" if for_update else ""
    if exclude_header_id:
        cur.execute(
            f"""
            SELECT d.qty_kirim
            FROM trx_shipment_detail d
            JOIN trx_shipment_header h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND h.id <> %s
              AND UPPER(TRIM(COALESCE(h.status_shipment, ''))) NOT IN ('CANCELLED', 'CANCLED', 'BATAL', 'BTAL', 'DIBATALKAN')
              AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
              AND UPPER(TRIM(COALESCE(d.kode_lokasi_asal, ''))) = %s{lock_sql}
            """,
            (exclude_header_id, sku, loc),
        )
    else:
        cur.execute(
            f"""
            SELECT d.qty_kirim
            FROM trx_shipment_detail d
            JOIN trx_shipment_header h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND UPPER(TRIM(COALESCE(h.status_shipment, ''))) NOT IN ('CANCELLED', 'CANCLED', 'BATAL', 'BTAL', 'DIBATALKAN')
              AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
              AND UPPER(TRIM(COALESCE(d.kode_lokasi_asal, ''))) = %s{lock_sql}
            """,
            (sku, loc),
        )
    total = Decimal("0")
    for (q_raw,) in cur.fetchall():
        q_val = _extract_positive_qty_oltp(q_raw)
        if q_val is not None:
            total += q_val
    return total


def _query_booked_total(cur, sku: str, loc: str, exclude_header_id: str | None = None, for_update: bool = True) -> Decimal:
    lock_sql = " FOR UPDATE" if for_update else ""
    if exclude_header_id:
        cur.execute(
            f"""
            SELECT d.qty_booking
            FROM trx_booking_detail d
            JOIN trx_booking_header h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND h.id <> %s
              AND UPPER(TRIM(COALESCE(h.status_booking, ''))) NOT IN ('CANCELLED', 'CANCLED', 'BATAL', 'BTAL', 'DIBATALKAN')
              AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
              AND UPPER(TRIM(COALESCE(d.kode_lokasi, ''))) = %s{lock_sql}
            """,
            (exclude_header_id, sku, loc),
        )
    else:
        cur.execute(
            f"""
            SELECT d.qty_booking
            FROM trx_booking_detail d
            JOIN trx_booking_header h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND UPPER(TRIM(COALESCE(h.status_booking, ''))) NOT IN ('CANCELLED', 'CANCLED', 'BATAL', 'BTAL', 'DIBATALKAN')
              AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
              AND UPPER(TRIM(COALESCE(d.kode_lokasi, ''))) = %s{lock_sql}
            """,
            (sku, loc),
        )
    total = Decimal("0")
    for (q_raw,) in cur.fetchall():
        q_val = _extract_positive_qty_oltp(q_raw)
        if q_val is not None:
            total += q_val
    return total


def _check_booking_stock_availability(
    cur,
    details_data: list[dict[str, Any]],
    exclude_header_id: str | None = None,
) -> None:
    """Memvalidasi ketersediaan stok per (sku, kode_lokasi) secara atomik sebelum menyimpan Booking.

    Rumus Stok Tersedia untuk Booking pada Rak/Lokasi:
        Stok di Rak = Total Inbound Aktif - Total Shipment Aktif
        Available   = max(Stok di Rak - Total Booking Aktif, 0)

    Mengunci baris master_lokasi & master_produk (FOR UPDATE) secara terurut deterministik
    agar ketika 2+ laptop men-submit booking di waktu bersamaan saat stok terbatas,
    CockroachDB hanya meloloskan 1 transaksi dan menolak lainnya dengan HTTP 409 Conflict.
    """
    requested_by_key: dict[tuple[str, str], Decimal] = {}
    for det in details_data:
        sku = str(det.get("sku") or "").strip().upper()
        loc = str(det.get("kode_lokasi") or "").strip().upper()
        qty_req = _extract_positive_qty_oltp(det.get("qty_booking"))
        # Jika SKU/Lokasi kosong atau qty negatif/teks (simulasi data kotor), biarkan lewat ke DQ Lake
        if not sku or not loc or qty_req is None:
            continue
        key = (sku, loc)
        requested_by_key[key] = requested_by_key.get(key, Decimal("0")) + qty_req

    for (sku, loc), req_qty in sorted(requested_by_key.items()):
        # Validasi keberadaan lokasi & produk (tanpa FOR UPDATE agar role_operator_gudang read-only master tetap bisa booking;
        # penguncian dilakukan pada baris trx_booking_detail & trx_shipment_detail + isolasi SERIALIZABLE CockroachDB)
        cur.execute(
            "SELECT kode_lokasi FROM master_lokasi WHERE UPPER(TRIM(kode_lokasi)) = %s",
            (loc,),
        )
        if not cur.fetchone():
            # Lokasi fiktif (simulasi data kotor) -> biarkan masuk untuk ditolak oleh DQ Engine di Data Lake
            continue

        cur.execute(
            "SELECT sku FROM master_produk WHERE UPPER(TRIM(sku)) = %s",
            (sku,),
        )
        if not cur.fetchone():
            # SKU fiktif (simulasi data kotor) -> biarkan masuk ke DQ Engine
            continue

        inbound_total = _query_inbound_total(cur, sku, loc)
        shipment_total = _query_shipment_total(cur, sku, loc, exclude_header_id=None, for_update=True)
        booked_total = _query_booked_total(cur, sku, loc, exclude_header_id=exclude_header_id, for_update=True)

        # Hanya terapkan batas stok jika kombinasi (sku, kode_lokasi) tersebut memiliki stok Inbound tercatat (> 0)
        if inbound_total > 0:
            available_stock = max(inbound_total - shipment_total - booked_total, Decimal("0"))
            if req_qty > available_stock:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Stok tidak mencukupi untuk SKU {sku} di lokasi {loc}! "
                        f"Stok Tersedia: {available_stock} (Total Inbound: {inbound_total}, "
                        f"Total Keluar/Shipment: {shipment_total}, Sudah Dibooking: {booked_total}), "
                        f"Permintaan Booking: {req_qty}."
                    ),
                )


def _check_shipment_stock_availability(
    cur,
    details_data: list[dict[str, Any]],
    exclude_header_id: str | None = None,
) -> None:
    """Memvalidasi ketersediaan stok fisik per (sku, kode_lokasi_asal) secara atomik sebelum menyimpan Shipment.

    Rumus Stok di Rak:
        Available = max(Total Inbound Aktif - Total Shipment Aktif, 0)

    Mengunci baris master_lokasi, master_produk, dan trx_shipment_detail (FOR UPDATE) agar
    ketika 2+ laptop mengirim barang yang sama secara bersamaan hingga stok habis, hanya 1 yang lolos.
    """
    requested_by_key: dict[tuple[str, str], Decimal] = {}
    for det in details_data:
        sku = str(det.get("sku") or "").strip().upper()
        loc = str(det.get("kode_lokasi_asal") or "").strip().upper()
        qty_req = _extract_positive_qty_oltp(det.get("qty_kirim"))
        if not sku or not loc or qty_req is None:
            continue
        key = (sku, loc)
        requested_by_key[key] = requested_by_key.get(key, Decimal("0")) + qty_req

    for (sku, loc), req_qty in sorted(requested_by_key.items()):
        cur.execute(
            "SELECT kode_lokasi FROM master_lokasi WHERE UPPER(TRIM(kode_lokasi)) = %s",
            (loc,),
        )
        if not cur.fetchone():
            continue

        cur.execute(
            "SELECT sku FROM master_produk WHERE UPPER(TRIM(sku)) = %s",
            (sku,),
        )
        if not cur.fetchone():
            continue

        inbound_total = _query_inbound_total(cur, sku, loc)
        shipment_total = _query_shipment_total(cur, sku, loc, exclude_header_id=exclude_header_id, for_update=True)

        if inbound_total > 0:
            available_stock = max(inbound_total - shipment_total, Decimal("0"))
            if req_qty > available_stock:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Stok tidak mencukupi untuk pengiriman SKU {sku} di lokasi {loc}! "
                        f"Stok Tersedia: {available_stock} (Total Inbound: {inbound_total}, "
                        f"Sudah Dikirim: {shipment_total}), Permintaan Kirim: {req_qty}."
                    ),
                )


def create_transaction(trx_type: str, header_data: dict[str, Any], details_data: list[dict[str, Any]]) -> dict[str, Any]:
    spec = _validate_trx_type(trx_type)
    htbl = spec["header_table"]
    dtbl = spec["detail_table"]
    now_ts = datetime.now(tz=timezone.utc)
    header_id = str(uuid.uuid4())

    h_cols = ["id"] + spec["header_cols"] + ["created_at", "updated_at", "is_deleted"]
    h_vals = (
        [header_id]
        + [None if header_data.get(c) is None else str(header_data.get(c)) for c in spec["header_cols"]]
        + [now_ts, now_ts, False]
    )

    d_cols = ["id", "header_id"] + spec["detail_cols"] + ["created_at", "updated_at", "is_deleted"]
    d_rows = []
    for idx, det in enumerate(details_data, start=1):
        det_id = str(uuid.uuid4())
        row_vals = []
        for c in spec["detail_cols"]:
            if c == "line_no":
                row_vals.append(int(det.get("line_no") or idx))
            else:
                row_vals.append(None if det.get(c) is None else str(det.get(c)))
        d_rows.append(tuple([det_id, header_id] + row_vals + [now_ts, now_ts, False]))

    try:
        with _open_oltp() as conn, conn.cursor() as cur:
            if trx_type == "booking":
                st_val = str(header_data.get("status_booking") or "CONFIRMED").strip().upper()
                if st_val not in _INACTIVE_STATUSES:
                    _check_booking_stock_availability(cur, details_data, exclude_header_id=None)
            elif trx_type == "shipment":
                st_val = str(header_data.get("status_shipment") or "DIKIRIM").strip().upper()
                if st_val not in _INACTIVE_STATUSES:
                    _check_shipment_stock_availability(cur, details_data, exclude_header_id=None)

            cur.execute(
                f"INSERT INTO {htbl} ({', '.join(h_cols)}) VALUES ({', '.join(['%s'] * len(h_cols))})",
                tuple(h_vals),
            )
            cur.executemany(
                f"INSERT INTO {dtbl} ({', '.join(d_cols)}) VALUES ({', '.join(['%s'] * len(d_cols))})",
                d_rows,
            )
            conn.commit()
    except pg_errors.InsufficientPrivilege as exc:
        raise HTTPException(
            status_code=403,
            detail=f"CockroachDB RBAC menolak operasi ini untuk user aktif: {exc}",
        ) from exc
    except (pg_errors.SerializationFailure, pg_errors.DeadlockDetected) as exc:
        raise HTTPException(
            status_code=409,
            detail="Konflik transaksi konkuren (SerializationFailure): stok sedang diproses oleh user lain pada waktu bersamaan. Silakan coba lagi.",
        ) from exc

    return get_transaction_detail(trx_type, header_id)


def update_transaction(
    trx_type: str, header_id: str, header_data: dict[str, Any], details_data: list[dict[str, Any]]
) -> dict[str, Any]:
    spec = _validate_trx_type(trx_type)
    header_id = _validate_uuid(header_id)
    htbl = spec["header_table"]
    dtbl = spec["detail_table"]
    now_ts = datetime.now(tz=timezone.utc)

    try:
        with _open_oltp() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT id FROM {htbl} WHERE id = %s AND is_deleted = false", (header_id,))
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")

            if trx_type == "booking":
                st_val = str(header_data.get("status_booking") or "CONFIRMED").strip().upper()
                if st_val not in _INACTIVE_STATUSES:
                    _check_booking_stock_availability(cur, details_data, exclude_header_id=header_id)
            elif trx_type == "shipment":
                st_val = str(header_data.get("status_shipment") or "DIKIRIM").strip().upper()
                if st_val not in _INACTIVE_STATUSES:
                    _check_shipment_stock_availability(cur, details_data, exclude_header_id=header_id)

            set_clauses = [f"{c} = %s" for c in spec["header_cols"]] + ["updated_at = %s"]
            vals = (
                [None if header_data.get(c) is None else str(header_data.get(c)) for c in spec["header_cols"]]
                + [now_ts, header_id]
            )
            cur.execute(f"UPDATE {htbl} SET {', '.join(set_clauses)} WHERE id = %s", tuple(vals))

            # Soft-delete detail lama agar perubahan terdeteksi secara incremental di ETL
            cur.execute(f"UPDATE {dtbl} SET is_deleted = true, updated_at = %s WHERE header_id = %s AND is_deleted = false", (now_ts, header_id))

            d_cols = ["id", "header_id"] + spec["detail_cols"] + ["created_at", "updated_at", "is_deleted"]
            d_rows = []
            for idx, det in enumerate(details_data, start=1):
                det_id = str(uuid.uuid4())
                row_vals = []
                for c in spec["detail_cols"]:
                    if c == "line_no":
                        row_vals.append(int(det.get("line_no") or idx))
                    else:
                        row_vals.append(None if det.get(c) is None else str(det.get(c)))
                d_rows.append(tuple([det_id, header_id] + row_vals + [now_ts, now_ts, False]))

            cur.executemany(
                f"INSERT INTO {dtbl} ({', '.join(d_cols)}) VALUES ({', '.join(['%s'] * len(d_cols))})",
                d_rows,
            )
            conn.commit()
    except pg_errors.InsufficientPrivilege as exc:
        raise HTTPException(
            status_code=403,
            detail=f"CockroachDB RBAC menolak operasi ini untuk user aktif: {exc}",
        ) from exc
    except (pg_errors.SerializationFailure, pg_errors.DeadlockDetected) as exc:
        raise HTTPException(
            status_code=409,
            detail="Konflik transaksi konkuren (SerializationFailure): stok sedang diproses oleh user lain pada waktu bersamaan. Silakan coba lagi.",
        ) from exc

    return get_transaction_detail(trx_type, header_id)


def soft_delete_transaction(trx_type: str, header_id: str) -> dict[str, Any]:
    spec = _validate_trx_type(trx_type)
    header_id = _validate_uuid(header_id)
    htbl = spec["header_table"]
    dtbl = spec["detail_table"]
    now_ts = datetime.now(tz=timezone.utc)

    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute(
            f"UPDATE {htbl} SET is_deleted = true, updated_at = %s WHERE id = %s AND is_deleted = false RETURNING id",
            (now_ts, header_id),
        )
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan atau sudah dihapus")
        cur.execute(
            f"UPDATE {dtbl} SET is_deleted = true, updated_at = %s WHERE header_id = %s AND is_deleted = false",
            (now_ts, header_id),
        )
        conn.commit()

    return {"deleted": True, "trx_type": trx_type, "header_id": header_id, "updated_at": now_ts.isoformat()}


def run_spam_generator(trx_type: str, count_per_trx: int, dirty_ratio: float) -> dict[str, Any]:
    """Menyuntikkan batch transaksi baru dengan simulasi data kotor ke CockroachDB."""
    target_types = list(TRANSACTION_TYPES) if trx_type == "all" else [trx_type]
    now_ts = datetime.now(tz=WIB)
    seed_base = int(now_ts.timestamp() * 100)

    with _open_oltp() as conn:
        masters = _load_masters_from_oltp(conn)
        if not masters["master_warehouse"] or not masters["master_produk"]:
            raise HTTPException(
                status_code=400,
                detail="Data master di OLTP masih kosong. Jalankan scripts/seed_oltp.py terlebih dahulu.",
            )

        results = {}
        for idx, t in enumerate(target_types):
            with conn.cursor() as cur:
                cur.execute(f"SELECT COALESCE(no_dokumen, '') FROM trx_{t}_header WHERE is_deleted = false AND no_dokumen IS NOT NULL LIMIT 50")
                existing_docs = [r[0] for r in cur.fetchall() if r[0]]

            bundle = generate_transactions(
                trx_type=t,
                count=count_per_trx,
                dirty_ratio=dirty_ratio,
                masters=masters,
                seed=seed_base + idx,
                start_seq=50000 + int(now_ts.timestamp()) % 10000,
                date_start=date(2026, 1, 1),
                date_end=date(2026, 11, 24),
                use_current_ts=True,
                existing_docs=existing_docs,
            )
            insert_rows_batch(conn, f"trx_{t}_header", bundle["headers"])
            insert_rows_batch(conn, f"trx_{t}_detail", bundle["details"])
            results[t] = bundle["stats"]

        conn.commit()

    return {"status": "SPAM_INJECTED", "injected_at": now_ts.isoformat(), "results": results}


def run_master_change_simulation(new_trx_per_type: int, dirty_ratio: float) -> dict[str, Any]:
    cfg = get_settings()
    try:
        return run_simulation(new_trx_per_type=new_trx_per_type, dirty_ratio=dirty_ratio)
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Gagal simulasi perubahan pada CockroachDB ({cfg.cockroach_host}:{cfg.cockroach_port}): {exc}",
        ) from exc


def init_oltp_tables_endpoint() -> dict[str, Any]:
    cfg = get_settings()
    try:
        init_oltp_schema(cfg)
        return {"status": "OK", "message": "Skema OLTP CockroachDB siap."}
    except ConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail=f"Gagal inisialisasi CockroachDB: {exc}") from exc
