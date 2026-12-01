"""Langkah 2 ETL: Pembersihan Data Lake (layer raw -> layer clean + dq_rejects + dq_log + dq_dirty_events)."""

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
from etl.db_init import OPERATIONAL_TABLES, TRANSACTION_TYPES, bulk_insert_duckdb, get_lake_connection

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
    s = _WS_RE.sub(" ", str(val).strip())
    return s if s != "" else None


def _clean_code(val: Any) -> str | None:
    s = _clean_text(val)
    return s.upper() if s is not None else None


def _clean_name(val: Any) -> str | None:
    s = _clean_text(val)
    if s is None:
        return None

    def _fix_word(m: re.Match[str]) -> str:
        w = m.group(0)
        if w.lower() in SMALL_TITLES:
            return w.upper()
        if w.lower() == "tbk":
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

    # Format standar YYYY-MM-DD
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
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

    # Coba angka langsung
    try:
        num = Decimal(s.replace(",", "."))
        if (num > 0) or (allow_zero and num == 0):
            return num.quantize(Decimal("0.01")), False, None
        return None, False, None
    except InvalidOperation:
        pass

    # Coba ekstrak angka + satuan menempel (mis. "10 pcs", "25 unit")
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


def clean_lake_layer(
    batch_id: str,
    settings: Settings | None = None,
    lake_conn: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, Any]:
    """Menjalankan aturan Data Quality dari raw.* ke clean.* serta mencatat dq_log, dq_rejects, dq_dirty_events."""
    cfg = settings or get_settings()
    own_conn = lake_conn is None
    if own_conn:
        lake_conn = get_lake_connection(cfg)

    now_ts = datetime.now(tz=timezone.utc)
    dirty_events: list[tuple] = []
    rejects: list[tuple] = []
    dq_rule_counts: dict[tuple[str, str, str, str], int] = {}

    def record_rule(table: str, rule_code: str, category: str, desc: str, inc: int = 1) -> None:
        key = (table, rule_code, category, desc)
        dq_rule_counts[key] = dq_rule_counts.get(key, 0) + inc

    def record_dirty(table: str, pk: str, col: str, rule_code: str, dirty_v: Any, clean_v: Any, flags: list[str]) -> None:
        flags.append(f"{col}:{rule_code}")
        dirty_events.append((
            str(uuid.uuid4()), batch_id, table, pk, col, rule_code,
            None if dirty_v is None else str(dirty_v),
            None if clean_v is None else str(clean_v),
            now_ts,
        ))

    def record_reject(
        table: str, level: str, pk: str, parent_pk: str | None,
        no_dok: str | None, payload: dict[str, Any], rule_code: str, reason: str,
    ) -> None:
        rejects.append((
            str(uuid.uuid4()), batch_id, table, level, pk, parent_pk, no_dok,
            json.dumps(payload, default=str), rule_code, reason, now_ts, False,
        ))
        record_rule(table, rule_code, "REJECTED", reason, 1)

    try:
        typo_maps = _load_typo_mappings(lake_conn)
        satuan_map = typo_maps.get("SATUAN", {})

        # Helper membaca baris aktif (is_deleted = FALSE) dari raw.*
        def fetch_raw_active(table_name: str, order_by: str = "created_at ASC, _source_pk ASC") -> list[dict[str, Any]]:
            rel = lake_conn.execute(
                f"SELECT * FROM raw.{table_name} WHERE COALESCE(is_deleted, FALSE) = FALSE ORDER BY {order_by}"
            )
            cols = [d[0] for d in rel.description]
            return [dict(zip(cols, r)) for r in rel.fetchall()]

        # =====================================================================
        # 1. BERSIHKAN 9 TABEL MASTER
        # =====================================================================
        valid_warehouses: set[str] = set()
        valid_lokasi: set[str] = set()
        valid_kategori: set[str] = set()
        valid_produk: set[str] = set()
        valid_supplier: set[str] = set()
        valid_customer: set[str] = set()

        lake_conn.execute("BEGIN TRANSACTION")
        try:
            # Bersihkan seluruh clean tables & rejects aktif terkini agar 100% sinkron dengan raw (menangani update & soft delete)
            for tbl in (
                [
                    "master_warehouse", "master_lokasi", "master_kategori_produk", "master_produk",
                    "master_supplier", "master_customer", "master_karyawan", "master_kendaraan", "master_driver",
                ]
                + [f"trx_{t}_header" for t in TRANSACTION_TYPES]
                + [f"trx_{t}_detail" for t in TRANSACTION_TYPES]
                + OPERATIONAL_TABLES
            ):
                lake_conn.execute(f"DELETE FROM clean.{tbl}")

            lake_conn.execute("DELETE FROM meta.dq_rejects")
            lake_conn.execute("DELETE FROM meta.dq_dirty_events")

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
            # 2. BERSIHKAN 5 TRANSAKSI (HEADER + DETAIL)
            # =================================================================
            clean_counts: dict[str, dict[str, int]] = {}
            trx_header_wh_lookup: dict[tuple[str, str], str | None] = {}
            trx_header_doc_lookup: dict[tuple[str, str], str | None] = {}

            for trx_type in TRANSACTION_TYPES:
                hdr_tbl = f"trx_{trx_type}_header"
                det_tbl = f"trx_{trx_type}_detail"

                raw_headers = fetch_raw_active(hdr_tbl)
                raw_details = fetch_raw_active(det_tbl, order_by="header_id ASC, line_no ASC, _source_pk ASC")

                wh_col = "kode_warehouse_asal" if trx_type == "shipment" else "kode_warehouse"
                for h in raw_headers:
                    wh_c = _clean_code(h.get(wh_col))
                    trx_header_wh_lookup[(trx_type, h["_source_pk"])] = wh_c if wh_c in valid_warehouses else None
                    trx_header_doc_lookup[(trx_type, h["_source_pk"])] = _clean_code(h.get("no_dokumen"))

                seen_docs: set[str] = set()
                accepted_header_pks: set[str] = set()
                rejected_header_reasons: dict[str, str] = {}
                clean_hdr_rows: list[tuple] = []

                date_col_map = {
                    "inbound": "tanggal_inbound",
                    "stock_opname": "tanggal_opname",
                    "booking": "tanggal_booking",
                    "sorting": "tanggal_sorting",
                    "shipment": "tanggal_berangkat",
                }
                wh_col = "kode_warehouse_asal" if trx_type == "shipment" else "kode_warehouse"
                status_col_map = {
                    "inbound": ("status_dokumen", "STATUS_INBOUND", "DITERIMA"),
                    "stock_opname": ("status_opname", "STATUS_OPNAME", "SELESAI"),
                    "booking": ("status_booking", "STATUS_BOOKING", "CONFIRMED"),
                    "sorting": ("status_sorting", "STATUS_SORTING", "SIAP_MUAT"),
                    "shipment": ("status_shipment", "STATUS_SHIPMENT", "DIKIRIM"),
                }

                for h in raw_headers:
                    pk = h["_source_pk"]
                    flags: list[str] = []

                    # Normalisasi no_dokumen & cek kosong / duplikat
                    no_dok = _clean_code(h["no_dokumen"])
                    if not no_dok:
                        rejected_header_reasons[pk] = "no_dokumen kosong"
                        record_reject(hdr_tbl, "HEADER", pk, None, None, h, "MISSING_REQUIRED_FIELD", "Kolom wajib no_dokumen kosong")
                        continue
                    if h["no_dokumen"] != no_dok:
                        record_dirty(hdr_tbl, pk, "no_dokumen", "TRIM_COLLAPSE_CASING", h["no_dokumen"], no_dok, flags)

                    if no_dok in seen_docs:
                        rejected_header_reasons[pk] = f"Duplikat dokumen {no_dok}"
                        record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, "DUPLICATE_DOCUMENT", f"Dokumen duplikat: {no_dok}")
                        continue

                    # Validasi tanggal utama
                    d_col = date_col_map[trx_type]
                    parsed_date, was_dirty_date = _parse_date_flexible(h[d_col])
                    if parsed_date is None:
                        rule = "MISSING_REQUIRED_FIELD" if _clean_text(h[d_col]) is None else "INVALID_DATE"
                        rejected_header_reasons[pk] = f"Tanggal {d_col} tidak valid: {h[d_col]}"
                        record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, rule, f"Tanggal tidak valid atau kosong pada {d_col}: {h[d_col]}")
                        continue
                    if was_dirty_date:
                        record_dirty(hdr_tbl, pk, d_col, "NORMALIZE_DATE", h[d_col], parsed_date.isoformat(), flags)

                    # Validasi warehouse wajib & ada di master
                    wh_raw = h[wh_col]
                    wh_clean = _clean_code(wh_raw)
                    if not wh_clean:
                        rejected_header_reasons[pk] = f"{wh_col} kosong"
                        record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, "MISSING_REQUIRED_FIELD", f"Kolom wajib {wh_col} kosong")
                        continue
                    if wh_raw != wh_clean:
                        record_dirty(hdr_tbl, pk, wh_col, "TRIM_COLLAPSE_CASING", wh_raw, wh_clean, flags)
                    if wh_clean not in valid_warehouses:
                        rejected_header_reasons[pk] = f"Warehouse {wh_clean} tidak ada di master"
                        record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, "INVALID_MASTER_REF", f"Kode warehouse tidak ditemukan: {wh_clean}")
                        continue

                    # Validasi referensi supplier / customer sesuai jenis transaksi
                    if trx_type == "inbound":
                        sup_code = _clean_code(h["kode_supplier"])
                        if not sup_code or sup_code not in valid_supplier:
                            rejected_header_reasons[pk] = f"Supplier {sup_code} tidak ada di master"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, "INVALID_MASTER_REF", f"Kode supplier tidak ditemukan: {sup_code}")
                            continue
                    elif trx_type in ("booking", "shipment"):
                        cust_code = _clean_code(h["kode_customer"])
                        if not cust_code or cust_code not in valid_customer:
                            rejected_header_reasons[pk] = f"Customer {cust_code} tidak ada di master"
                            record_reject(hdr_tbl, "HEADER", pk, None, no_dok, h, "INVALID_MASTER_REF", f"Kode customer tidak ditemukan: {cust_code}")
                            continue

                    # Jika semua validasi lolos, tandai dokumen sudah dipakai
                    seen_docs.add(no_dok)
                    accepted_header_pks.add(pk)

                    # Normalisasi status lewat tabel mapping typo
                    st_col, st_domain, st_default = status_col_map[trx_type]
                    st_clean, st_changed = _apply_mapping(h[st_col], typo_maps.get(st_domain, {}), st_default)
                    if st_changed:
                        record_dirty(hdr_tbl, pk, st_col, "MAP_TYPO_STATUS", h[st_col], st_clean, flags)

                    # Timestamp transaksi konsisten untuk as-of join SCD:
                    # Gunakan tanggal transaksi (jam 12:00 WIB) kecuali tanggal transaksi sama dengan tanggal update terbaru
                    trx_ts = datetime(parsed_date.year, parsed_date.month, parsed_date.day, 12, 0, 0, tzinfo=timezone.utc)
                    if h["updated_at"] and h["updated_at"].date() == parsed_date:
                        trx_ts = h["updated_at"]

                    if trx_type == "inbound":
                        nama_sup = _clean_name(h["nama_supplier_input"])
                        if h["nama_supplier_input"] and h["nama_supplier_input"] != nama_sup:
                            record_dirty(hdr_tbl, pk, "nama_supplier_input", "TRIM_COLLAPSE_CASING", h["nama_supplier_input"], nama_sup, flags)
                        plat = _clean_plate(h["no_plat_pengirim"])
                        if h["no_plat_pengirim"] and h["no_plat_pengirim"] != plat:
                            record_dirty(hdr_tbl, pk, "no_plat_pengirim", "TRIM_COLLAPSE_CASING", h["no_plat_pengirim"], plat, flags)
                        is_dirty_fixed = len(flags) > 0
                        if is_dirty_fixed:
                            record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_hdr_rows.append((
                            pk, batch_id, now_ts, no_dok, parsed_date, trx_ts, wh_clean,
                            _clean_code(h["kode_supplier"]), nama_sup,
                            _clean_code(h["kode_karyawan_penerima"]), _clean_code(h["no_surat_jalan"]),
                            plat, st_clean or st_default, _clean_text(h["catatan"]),
                            is_dirty_fixed, ",".join(flags) if flags else None, h["updated_at"],
                        ))

                    elif trx_type == "stock_opname":
                        nama_ptg = _clean_name(h["nama_petugas_input"])
                        is_dirty_fixed = len(flags) > 0
                        if is_dirty_fixed:
                            record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_hdr_rows.append((
                            pk, batch_id, now_ts, no_dok, parsed_date, trx_ts, wh_clean,
                            _clean_code(h["kode_karyawan_petugas"]), nama_ptg,
                            st_clean or st_default, _clean_text(h["catatan"]),
                            is_dirty_fixed, ",".join(flags) if flags else None, h["updated_at"],
                        ))

                    elif trx_type == "booking":
                        exp_date, exp_dirty = _parse_date_flexible(h["tanggal_expired_booking"])
                        if exp_date is None:
                            exp_date = parsed_date
                        elif exp_dirty:
                            record_dirty(hdr_tbl, pk, "tanggal_expired_booking", "NORMALIZE_DATE", h["tanggal_expired_booking"], exp_date.isoformat(), flags)
                        nama_cust = _clean_name(h["nama_customer_input"])
                        if h["nama_customer_input"] and h["nama_customer_input"] != nama_cust:
                            record_dirty(hdr_tbl, pk, "nama_customer_input", "TRIM_COLLAPSE_CASING", h["nama_customer_input"], nama_cust, flags)
                        prio_clean, prio_changed = _apply_mapping(h["prioritas"], typo_maps.get("PRIORITAS", {}), "NORMAL")
                        if prio_changed:
                            record_dirty(hdr_tbl, pk, "prioritas", "MAP_TYPO_ATTR", h["prioritas"], prio_clean, flags)
                        is_dirty_fixed = len(flags) > 0
                        if is_dirty_fixed:
                            record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_hdr_rows.append((
                            pk, batch_id, now_ts, no_dok, parsed_date, exp_date, trx_ts, wh_clean,
                            _clean_code(h["kode_customer"]), nama_cust,
                            _clean_code(h["kode_karyawan_admin"]), st_clean or st_default,
                            prio_clean or "NORMAL", _clean_text(h["catatan"]),
                            is_dirty_fixed, ",".join(flags) if flags else None, h["updated_at"],
                        ))

                    elif trx_type == "sorting":
                        plat = _clean_plate(h["no_plat_target"])
                        if h["no_plat_target"] and h["no_plat_target"] != plat:
                            record_dirty(hdr_tbl, pk, "no_plat_target", "TRIM_COLLAPSE_CASING", h["no_plat_target"], plat, flags)
                        is_dirty_fixed = len(flags) > 0
                        if is_dirty_fixed:
                            record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_hdr_rows.append((
                            pk, batch_id, now_ts, no_dok, parsed_date, trx_ts, wh_clean,
                            _clean_code(h["no_booking_ref"]), _clean_code(h["kode_karyawan_sorter"]),
                            _clean_code(h["kode_kendaraan_target"]), plat,
                            _clean_code(h["zona_staging"]) or "STAGING-A", st_clean or st_default,
                            _clean_text(h["catatan"]), is_dirty_fixed, ",".join(flags) if flags else None, h["updated_at"],
                        ))

                    elif trx_type == "shipment":
                        eta_date, eta_dirty = _parse_date_flexible(h["tanggal_tiba_estimasi"])
                        if eta_date is None:
                            eta_date = parsed_date
                        elif eta_dirty:
                            record_dirty(hdr_tbl, pk, "tanggal_tiba_estimasi", "NORMALIZE_DATE", h["tanggal_tiba_estimasi"], eta_date.isoformat(), flags)
                        nama_cust = _clean_name(h["nama_customer_input"])
                        if h["nama_customer_input"] and h["nama_customer_input"] != nama_cust:
                            record_dirty(hdr_tbl, pk, "nama_customer_input", "TRIM_COLLAPSE_CASING", h["nama_customer_input"], nama_cust, flags)
                        plat = _clean_plate(h["no_plat_input"])
                        if h["no_plat_input"] and h["no_plat_input"] != plat:
                            record_dirty(hdr_tbl, pk, "no_plat_input", "TRIM_COLLAPSE_CASING", h["no_plat_input"], plat, flags)
                        ongkir = _parse_decimal_non_negative(h["ongkos_kirim"])
                        is_dirty_fixed = len(flags) > 0
                        if is_dirty_fixed:
                            record_rule(hdr_tbl, "HEADER_DIRTY_FIXED", "CLEANED", f"Header {hdr_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_hdr_rows.append((
                            pk, batch_id, now_ts, no_dok, parsed_date, eta_date, trx_ts, wh_clean,
                            _clean_code(h["kode_customer"]), nama_cust,
                            _clean_code(h["kode_kendaraan"]), plat,
                            _clean_code(h["kode_driver"]), _clean_name(h["nama_driver_input"]),
                            _clean_code(h["kode_karyawan_dispatcher"]), st_clean or st_default,
                            ongkir, _clean_text(h["catatan"]), is_dirty_fixed, ",".join(flags) if flags else None, h["updated_at"],
                        ))

                if clean_hdr_rows:
                    bulk_insert_duckdb(lake_conn, f"clean.{hdr_tbl}", clean_hdr_rows)

                # --- Proses Detail Transaksi ---
                clean_det_rows: list[tuple] = []
                header_doc_lookup = {h["_source_pk"]: _clean_code(h["no_dokumen"]) for h in raw_headers}

                for d in raw_details:
                    pk = d["_source_pk"]
                    hdr_id = d["header_id"]
                    no_dok_ref = header_doc_lookup.get(hdr_id)

                    if hdr_id not in accepted_header_pks:
                        reason = rejected_header_reasons.get(hdr_id, "Header induk tidak ditemukan atau ditolak")
                        record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "PARENT_HEADER_REJECTED", f"Header ditolak: {reason}")
                        continue

                    flags = []
                    sku_raw = d["sku"]
                    sku = _clean_code(sku_raw)
                    if not sku:
                        record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "MISSING_REQUIRED_FIELD", "Kolom wajib SKU kosong")
                        continue
                    if sku_raw != sku:
                        record_dirty(det_tbl, pk, "sku", "TRIM_COLLAPSE_CASING", sku_raw, sku, flags)
                    if sku not in valid_produk:
                        record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_MASTER_REF", f"SKU tidak ditemukan di master_produk: {sku}")
                        continue

                    loc_col = "kode_lokasi_asal" if trx_type in ("sorting", "shipment") else "kode_lokasi"
                    loc_raw = d[loc_col]
                    loc = _clean_code(loc_raw)
                    if not loc:
                        record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "MISSING_REQUIRED_FIELD", f"Kolom wajib {loc_col} kosong")
                        continue
                    if loc_raw != loc:
                        record_dirty(det_tbl, pk, loc_col, "TRIM_COLLAPSE_CASING", loc_raw, loc, flags)
                    if loc not in valid_lokasi:
                        record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_MASTER_REF", f"Kode lokasi tidak ditemukan di master_lokasi: {loc}")
                        continue

                    # Validasi satuan via mapping
                    satuan_raw = d["satuan"]
                    satuan_clean, sat_changed = _apply_mapping(satuan_raw, satuan_map, "PCS")
                    if sat_changed:
                        record_dirty(det_tbl, pk, "satuan", "NORMALIZE_UNIT", satuan_raw, satuan_clean, flags)

                    if trx_type == "inbound":
                        qty_val, qty_fixed, _ = _parse_decimal_positive(d["qty"])
                        if qty_val is None:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_QTY", f"Qty inbound tidak valid: {d['qty']}")
                            continue
                        if qty_fixed:
                            record_dirty(det_tbl, pk, "qty", "EXTRACT_NUMERIC_QTY", d["qty"], str(qty_val), flags)
                        kondisi, k_changed = _apply_mapping(d["kondisi_barang"], typo_maps.get("KONDISI", {}), "BAIK")
                        if k_changed:
                            record_dirty(det_tbl, pk, "kondisi_barang", "MAP_TYPO_ATTR", d["kondisi_barang"], kondisi, flags)
                        is_fixed = len(flags) > 0
                        if is_fixed:
                            record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_det_rows.append((
                            pk, batch_id, now_ts, hdr_id, d["line_no"], sku, loc,
                            qty_val, satuan_clean or "PCS", kondisi or "BAIK",
                            is_fixed, ",".join(flags) if flags else None, d["updated_at"],
                        ))

                    elif trx_type == "stock_opname":
                        qty_sis = _parse_decimal_non_negative(d["qty_sistem"], Decimal("0.00"))
                        qty_fis, qty_fixed, _ = _parse_decimal_positive(d["qty_fisik"])
                        if qty_fis is None:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_QTY", f"Qty fisik opname tidak valid: {d['qty_fisik']}")
                            continue
                        if qty_fixed:
                            record_dirty(det_tbl, pk, "qty_fisik", "EXTRACT_NUMERIC_QTY", d["qty_fisik"], str(qty_fis), flags)
                        is_fixed = len(flags) > 0
                        if is_fixed:
                            record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_det_rows.append((
                            pk, batch_id, now_ts, hdr_id, d["line_no"], sku, loc,
                            qty_sis, qty_fis, satuan_clean or "PCS", _clean_text(d["keterangan_selisih"]),
                            is_fixed, ",".join(flags) if flags else None, d["updated_at"],
                        ))

                    elif trx_type == "booking":
                        qty_val, qty_fixed, _ = _parse_decimal_positive(d["qty_booking"])
                        if qty_val is None:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_QTY", f"Qty booking tidak valid: {d['qty_booking']}")
                            continue
                        if qty_fixed:
                            record_dirty(det_tbl, pk, "qty_booking", "EXTRACT_NUMERIC_QTY", d["qty_booking"], str(qty_val), flags)
                        is_fixed = len(flags) > 0
                        if is_fixed:
                            record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_det_rows.append((
                            pk, batch_id, now_ts, hdr_id, d["line_no"], sku, loc,
                            qty_val, satuan_clean or "PCS",
                            is_fixed, ",".join(flags) if flags else None, d["updated_at"],
                        ))

                    elif trx_type == "sorting":
                        qty_val, qty_fixed, _ = _parse_decimal_positive(d["qty_sorted"])
                        if qty_val is None:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_QTY", f"Qty sorting tidak valid: {d['qty_sorted']}")
                            continue
                        if qty_fixed:
                            record_dirty(det_tbl, pk, "qty_sorted", "EXTRACT_NUMERIC_QTY", d["qty_sorted"], str(qty_val), flags)
                        berat = _parse_decimal_non_negative(d["berat_total_kg"], Decimal("1.000"))
                        qc, qc_changed = _apply_mapping(d["hasil_qc"], typo_maps.get("QC", {}), "LOLOS")
                        if qc_changed:
                            record_dirty(det_tbl, pk, "hasil_qc", "MAP_TYPO_ATTR", d["hasil_qc"], qc, flags)
                        is_fixed = len(flags) > 0
                        if is_fixed:
                            record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_det_rows.append((
                            pk, batch_id, now_ts, hdr_id, d["line_no"], sku, loc,
                            qty_val, satuan_clean or "PCS", _clean_code(d["no_koli"]), berat, qc or "LOLOS",
                            is_fixed, ",".join(flags) if flags else None, d["updated_at"],
                        ))

                    elif trx_type == "shipment":
                        qty_val, qty_fixed, _ = _parse_decimal_positive(d["qty_kirim"])
                        if qty_val is None:
                            record_reject(det_tbl, "DETAIL", pk, hdr_id, no_dok_ref, d, "INVALID_QTY", f"Qty shipment tidak valid: {d['qty_kirim']}")
                            continue
                        if qty_fixed:
                            record_dirty(det_tbl, pk, "qty_kirim", "EXTRACT_NUMERIC_QTY", d["qty_kirim"], str(qty_val), flags)
                        berat = _parse_decimal_non_negative(d["berat_kg"], Decimal("1.000"))
                        is_fixed = len(flags) > 0
                        if is_fixed:
                            record_rule(det_tbl, "DETAIL_DIRTY_FIXED", "CLEANED", f"Detail {det_tbl} diperbaiki dan masuk layer clean", 1)
                        clean_det_rows.append((
                            pk, batch_id, now_ts, hdr_id, d["line_no"], sku, loc,
                            qty_val, satuan_clean or "PCS", berat,
                            is_fixed, ",".join(flags) if flags else None, d["updated_at"],
                        ))

                if clean_det_rows:
                    bulk_insert_duckdb(lake_conn, f"clean.{det_tbl}", clean_det_rows)

                clean_counts[trx_type] = {
                    "raw_headers": len(raw_headers),
                    "clean_headers": len(clean_hdr_rows),
                    "raw_details": len(raw_details),
                    "clean_details": len(clean_det_rows),
                }

            # =================================================================
            # 3. BERSIHKAN 2 TABEL OPERASIONAL (KONTRAK PENYIMPANAN & PEMERIKSAAN)
            # =================================================================
            op_counts: dict[str, dict[str, int]] = {}

            # --- kontrak_penyimpanan ---
            raw_contracts = fetch_raw_active("kontrak_penyimpanan")
            seen_contracts: set[str] = set()
            clean_contract_rows: list[tuple] = []
            for r in raw_contracts:
                pk = r["_source_pk"]
                flags: list[str] = []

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
                bulk_insert_duckdb(lake_conn, "clean.kontrak_penyimpanan", clean_contract_rows)
            op_counts["kontrak_penyimpanan"] = {
                "raw_rows": len(raw_contracts),
                "clean_rows": len(clean_contract_rows),
            }

            # --- trx_pemeriksaan ---
            raw_inspections = fetch_raw_active("trx_pemeriksaan")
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
                bulk_insert_duckdb(lake_conn, "clean.trx_pemeriksaan", clean_inspection_rows)
            op_counts["trx_pemeriksaan"] = {
                "raw_rows": len(raw_inspections),
                "clean_rows": len(clean_inspection_rows),
            }

            # Simpan rejects, dirty_events, dan dq_log ke meta
            if rejects:
                bulk_insert_duckdb(lake_conn, "meta.dq_rejects", rejects)
            if dirty_events:
                bulk_insert_duckdb(lake_conn, "meta.dq_dirty_events", dirty_events)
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
            "transactions": clean_counts,
            "operational": op_counts,
            "total_rejected_rows": len(rejects),
            "total_dirty_attr_fixed": len(dirty_events),
        }
    finally:
        if own_conn and lake_conn is not None:
            lake_conn.close()
