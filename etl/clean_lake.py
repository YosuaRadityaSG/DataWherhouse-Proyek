"""Langkah 2 ETL: Pembersihan Data Lake (layer raw -> layer clean + histori dq_rejects, dq_log, dq_dirty_events).

Mendukung:
1. Pembersihan incremental per batch (cepat < 1 detik untuk update di atas >= 1 juta baris).
2. Streaming chunked (50.000 baris/chunk) pada load awal 1 juta+ baris agar hemat RAM.
3. Penyimpanan histori penuh lintas-batch: meta.dq_dirty_events bersifat append-only dan
   meta.dq_rejects menandai baris lama is_resolved = TRUE (tidak pernah di-DELETE).
"""

from __future__ import annotations

import calendar
import json
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import duckdb

from etl.config import Settings, get_settings
from etl.db_init import MASTER_TABLES, OPERATIONAL_TABLES, TRANSACTION_TYPES, bulk_insert_duckdb, get_lake_connection

CLEAN_FLUSH_SIZE = 50000

_WS_RE = re.compile(r"\s+")
_NUM_WITH_UNIT_RE = re.compile(
    r"^\s*([+-]?\d+(?:[.,]\d+)?)\s*(pcs|pc|buah|bh|unit|unt|dus|box|karton|ktn|kg|kilogram|gram|gr|liter|ltr|pallet|palet)?\s*$",
    re.IGNORECASE,
)

MONTH_MAP = {
    "jan": 1, "januari": 1, "feb": 2, "februari": 2, "mar": 3, "maret": 3,
    "apr": 4, "april": 4, "may": 5, "mei": 5, "jun": 6, "juni": 6,
    "jul": 7, "juli": 7, "aug": 8, "agt": 8, "agustus": 8, "sep": 9, "september": 9,
    "oct": 10, "okt": 10, "oktober": 10, "nov": 11, "november": 11, "dec": 12, "des": 12, "desember": 12,
}

SMALL_TITLES = {"pt", "cv", "ud", "pd", "fa"}


def _clean_text(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    if "  " in s or "\t" in s or "\n" in s:
        s = _WS_RE.sub(" ", s)
    return s


def _clean_code(val: Any) -> str | None:
    s = _clean_text(val)
    return s.upper() if s is not None else None


def _clean_name(val: Any) -> str | None:
    s = _clean_text(val)
    if s is None:
        return None

    def _fix_word(m: re.Match[str]) -> str:
        w = m.group(0)
        wl = w.lower()
        if wl in SMALL_TITLES:
            return w.upper()
        if wl == "tbk":
            return "Tbk"
        if w.islower() or w.isupper() or (len(w) > 1 and not w[1:].islower()):
            return w.capitalize()
        return w

    return re.sub(r"[A-Za-z]+", _fix_word, s)


def _clean_plate(val: Any) -> str | None:
    s = _clean_text(val)
    if s is None:
        return None
    return _WS_RE.sub(" ", s.upper().replace("-", " ")).strip()


def _parse_date_flexible(val: Any) -> tuple[date | None, bool]:
    """Mengembalikan (date_obj, was_non_standard_format)."""
    s = _clean_text(val)
    if s is None:
        return None, False

    # Fast-path format standar YYYY-MM-DD (95%+ baris)
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            return date.fromisoformat(s), False
        except ValueError:
            return None, True

    # Format beragam: DD/MM/YYYY, YYYY/MM/DD, YYYY.MM.DD, DD-MM-YYYY
    for fmt in ("%d/%m/%Y", "%Y/%m/%d", "%Y.%m.%d", "%d.%m.%Y", "%d-%m-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date(), True
        except ValueError:
            pass

    # Format dengan nama bulan: DD-Mon-YYYY atau DD Mon YYYY
    m = re.fullmatch(r"(\d{1,2})[-\s]([A-Za-z]+)[-\s](\d{4})", s)
    if m:
        day_i = int(m.group(1))
        mon_s = m.group(2).lower()
        year_i = int(m.group(3))
        if mon_s in MONTH_MAP:
            try:
                return date(year_i, MONTH_MAP[mon_s], day_i), True
            except ValueError:
                return None, True

    return None, True


def _parse_decimal_positive(val: Any, allow_zero: bool = False) -> tuple[Decimal | None, bool, str | None]:
    """Mengembalikan (Decimal_val, was_dirty_fixed, extracted_unit)."""
    s = _clean_text(val)
    if s is None:
        return None, False, None

    # Fast-path integer positif murni (95%+ baris)
    if s.isdigit():
        iv = int(s)
        if iv > 0 or (allow_zero and iv == 0):
            return Decimal(iv).quantize(Decimal("0.01")), False, None
        return None, False, None

    try:
        num = Decimal(s.replace(",", "."))
        if (num > 0) or (allow_zero and num == 0):
            return num.quantize(Decimal("0.01")), False, None
        return None, False, None
    except InvalidOperation:
        pass

    m = _NUM_WITH_UNIT_RE.match(s)
    if m:
        num_str = m.group(1).replace(",", ".")
        unit_raw = m.group(2)
        try:
            num = Decimal(num_str)
            if (num > 0) or (allow_zero and num == 0):
                return num.quantize(Decimal("0.01")), True, unit_raw
        except InvalidOperation:
            pass

    return None, False, None


def _parse_decimal_non_negative(val: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    s = _clean_text(val)
    if s is None:
        return default
    try:
        d = Decimal(s.replace(",", "."))
        return max(Decimal("0.00"), d)
    except InvalidOperation:
        return default


def _add_months(d: date, months: int) -> date:
    month_idx = d.month - 1 + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _billing_months(start: date, end: date) -> int:
    months = 0
    while _add_months(start, months) <= end:
        months += 1
    return max(1, months)


def _parse_timestamp_flexible(val: Any, fallback: datetime | None = None) -> datetime:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    s = _clean_text(val)
    if s:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            d_only, _ = _parse_date_flexible(s)
            if d_only is not None:
                return datetime(d_only.year, d_only.month, d_only.day, 12, 0, 0, tzinfo=timezone.utc)
    if fallback is not None:
        return fallback if fallback.tzinfo else fallback.replace(tzinfo=timezone.utc)
    return datetime.now(tz=timezone.utc)


def _load_typo_mappings(conn: duckdb.DuckDBPyConnection) -> dict[str, dict[str, str]]:
    rows = conn.execute(
        "SELECT domain, lower(trim(dirty_value)), clean_value FROM meta.dq_typo_mapping WHERE is_active = TRUE"
    ).fetchall()
    mapping: dict[str, dict[str, str]] = {}
    for domain, dirty_v, clean_v in rows:
        mapping.setdefault(domain, {})[dirty_v] = clean_v
    return mapping


def _apply_mapping(val: Any, domain_map: dict[str, str], default: str | None = None) -> tuple[str | None, bool]:
    s = _clean_text(val)
    if s is None:
        return default, False
    low = s.lower()
    if low in domain_map:
        mapped = domain_map[low]
        return mapped, (s != mapped)
    up = s.upper()
    return up, (s != up)


def _has_existing_clean_data(lake_conn: duckdb.DuckDBPyConnection) -> bool:
    for tbl in ("master_warehouse", "trx_inbound_header", "trx_booking_header", "trx_shipment_header"):
        if lake_conn.execute(f"SELECT COUNT(*) FROM clean.{tbl}").fetchone()[0] > 0:
            return True
    return False


def clean_lake_layer(
    batch_id: str,
    settings: Settings | None = None,
    lake_conn: duckdb.DuckDBPyConnection | None = None,
    force_reprocess: bool = False,
) -> dict[str, Any]:
    """Menjalankan aturan Data Quality dari raw.* ke clean.* dengan pelestarian histori audit lintas-batch."""
    cfg = settings or get_settings()
    own_conn = lake_conn is None
    if own_conn:
        lake_conn = get_lake_connection(cfg)

    now_ts = datetime.now(tz=timezone.utc)
    dirty_events: list[tuple] = []
    rejects: list[tuple] = []
    dq_rule_counts: dict[tuple[str, str, str, str], int] = {}
    total_rejected_this_run = 0
    total_dirty_fixed_this_run = 0

    def flush_audit_buffers() -> None:
        if rejects:
            bulk_insert_duckdb(lake_conn, "meta.dq_rejects", rejects)
            rejects.clear()
        if dirty_events:
            bulk_insert_duckdb(lake_conn, "meta.dq_dirty_events", dirty_events)
            dirty_events.clear()

    def record_rule(table: str, rule_code: str, category: str, desc: str, inc: int = 1) -> None:
        key = (table, rule_code, category, desc)
        dq_rule_counts[key] = dq_rule_counts.get(key, 0) + inc

    def record_dirty(table: str, pk: str, col: str, rule_code: str, dirty_v: Any, clean_v: Any, flags: list[str]) -> None:
        nonlocal total_dirty_fixed_this_run
        flags.append(f"{col}:{rule_code}")
        dirty_events.append((
            str(uuid.uuid4()), batch_id, table, pk, col, rule_code,
            None if dirty_v is None else str(dirty_v),
            None if clean_v is None else str(clean_v),
            now_ts,
        ))
        total_dirty_fixed_this_run += 1
        if len(dirty_events) >= CLEAN_FLUSH_SIZE:
            bulk_insert_duckdb(lake_conn, "meta.dq_dirty_events", dirty_events)
            dirty_events.clear()

    def record_reject(
        table: str, level: str, pk: str, parent_pk: str | None,
        no_dok: str | None, payload: dict[str, Any], rule_code: str, reason: str,
    ) -> None:
        nonlocal total_rejected_this_run
        rejects.append((
            str(uuid.uuid4()), batch_id, table, level, pk, parent_pk, no_dok,
            json.dumps(payload, default=str), rule_code, reason, now_ts, False,
        ))
        total_rejected_this_run += 1
        record_rule(table, rule_code, "REJECTED", reason, 1)
        if len(rejects) >= CLEAN_FLUSH_SIZE:
            bulk_insert_duckdb(lake_conn, "meta.dq_rejects", rejects)
            rejects.clear()

    try:
        typo_maps = _load_typo_mappings(lake_conn)
        satuan_map = typo_maps.get("SATUAN", {})
        is_incremental = (not force_reprocess) and _has_existing_clean_data(lake_conn)

        def fetch_raw_active(table_name: str, order_by: str = "created_at ASC, _source_pk ASC") -> list[dict[str, Any]]:
            rel = lake_conn.execute(
                f"SELECT * FROM raw.{table_name} WHERE COALESCE(is_deleted, FALSE) = FALSE ORDER BY {order_by}"
            )
            cols = [d[0] for d in rel.description]
            return [dict(zip(cols, r)) for r in rel.fetchall()]

        valid_warehouses: set[str] = set()
        valid_lokasi: set[str] = set()
        valid_kategori: set[str] = set()
        valid_produk: set[str] = set()
        valid_supplier: set[str] = set()
        valid_customer: set[str] = set()

        lake_conn.execute("BEGIN TRANSACTION")
        try:
            # =================================================================
            # 1. BERSIHKAN 9 TABEL MASTER (ringan ~170 baris -> selalu sinkron)
            # =================================================================
            for tbl in MASTER_TABLES:
                lake_conn.execute(f"DELETE FROM clean.{tbl}")
            # Tandai reject master lama is_resolved=TRUE (histori tetap tersimpan!)
            lake_conn.execute(
                "UPDATE meta.dq_rejects SET is_resolved = TRUE WHERE is_resolved = FALSE AND record_level = 'MASTER'"
            )

            if not is_incremental:
                # Full / force_reprocess: bersihkan layer clean transaksi & operasional,
                # dan tandai seluruh reject lama sebagai is_resolved=TRUE (TIDAK DI-DELETE agar histori tetap utuh!)
                for tbl in (
                    [f"trx_{t}_header" for t in TRANSACTION_TYPES]
                    + [f"trx_{t}_detail" for t in TRANSACTION_TYPES]
                    + OPERATIONAL_TABLES
                ):
                    lake_conn.execute(f"DELETE FROM clean.{tbl}")
                lake_conn.execute("UPDATE meta.dq_rejects SET is_resolved = TRUE WHERE is_resolved = FALSE")

            # --- master_warehouse ---
            wh_rows = []
            for r in fetch_raw_active("master_warehouse"):
                kode = _clean_code(r["kode_warehouse"])
                nama = _clean_name(r["nama_warehouse"])
                kota = _clean_name(r["kota"])
                if not kode or not nama:
                    record_reject("master_warehouse", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama warehouse kosong")
                    continue
                valid_warehouses.add(kode)
                wh_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama, kota or "Tidak Diketahui",
                    _clean_text(r["alamat"]) or "-", int(_parse_decimal_non_negative(r["kapasitas_total"], Decimal("1000"))),
                    _clean_code(r["status_aktif"]) or "AKTIF", r["created_at"], r["updated_at"], False,
                ))
            if wh_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_warehouse", wh_rows)

            # --- master_lokasi ---
            loc_rows = []
            for r in fetch_raw_active("master_lokasi"):
                kode = _clean_code(r["kode_lokasi"])
                wh_k = _clean_code(r["kode_warehouse"])
                if not kode or not wh_k or wh_k not in valid_warehouses:
                    record_reject("master_lokasi", "MASTER", r["_source_pk"], None, kode, r, "INVALID_MASTER_REF", "Kode lokasi kosong atau warehouse tidak ditemukan")
                    continue
                valid_lokasi.add(kode)
                loc_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, wh_k,
                    _clean_code(r["zona"]) or "ZONA-A", _clean_code(r["lorong"]) or "L01",
                    _clean_code(r["rak"]) or "R01", _clean_code(r["bin"]) or "B01",
                    int(_parse_decimal_non_negative(r["kapasitas_unit"], Decimal("100"))),
                    _clean_code(r["status_aktif"]) or "AKTIF", r["created_at"], r["updated_at"], False,
                ))
            if loc_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_lokasi", loc_rows)

            # --- master_kategori_produk ---
            kat_rows = []
            for r in fetch_raw_active("master_kategori_produk"):
                kode = _clean_code(r["kode_kategori"])
                nama = _clean_text(r["nama_kategori"])
                if not kode or not nama:
                    record_reject("master_kategori_produk", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama kategori kosong")
                    continue
                valid_kategori.add(kode)
                kat_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama, _clean_text(r["deskripsi"]),
                    r["created_at"], r["updated_at"], False,
                ))
            if kat_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_kategori_produk", kat_rows)

            # --- master_produk ---
            prod_rows = []
            for r in fetch_raw_active("master_produk"):
                sku = _clean_code(r["sku"])
                nama = _clean_text(r["nama_produk"])
                kat = _clean_code(r["kode_kategori"])
                if not sku or not nama or (kat not in valid_kategori):
                    record_reject("master_produk", "MASTER", r["_source_pk"], None, sku, r, "INVALID_MASTER_REF", "SKU kosong atau kategori tidak valid")
                    continue
                satuan, _ = _apply_mapping(r["satuan_standar"], satuan_map, "PCS")
                berat = _parse_decimal_non_negative(r["berat_kg"], Decimal("1.000"))
                valid_produk.add(sku)
                prod_rows.append((
                    r["_source_pk"], batch_id, now_ts, sku, nama, kat, satuan or "PCS",
                    berat, _clean_code(r["status_aktif"]) or "AKTIF",
                    r["created_at"], r["updated_at"], False,
                ))
            if prod_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_produk", prod_rows)

            # --- master_supplier ---
            sup_rows = []
            for r in fetch_raw_active("master_supplier"):
                kode = _clean_code(r["kode_supplier"])
                nama = _clean_name(r["nama_supplier"])
                if not kode or not nama:
                    record_reject("master_supplier", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama supplier kosong")
                    continue
                valid_supplier.add(kode)
                sup_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama,
                    _clean_text(r["alamat"]) or "-", _clean_name(r["kota"]) or "Tidak Diketahui",
                    _clean_text(r["telepon"]), _clean_text(r["email"]),
                    _clean_code(r["kategori_pemasok"]) or "DISTRIBUTOR",
                    r["created_at"], r["updated_at"], False,
                ))
            if sup_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_supplier", sup_rows)

            # --- master_customer ---
            cust_rows = []
            for r in fetch_raw_active("master_customer"):
                kode = _clean_code(r["kode_customer"])
                nama = _clean_name(r["nama_customer"])
                if not kode or not nama:
                    record_reject("master_customer", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama customer kosong")
                    continue
                valid_customer.add(kode)
                cust_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama,
                    _clean_code(r["tier_customer"]) or "REGULER",
                    _clean_text(r["alamat"]) or "-", _clean_name(r["kota"]) or "Tidak Diketahui",
                    _clean_text(r["telepon"]), r["created_at"], r["updated_at"], False,
                ))
            if cust_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_customer", cust_rows)

            # --- master_karyawan ---
            emp_rows = []
            for r in fetch_raw_active("master_karyawan"):
                kode = _clean_code(r["kode_karyawan"])
                nama = _clean_name(r["nama_karyawan"])
                if not kode or not nama:
                    record_reject("master_karyawan", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama karyawan kosong")
                    continue
                emp_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama,
                    _clean_text(r["jabatan"]) or "Staf Gudang",
                    _clean_text(r["departemen"]) or "Operasional",
                    _clean_code(r["kode_warehouse"]) or "UNKNOWN",
                    _clean_code(r["status_aktif"]) or "AKTIF",
                    r["created_at"], r["updated_at"], False,
                ))
            if emp_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_karyawan", emp_rows)

            # --- master_kendaraan ---
            veh_rows = []
            for r in fetch_raw_active("master_kendaraan"):
                kode = _clean_code(r["kode_kendaraan"])
                plat = _clean_plate(r["no_plat"])
                if not kode or not plat:
                    record_reject("master_kendaraan", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode kendaraan atau no plat kosong")
                    continue
                veh_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, plat,
                    _clean_text(r["jenis_truk"]) or "Truk Box",
                    _parse_decimal_non_negative(r["kapasitas_kg"], Decimal("5000.00")),
                    _clean_code(r["status_kendaraan"]) or "TERSEDIA",
                    r["created_at"], r["updated_at"], False,
                ))
            if veh_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_kendaraan", veh_rows)

            # --- master_driver ---
            drv_rows = []
            for r in fetch_raw_active("master_driver"):
                kode = _clean_code(r["kode_driver"])
                nama = _clean_name(r["nama_driver"])
                if not kode or not nama:
                    record_reject("master_driver", "MASTER", r["_source_pk"], None, kode, r, "MISSING_REQUIRED_FIELD", "Kode atau nama driver kosong")
                    continue
                drv_rows.append((
                    r["_source_pk"], batch_id, now_ts, kode, nama,
                    _clean_code(r["no_sim"]) or "-", _clean_text(r["telepon"]),
                    _clean_code(r["status_driver"]) or "AKTIF",
                    r["created_at"], r["updated_at"], False,
                ))
            if drv_rows:
                bulk_insert_duckdb(lake_conn, "clean.master_driver", drv_rows)

            # =================================================================
            # 2. BERSIHKAN TRANSAKSI (INCREMENTAL PER BATCH ATAU STREAMING PENUH)
            # =================================================================
            clean_counts: dict[str, dict[str, int]] = {}
            date_col_map = {
                "inbound": "tanggal_inbound",
                "booking": "tanggal_booking",
                "shipment": "tanggal_berangkat",
            }
            status_col_map = {
                "inbound": ("status_dokumen", "STATUS_INBOUND", "DITERIMA"),
                "booking": ("status_booking", "STATUS_BOOKING", "CONFIRMED"),
                "shipment": ("status_shipment", "STATUS_SHIPMENT", "DIKIRIM"),
            }

            for trx_type in TRANSACTION_TYPES:
                hdr_tbl = f"trx_{trx_type}_header"
                det_tbl = f"trx_{trx_type}_detail"
                wh_col = "kode_warehouse_asal" if trx_type == "shipment" else "kode_warehouse"

                if is_incremental:
                    lake_conn.execute("DROP TABLE IF EXISTS temp._tmp_aff_hdrs")
                    lake_conn.execute(
                        f"""
                        CREATE TEMP TABLE _tmp_aff_hdrs AS
                        SELECT DISTINCT _source_pk AS pk FROM raw.{hdr_tbl} WHERE _batch_id = ?
                        UNION
                        SELECT DISTINCT header_id AS pk FROM raw.{det_tbl} WHERE _batch_id = ?
                        """,
                        [batch_id, batch_id],
                    )
                    aff_cnt = lake_conn.execute("SELECT COUNT(*) FROM _tmp_aff_hdrs").fetchone()[0]
                    if aff_cnt == 0:
                        raw_h_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM raw.{hdr_tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
                        clean_h_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM clean.{hdr_tbl}").fetchone()[0]
                        raw_d_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM raw.{det_tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
                        clean_d_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM clean.{det_tbl}").fetchone()[0]
                        clean_counts[trx_type] = {
                            "raw_headers": raw_h_cnt,
                            "clean_headers": clean_h_cnt,
                            "raw_details": raw_d_cnt,
                            "clean_details": clean_d_cnt,
                        }
                        continue

                    # Hapus baris clean lama untuk header/detail terdampak saja
                    lake_conn.execute(f"DELETE FROM clean.{hdr_tbl} WHERE _source_pk IN (SELECT pk FROM _tmp_aff_hdrs)")
                    lake_conn.execute(
                        f"""
                        DELETE FROM clean.{det_tbl}
                        WHERE header_id IN (SELECT pk FROM _tmp_aff_hdrs)
                           OR _source_pk IN (SELECT _source_pk FROM raw.{det_tbl} WHERE _batch_id = ?)
                        """,
                        [batch_id],
                    )
                    # Tandai reject lama untuk baris terdampak sebagai is_resolved=TRUE (histori tidak hilang!)
                    lake_conn.execute(
                        f"""
                        UPDATE meta.dq_rejects
                        SET is_resolved = TRUE
                        WHERE is_resolved = FALSE
                          AND (
                              (source_table = ? AND source_pk IN (SELECT pk FROM _tmp_aff_hdrs))
                              OR (
                                  source_table = ?
                                  AND (
                                      parent_pk IN (SELECT pk FROM _tmp_aff_hdrs)
                                      OR source_pk IN (SELECT _source_pk FROM raw.{det_tbl} WHERE _batch_id = ?)
                                  )
                              )
                          )
                        """,
                        [hdr_tbl, det_tbl, batch_id],
                    )
                    # Isi seen_docs dari header clean lainnya agar deteksi duplikat lintas-batch tetap akurat
                    seen_docs: set[str] = {
                        r[0] for r in lake_conn.execute(f"SELECT no_dokumen FROM clean.{hdr_tbl}").fetchall()
                    }
                    hdr_base_sql = f"""
                        SELECT * FROM raw.{hdr_tbl}
                        WHERE COALESCE(is_deleted, FALSE) = FALSE
                          AND _source_pk IN (SELECT pk FROM _tmp_aff_hdrs)
                        ORDER BY created_at ASC, _source_pk ASC
                    """
                else:
                    seen_docs = set()
                    hdr_base_sql = f"""
                        SELECT * FROM raw.{hdr_tbl}
                        WHERE COALESCE(is_deleted, FALSE) = FALSE
                        ORDER BY created_at ASC, _source_pk ASC
                    """

                hdr_cols = [d[0] for d in lake_conn.execute(f"SELECT * FROM raw.{hdr_tbl} LIMIT 0").description]
                hp = {c: i for i, c in enumerate(hdr_cols)}
                d_col = date_col_map[trx_type]
                st_col, st_domain, st_default = status_col_map[trx_type]
                st_map = typo_maps.get(st_domain, {})
                prio_map = typo_maps.get("PRIORITAS", {})

                accepted_header_pks: set[str] = set()
                rejected_header_reasons: dict[str, str] = {}
                header_doc_lookup: dict[str, str | None] = {}
                clean_hdr_buf: list[tuple] = []

                idx_h_pk = hp["_source_pk"]
                idx_h_nodok = hp["no_dokumen"]
                idx_h_date = hp[d_col]
                idx_h_wh = hp[wh_col]
                idx_h_st = hp[st_col]
                idx_h_upd = hp["updated_at"]
                idx_h_cat = hp["catatan"]

                hdr_offset = 0
                while True:
                    chunk = lake_conn.execute(
                        f"{hdr_base_sql} LIMIT {CLEAN_FLUSH_SIZE} OFFSET {hdr_offset}"
                    ).fetchall()
                    if not chunk:
                        break
                    hdr_offset += len(chunk)
                    for row in chunk:
                        pk = row[idx_h_pk]
                        raw_nodok = row[idx_h_nodok]
                        no_dok = _clean_code(raw_nodok)
                        header_doc_lookup[pk] = no_dok
                        flags: list[str] = []

                        if not no_dok:
                            rejected_header_reasons[pk] = "no_dokumen kosong"
                            record_reject(hdr_tbl, "HEADER", pk, None, None, dict(zip(hdr_cols, row)), "MISSING_REQUIRED_FIELD", "Kolom wajib no_dokumen kosong")
                            continue
                        if raw_nodok != no_dok:
                            record_dirty(hdr_tbl, pk, "no_dokumen", "TRIM_COLLAPSE_CASING", raw_nodok, no_dok, flags)

                        if no_dok in seen_docs:
                            rejected_header_reasons[pk] = f"Duplikat dokumen {no_dok}"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), "DUPLICATE_DOCUMENT", f"Dokumen duplikat: {no_dok}")
                            continue

                        raw_dt = row[idx_h_date]
                        parsed_date, was_dirty_date = _parse_date_flexible(raw_dt)
                        if parsed_date is None:
                            rule = "MISSING_REQUIRED_FIELD" if _clean_text(raw_dt) is None else "INVALID_DATE"
                            rejected_header_reasons[pk] = f"Tanggal {d_col} tidak valid: {raw_dt}"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), rule, f"Tanggal tidak valid atau kosong pada {d_col}: {raw_dt}")
                            continue
                        if was_dirty_date:
                            record_dirty(hdr_tbl, pk, d_col, "NORMALIZE_DATE", raw_dt, parsed_date.isoformat(), flags)

                        wh_raw = row[idx_h_wh]
                        wh_clean = _clean_code(wh_raw)
                        if not wh_clean:
                            rejected_header_reasons[pk] = f"{wh_col} kosong"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), "MISSING_REQUIRED_FIELD", f"Kolom wajib {wh_col} kosong")
                            continue
                        if wh_raw != wh_clean:
                            record_dirty(hdr_tbl, pk, wh_col, "TRIM_COLLAPSE_CASING", wh_raw, wh_clean, flags)
                        if wh_clean not in valid_warehouses:
                            rejected_header_reasons[pk] = f"Warehouse {wh_clean} tidak ada di master"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), "INVALID_MASTER_REF", f"Kode warehouse tidak ditemukan: {wh_clean}")
                            continue

                        if trx_type == "inbound":
                            sup_code = _clean_code(row[hp["kode_supplier"]])
                            if not sup_code or sup_code not in valid_supplier:
                                rejected_header_reasons[pk] = f"Supplier {sup_code} tidak ada di master"
                                record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), "INVALID_MASTER_REF", f"Kode supplier tidak ditemukan: {sup_code}")
                                continue
                        elif trx_type in ("booking", "shipment"):
                            cust_code = _clean_code(row[hp["kode_customer"]])
                            if not cust_code or cust_code not in valid_customer:
                                rejected_header_reasons[pk] = f"Customer {cust_code} tidak ada di master"
                                record_reject(hdr_tbl, "HEADER", pk, None, no_dok, dict(zip(hdr_cols, row)), "INVALID_MASTER_REF", f"Kode customer tidak ditemukan: {cust_code}")
                                continue

                        seen_docs.add(no_dok)
                        accepted_header_pks.add(pk)

                        raw_st = row[idx_h_st]
                        st_clean, st_changed = _apply_mapping(raw_st, st_map, st_default)
                        if st_changed:
                            record_dirty(hdr_tbl, pk, st_col, "MAP_TYPO_STATUS", raw_st, st_clean, flags)

                        upd_at = row[idx_h_upd]
                        trx_ts = datetime(parsed_date.year, parsed_date.month, parsed_date.day, 12, 0, 0, tzinfo=timezone.utc)
                        if upd_at and upd_at.date() == parsed_date:
                            trx_ts = upd_at

                        if trx_type == "inbound":
                            raw_nsup = row[hp["nama_supplier_input"]]
                            nama_sup = _clean_name(raw_nsup)
                            if raw_nsup and raw_nsup != nama_sup:
                                record_dirty(hdr_tbl, pk, "nama_supplier_input", "TRIM_COLLAPSE_CASING", raw_nsup, nama_sup, flags)
                            raw_plat = row[hp["no_plat_pengirim"]]
                            plat = _clean_plate(raw_plat)
                            if raw_plat and raw_plat != plat:
                                record_dirty(hdr_tbl, pk, "no_plat_pengirim", "TRIM_COLLAPSE_CASING", raw_plat, plat, flags)
                            is_dirty_fixed = len(flags) > 0
                            if is_dirty_fixed:
                                record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_hdr_buf.append((
                                pk, batch_id, now_ts, no_dok, parsed_date, trx_ts, wh_clean,
                                sup_code, nama_sup,
                                _clean_code(row[hp["kode_karyawan_penerima"]]), _clean_code(row[hp["no_surat_jalan"]]),
                                plat, st_clean or st_default, _clean_text(row[idx_h_cat]),
                                is_dirty_fixed, ",".join(flags) if flags else None, upd_at,
                            ))
                        elif trx_type == "booking":
                            raw_exp = row[hp["tanggal_expired_booking"]]
                            exp_date, exp_dirty = _parse_date_flexible(raw_exp)
                            if exp_date is None:
                                exp_date = parsed_date
                            elif exp_dirty:
                                record_dirty(hdr_tbl, pk, "tanggal_expired_booking", "NORMALIZE_DATE", raw_exp, exp_date.isoformat(), flags)
                            raw_ncust = row[hp["nama_customer_input"]]
                            nama_cust = _clean_name(raw_ncust)
                            if raw_ncust and raw_ncust != nama_cust:
                                record_dirty(hdr_tbl, pk, "nama_customer_input", "TRIM_COLLAPSE_CASING", raw_ncust, nama_cust, flags)
                            raw_prio = row[hp["prioritas"]]
                            prio_clean, prio_changed = _apply_mapping(raw_prio, prio_map, "NORMAL")
                            if prio_changed:
                                record_dirty(hdr_tbl, pk, "prioritas", "MAP_TYPO_ATTR", raw_prio, prio_clean, flags)
                            is_dirty_fixed = len(flags) > 0
                            if is_dirty_fixed:
                                record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_hdr_buf.append((
                                pk, batch_id, now_ts, no_dok, parsed_date, exp_date, trx_ts, wh_clean,
                                cust_code, nama_cust,
                                _clean_code(row[hp["kode_karyawan_admin"]]), st_clean or st_default,
                                prio_clean or "NORMAL", _clean_text(row[idx_h_cat]),
                                is_dirty_fixed, ",".join(flags) if flags else None, upd_at,
                            ))
                        elif trx_type == "shipment":
                            raw_eta = row[hp["tanggal_tiba_estimasi"]]
                            eta_date, eta_dirty = _parse_date_flexible(raw_eta)
                            if eta_date is None:
                                eta_date = parsed_date
                            elif eta_dirty:
                                record_dirty(hdr_tbl, pk, "tanggal_tiba_estimasi", "NORMALIZE_DATE", raw_eta, eta_date.isoformat(), flags)
                            raw_ncust = row[hp["nama_customer_input"]]
                            nama_cust = _clean_name(raw_ncust)
                            if raw_ncust and raw_ncust != nama_cust:
                                record_dirty(hdr_tbl, pk, "nama_customer_input", "TRIM_COLLAPSE_CASING", raw_ncust, nama_cust, flags)
                            raw_plat = row[hp["no_plat_input"]]
                            plat = _clean_plate(raw_plat)
                            if raw_plat and raw_plat != plat:
                                record_dirty(hdr_tbl, pk, "no_plat_input", "TRIM_COLLAPSE_CASING", raw_plat, plat, flags)
                            ongkir = _parse_decimal_non_negative(row[hp["ongkos_kirim"]])
                            is_dirty_fixed = len(flags) > 0
                            if is_dirty_fixed:
                                record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_hdr_buf.append((
                                pk, batch_id, now_ts, no_dok, parsed_date, eta_date, trx_ts, wh_clean,
                                cust_code, nama_cust,
                                _clean_code(row[hp["kode_kendaraan"]]), plat,
                                _clean_code(row[hp["kode_driver"]]), _clean_name(row[hp["nama_driver_input"]]),
                                _clean_code(row[hp["kode_karyawan_dispatcher"]]), st_clean or st_default,
                                ongkir, _clean_text(row[idx_h_cat]), is_dirty_fixed, ",".join(flags) if flags else None, upd_at,
                            ))

                    if clean_hdr_buf:
                        bulk_insert_duckdb(lake_conn, f"clean.{hdr_tbl}", clean_hdr_buf, or_replace=True)
                        clean_hdr_buf.clear()
                    if len(chunk) < CLEAN_FLUSH_SIZE:
                        break

                # --- Proses Detail Transaksi (streaming chunked) ---
                if is_incremental:
                    det_base_sql = f"""
                        SELECT * FROM raw.{det_tbl}
                        WHERE COALESCE(is_deleted, FALSE) = FALSE
                          AND (header_id IN (SELECT pk FROM _tmp_aff_hdrs) OR _batch_id = ?)
                        ORDER BY header_id ASC, line_no ASC, _source_pk ASC
                    """
                    det_params: list[Any] = [batch_id]
                else:
                    det_base_sql = f"""
                        SELECT * FROM raw.{det_tbl}
                        WHERE COALESCE(is_deleted, FALSE) = FALSE
                        ORDER BY header_id ASC, line_no ASC, _source_pk ASC
                    """
                    det_params = []

                det_cols = [d[0] for d in lake_conn.execute(f"SELECT * FROM raw.{det_tbl} LIMIT 0").description]
                dp = {c: i for i, c in enumerate(det_cols)}
                loc_col = "kode_lokasi_asal" if trx_type == "shipment" else "kode_lokasi"
                kondisi_map = typo_maps.get("KONDISI", {})

                idx_d_pk = dp["_source_pk"]
                idx_d_hdr = dp["header_id"]
                idx_d_line = dp["line_no"]
                idx_d_sku = dp["sku"]
                idx_d_loc = dp[loc_col]
                idx_d_sat = dp["satuan"]
                idx_d_upd = dp["updated_at"]

                clean_det_buf: list[tuple] = []

                det_offset = 0
                while True:
                    chunk = lake_conn.execute(
                        f"{det_base_sql} LIMIT {CLEAN_FLUSH_SIZE} OFFSET {det_offset}",
                        det_params,
                    ).fetchall()
                    if not chunk:
                        break
                    det_offset += len(chunk)
                    for row in chunk:
                        pk = row[idx_d_pk]
                        hdr_id = row[idx_d_hdr]
                        no_dok_ref = header_doc_lookup.get(hdr_id)

                        if hdr_id not in accepted_header_pks:
                            reason = rejected_header_reasons.get(hdr_id, "Header induk tidak ditemukan atau ditolak")
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "PARENT_HEADER_REJECTED", f"Header ditolak: {reason}")
                            continue

                        flags = []
                        sku_raw = row[idx_d_sku]
                        sku = _clean_code(sku_raw)
                        if not sku:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "MISSING_REQUIRED_FIELD", "Kolom wajib SKU kosong")
                            continue
                        if sku_raw != sku:
                            record_dirty(det_tbl, pk, "sku", "TRIM_COLLAPSE_CASING", sku_raw, sku, flags)
                        if sku not in valid_produk:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "INVALID_MASTER_REF", f"SKU tidak ditemukan di master_produk: {sku}")
                            continue

                        loc_raw = row[idx_d_loc]
                        loc = _clean_code(loc_raw)
                        if not loc:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "MISSING_REQUIRED_FIELD", f"Kolom wajib {loc_col} kosong")
                            continue
                        if loc_raw != loc:
                            record_dirty(det_tbl, pk, loc_col, "TRIM_COLLAPSE_CASING", loc_raw, loc, flags)
                        if loc not in valid_lokasi:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "INVALID_MASTER_REF", f"Kode lokasi tidak ditemukan di master_lokasi: {loc}")
                            continue

                        satuan_raw = row[idx_d_sat]
                        satuan_clean, sat_changed = _apply_mapping(satuan_raw, satuan_map, "PCS")
                        if sat_changed:
                            record_dirty(det_tbl, pk, "satuan", "NORMALIZE_UNIT", satuan_raw, satuan_clean, flags)

                        line_no = row[idx_d_line]
                        upd_at = row[idx_d_upd]

                        if trx_type == "inbound":
                            raw_q = row[dp["qty"]]
                            qty_val, qty_fixed, _ = _parse_decimal_positive(raw_q)
                            if qty_val is None:
                                record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "INVALID_QTY", f"Qty inbound tidak valid: {raw_q}")
                                continue
                            if qty_fixed:
                                record_dirty(det_tbl, pk, "qty", "EXTRACT_NUMERIC_QTY", raw_q, str(qty_val), flags)
                            raw_k = row[dp["kondisi_barang"]]
                            kondisi, k_changed = _apply_mapping(raw_k, kondisi_map, "BAIK")
                            if k_changed:
                                record_dirty(det_tbl, pk, "kondisi_barang", "MAP_TYPO_ATTR", raw_k, kondisi, flags)
                            is_fixed = len(flags) > 0
                            if is_fixed:
                                record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_det_buf.append((
                                pk, batch_id, now_ts, hdr_id, line_no, sku, loc,
                                qty_val, satuan_clean or "PCS", kondisi or "BAIK",
                                is_fixed, ",".join(flags) if flags else None, upd_at,
                            ))
                        elif trx_type == "booking":
                            raw_q = row[dp["qty_booking"]]
                            qty_val, qty_fixed, _ = _parse_decimal_positive(raw_q)
                            if qty_val is None:
                                record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "INVALID_QTY", f"Qty booking tidak valid: {raw_q}")
                                continue
                            if qty_fixed:
                                record_dirty(det_tbl, pk, "qty_booking", "EXTRACT_NUMERIC_QTY", raw_q, str(qty_val), flags)
                            is_fixed = len(flags) > 0
                            if is_fixed:
                                record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_det_buf.append((
                                pk, batch_id, now_ts, hdr_id, line_no, sku, loc,
                                qty_val, satuan_clean or "PCS",
                                is_fixed, ",".join(flags) if flags else None, upd_at,
                            ))
                        elif trx_type == "shipment":
                            raw_q = row[dp["qty_kirim"]]
                            qty_val, qty_fixed, _ = _parse_decimal_positive(raw_q)
                            if qty_val is None:
                                record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, dict(zip(det_cols, row)), "INVALID_QTY", f"Qty shipment tidak valid: {raw_q}")
                                continue
                            if qty_fixed:
                                record_dirty(det_tbl, pk, "qty_kirim", "EXTRACT_NUMERIC_QTY", raw_q, str(qty_val), flags)
                            berat = _parse_decimal_non_negative(row[dp["berat_kg"]], Decimal("1.000"))
                            is_fixed = len(flags) > 0
                            if is_fixed:
                                record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                            clean_det_buf.append((
                                pk, batch_id, now_ts, hdr_id, line_no, sku, loc,
                                qty_val, satuan_clean or "PCS", berat,
                                is_fixed, ",".join(flags) if flags else None, upd_at,
                            ))

                    if clean_det_buf:
                        bulk_insert_duckdb(lake_conn, f"clean.{det_tbl}", clean_det_buf, or_replace=True)
                        clean_det_buf.clear()
                    if len(chunk) < CLEAN_FLUSH_SIZE:
                        break

                raw_h_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM raw.{hdr_tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
                clean_h_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM clean.{hdr_tbl}").fetchone()[0]
                raw_d_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM raw.{det_tbl} WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0]
                clean_d_cnt = lake_conn.execute(f"SELECT COUNT(*) FROM clean.{det_tbl}").fetchone()[0]
                clean_counts[trx_type] = {
                    "raw_headers": raw_h_cnt,
                    "clean_headers": clean_h_cnt,
                    "raw_details": raw_d_cnt,
                    "clean_details": clean_d_cnt,
                }

            # =================================================================
            # 3. BERSIHKAN 2 TABEL OPERASIONAL (KONTRAK PENYIMPANAN & PEMERIKSAAN)
            # =================================================================
            op_counts: dict[str, dict[str, int]] = {}

            # --- kontrak_penyimpanan ---
            if is_incremental:
                ktr_aff = [r[0] for r in lake_conn.execute("SELECT _source_pk FROM raw.kontrak_penyimpanan WHERE _batch_id = ?", [batch_id]).fetchall()]
            else:
                ktr_aff = None

            if not is_incremental or ktr_aff:
                if is_incremental and ktr_aff:
                    ph = ", ".join(["?"] * len(ktr_aff))
                    lake_conn.execute(f"DELETE FROM clean.kontrak_penyimpanan WHERE _source_pk IN ({ph})", ktr_aff)
                    lake_conn.execute(
                        f"UPDATE meta.dq_rejects SET is_resolved = TRUE WHERE is_resolved = FALSE AND source_table = 'kontrak_penyimpanan' AND source_pk IN ({ph})",
                        ktr_aff,
                    )
                    seen_contracts = {r[0] for r in lake_conn.execute("SELECT no_kontrak FROM clean.kontrak_penyimpanan").fetchall()}
                    rel = lake_conn.execute(
                        f"SELECT * FROM raw.kontrak_penyimpanan WHERE COALESCE(is_deleted, FALSE) = FALSE AND _source_pk IN ({ph}) ORDER BY created_at ASC, _source_pk ASC",
                        ktr_aff,
                    )
                    raw_contracts = [dict(zip([d[0] for d in rel.description], row)) for row in rel.fetchall()]
                else:
                    seen_contracts = set()
                    raw_contracts = fetch_raw_active("kontrak_penyimpanan")

                clean_contract_rows: list[tuple] = []
                for r in raw_contracts:
                    pk = r["_source_pk"]
                    flags = []

                    no_ktr = _clean_code(r["no_kontrak"])
                    if not no_ktr:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, None, r, "MISSING_REQUIRED_FIELD", "Nomor kontrak kosong")
                        continue
                    if r["no_kontrak"] != no_ktr:
                        record_dirty("kontrak_penyimpanan", pk, "no_kontrak", "TRIM_COLLAPSE_CASING", r["no_kontrak"], no_ktr, flags)
                    if no_ktr in seen_contracts:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, no_ktr, r, "DUPLICATE_DOCUMENT", f"Kontrak duplikat: {no_ktr}")
                        continue

                    cust = _clean_code(r["kode_customer"])
                    if not cust or cust not in valid_customer:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, no_ktr, r, "INVALID_MASTER_REF", f"Customer tidak ditemukan: {cust}")
                        continue
                    wh_k = _clean_code(r["kode_warehouse"])
                    if not wh_k or wh_k not in valid_warehouses:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, no_ktr, r, "INVALID_MASTER_REF", f"Warehouse tidak ditemukan: {wh_k}")
                        continue

                    tgl_mulai, dirty_m = _parse_date_flexible(r["tanggal_mulai"])
                    tgl_selesai, dirty_s = _parse_date_flexible(r["tanggal_selesai"])
                    if tgl_mulai is None or tgl_selesai is None or tgl_selesai < tgl_mulai:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, no_ktr, r, "INVALID_DATE", f"Periode kontrak tidak valid: {r['tanggal_mulai']} s.d. {r['tanggal_selesai']}")
                        continue
                    if dirty_m:
                        record_dirty("kontrak_penyimpanan", pk, "tanggal_mulai", "NORMALIZE_DATE", r["tanggal_mulai"], tgl_mulai.isoformat(), flags)
                    if dirty_s:
                        record_dirty("kontrak_penyimpanan", pk, "tanggal_selesai", "NORMALIZE_DATE", r["tanggal_selesai"], tgl_selesai.isoformat(), flags)

                    tarif_val, tarif_fixed, _ = _parse_decimal_positive(r["tarif_bulanan"])
                    if tarif_val is None:
                        record_reject("kontrak_penyimpanan", "OPERATIONAL", pk, None, no_ktr, r, "INVALID_QTY", f"Tarif bulanan kontrak tidak valid: {r['tarif_bulanan']}")
                        continue
                    if tarif_fixed:
                        record_dirty("kontrak_penyimpanan", pk, "tarif_bulanan", "EXTRACT_NUMERIC_QTY", r["tarif_bulanan"], str(tarif_val), flags)

                    kap_unit = int(_parse_decimal_non_negative(r["kapasitas_unit"], Decimal("0")))
                    st_ktr = _clean_code(r["status_kontrak"]) or "AKTIF"
                    if r["status_kontrak"] and r["status_kontrak"] != st_ktr:
                        record_dirty("kontrak_penyimpanan", pk, "status_kontrak", "TRIM_COLLAPSE_CASING", r["status_kontrak"], st_ktr, flags)

                    seen_contracts.add(no_ktr)
                    durasi = _billing_months(tgl_mulai, tgl_selesai)
                    total_nilai = (tarif_val * Decimal(durasi)).quantize(Decimal("0.01"))
                    trx_ts = datetime(tgl_mulai.year, tgl_mulai.month, tgl_mulai.day, 12, 0, 0, tzinfo=timezone.utc)
                    if r["updated_at"] and r["updated_at"].date() == tgl_mulai:
                        trx_ts = r["updated_at"]

                    is_fixed = len(flags) > 0
                    if is_fixed:
                        record_rule("kontrak_penyimpanan", "OPERATIONAL_DIRTY_FIXED", "CLEANED", "Kontrak penyimpanan diperbaiki dan masuk layer clean", 1)

                    clean_contract_rows.append((
                        pk, batch_id, now_ts, no_ktr, cust, wh_k,
                        tgl_mulai, tgl_selesai, trx_ts, tarif_val, kap_unit,
                        durasi, total_nilai, st_ktr, _clean_text(r["catatan"]),
                        is_fixed, ",".join(flags) if flags else None, r["updated_at"],
                    ))
                if clean_contract_rows:
                    bulk_insert_duckdb(lake_conn, "clean.kontrak_penyimpanan", clean_contract_rows, or_replace=True)

            op_counts["kontrak_penyimpanan"] = {
                "raw_rows": lake_conn.execute("SELECT COUNT(*) FROM raw.kontrak_penyimpanan WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0],
                "clean_rows": lake_conn.execute("SELECT COUNT(*) FROM clean.kontrak_penyimpanan").fetchone()[0],
            }

            # --- trx_pemeriksaan ---
            if is_incremental:
                ins_aff = [r[0] for r in lake_conn.execute("SELECT _source_pk FROM raw.trx_pemeriksaan WHERE _batch_id = ?", [batch_id]).fetchall()]
            else:
                ins_aff = None

            if not is_incremental or ins_aff:
                if is_incremental and ins_aff:
                    ph = ", ".join(["?"] * len(ins_aff))
                    lake_conn.execute(f"DELETE FROM clean.trx_pemeriksaan WHERE _source_pk IN ({ph})", ins_aff)
                    lake_conn.execute(
                        f"UPDATE meta.dq_rejects SET is_resolved = TRUE WHERE is_resolved = FALSE AND source_table = 'trx_pemeriksaan' AND source_pk IN ({ph})",
                        ins_aff,
                    )
                    rel = lake_conn.execute(
                        f"SELECT * FROM raw.trx_pemeriksaan WHERE COALESCE(is_deleted, FALSE) = FALSE AND _source_pk IN ({ph}) ORDER BY created_at ASC, _source_pk ASC",
                        ins_aff,
                    )
                    raw_inspections = [dict(zip([d[0] for d in rel.description], row)) for row in rel.fetchall()]
                else:
                    raw_inspections = fetch_raw_active("trx_pemeriksaan")

                # Lookup warehouse & no_dokumen HANYA untuk header yang dirujuk pemeriksaan (hemat RAM!)
                trx_header_wh_lookup: dict[tuple[str, str], str | None] = {}
                trx_header_doc_lookup: dict[tuple[str, str], str | None] = {}
                for t_type in TRANSACTION_TYPES:
                    ref_ids = sorted({
                        _clean_text(r["header_id"])
                        for r in raw_inspections
                        if (_clean_text(r["trx_type"]) or "").lower() == t_type and _clean_text(r["header_id"])
                    })
                    if not ref_ids:
                        continue
                    wh_c_name = "kode_warehouse_asal" if t_type == "shipment" else "kode_warehouse"
                    ph = ", ".join(["?"] * len(ref_ids))
                    for h_pk, h_wh, h_doc in lake_conn.execute(
                        f"SELECT _source_pk, {wh_c_name}, no_dokumen FROM raw.trx_{t_type}_header WHERE _source_pk IN ({ph})",
                        ref_ids,
                    ).fetchall():
                        wh_c = _clean_code(h_wh)
                        trx_header_wh_lookup[(t_type, h_pk)] = wh_c if wh_c in valid_warehouses else None
                        trx_header_doc_lookup[(t_type, h_pk)] = _clean_code(h_doc)

                clean_inspection_rows: list[tuple] = []
                for r in raw_inspections:
                    pk = r["_source_pk"]
                    flags = []

                    t_type = (_clean_text(r["trx_type"]) or "").lower()
                    if t_type not in TRANSACTION_TYPES:
                        record_reject("trx_pemeriksaan", "OPERATIONAL", pk, r.get("header_id"), r.get("no_dokumen"), r, "INVALID_MASTER_REF", f"Jenis transaksi pemeriksaan tidak valid: {r['trx_type']}")
                        continue
                    if r["trx_type"] != t_type:
                        record_dirty("trx_pemeriksaan", pk, "trx_type", "TRIM_COLLAPSE_CASING", r["trx_type"], t_type, flags)

                    hdr_id = _clean_text(r["header_id"])
                    if not hdr_id:
                        record_reject("trx_pemeriksaan", "OPERATIONAL", pk, None, r.get("no_dokumen"), r, "MISSING_REQUIRED_FIELD", "header_id pemeriksaan kosong")
                        continue

                    hasil = _clean_code(r["hasil"])
                    if hasil not in ("SESUAI", "TIDAK_SESUAI"):
                        record_reject("trx_pemeriksaan", "OPERATIONAL", pk, hdr_id, r.get("no_dokumen"), r, "INVALID_STATUS", f"Hasil pemeriksaan tidak valid: {r['hasil']}")
                        continue
                    if r["hasil"] != hasil:
                        record_dirty("trx_pemeriksaan", pk, "hasil", "TRIM_COLLAPSE_CASING", r["hasil"], hasil, flags)

                    hasil_auto = _clean_code(r["hasil_otomatis"]) or "LOLOS"
                    petugas = _clean_name(r["diperiksa_oleh"])
                    if not petugas:
                        record_reject("trx_pemeriksaan", "OPERATIONAL", pk, hdr_id, r.get("no_dokumen"), r, "MISSING_REQUIRED_FIELD", "Nama petugas pemeriksa kosong")
                        continue
                    if r["diperiksa_oleh"] != petugas:
                        record_dirty("trx_pemeriksaan", pk, "diperiksa_oleh", "TRIM_COLLAPSE_CASING", r["diperiksa_oleh"], petugas, flags)

                    no_dok = _clean_code(r["no_dokumen"]) or trx_header_doc_lookup.get((t_type, hdr_id)) or f"UNK-{hdr_id[:8].upper()}"
                    wh_k = trx_header_wh_lookup.get((t_type, hdr_id))
                    trx_ts = _parse_timestamp_flexible(r["diperiksa_at"], fallback=r["updated_at"])
                    tgl_periksa = trx_ts.date()

                    jml_item = 0
                    jml_tidak_sesuai = 0
                    raw_detail = r.get("detail_json")
                    if raw_detail:
                        try:
                            parsed_items = json.loads(raw_detail)
                            if isinstance(parsed_items, list):
                                jml_item = len(parsed_items)
                                jml_tidak_sesuai = sum(1 for it in parsed_items if isinstance(it, dict) and it.get("sesuai") is False)
                        except ValueError:
                            pass

                    is_fixed = len(flags) > 0
                    if is_fixed:
                        record_rule("trx_pemeriksaan", "OPERATIONAL_DIRTY_FIXED", "CLEANED", "Data pemeriksaan barang diperbaiki dan masuk layer clean", 1)

                    clean_inspection_rows.append((
                        pk, batch_id, now_ts, t_type, hdr_id, no_dok, wh_k,
                        tgl_periksa, trx_ts, hasil, hasil_auto, petugas,
                        _clean_text(r["catatan"]), jml_item, jml_tidak_sesuai,
                        is_fixed, ",".join(flags) if flags else None, r["updated_at"],
                    ))
                if clean_inspection_rows:
                    bulk_insert_duckdb(lake_conn, "clean.trx_pemeriksaan", clean_inspection_rows, or_replace=True)

            op_counts["trx_pemeriksaan"] = {
                "raw_rows": lake_conn.execute("SELECT COUNT(*) FROM raw.trx_pemeriksaan WHERE COALESCE(is_deleted, FALSE) = FALSE").fetchone()[0],
                "clean_rows": lake_conn.execute("SELECT COUNT(*) FROM clean.trx_pemeriksaan").fetchone()[0],
            }

            # Flush sisa rejects, dirty_events, dan simpan dq_log (seluruhnya append-only lintas batch)
            flush_audit_buffers()
            dq_log_rows = [
                (str(uuid.uuid4()), batch_id, tbl, rule, cat, desc, cnt, now_ts)
                for (tbl, rule, cat, desc), cnt in dq_rule_counts.items()
            ]
            if dq_log_rows:
                bulk_insert_duckdb(lake_conn, "meta.dq_log", dq_log_rows)

            lake_conn.execute("COMMIT")
        except Exception:
            lake_conn.execute("ROLLBACK")
            raise

        return {
            "batch_id": batch_id,
            "mode": "INCREMENTAL" if is_incremental else "FULL",
            "transactions": clean_counts,
            "operational": op_counts,
            "total_rejected_rows": total_rejected_this_run,
            "total_dirty_attr_fixed": total_dirty_fixed_this_run,
        }
    finally:
        if own_conn and lake_conn is not None:
            lake_conn.close()
