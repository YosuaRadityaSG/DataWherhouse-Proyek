"""Layanan operasional gudang (real-time dari OLTP CockroachDB).

Fitur:
1. Master Produk      : pencarian & penambahan / perubahan produk titipan.
2. Stok per Item      : posisi stok setiap SKU di setiap gudang & lokasi rak.
3. Kapasitas Gudang   : utilisasi kapasitas gudang & rak + alokasi kontrak.
4. Kontrak Penyimpanan: tarif jasa simpan per bulan (default Rp 30.000.000), masa berlaku & tagihan.
5. Pengecekan Barang  : validasi otomatis + verifikasi petugas untuk setiap transaksi.

Rumus stok yang dipakai:
    Stok di Rak       = Total Masuk (Inbound) - Total Keluar (Shipment)       [min 0]
    Dibooking         = Total Booking aktif
    Sisa Kuota Booking= Total Masuk - Total Keluar - Total Booking aktif   (sama dengan validasi Booking di oltp_service)
Dokumen berstatus BATAL / CANCELLED dan baris is_deleted diabaikan.
"""

from __future__ import annotations

import calendar
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import io
import json
import re
import uuid
from typing import Any

from fastapi import HTTPException

from backend.oltp_service import (
    TRX_CRUD_SPEC,
    _extract_positive_qty_oltp,
    _open_oltp,
    _validate_trx_type,
    _validate_uuid,
)
from etl.config import PROJECT_ROOT
from scripts.dirty_generator import WIB
from scripts.simulate_changes import _load_masters_from_oltp

DEFAULT_TARIF_BULANAN = Decimal("30000000")
CANCEL_STATUSES = {"BATAL", "BTAL", "CANCELLED", "CANCLED", "DIBATALKAN"}

# Kolom kunci per jenis transaksi untuk pengecekan barang
CHECK_SPEC: dict[str, dict[str, Any]] = {
    "inbound": {"loc": "kode_lokasi", "qty": "qty", "party": ("kode_supplier", "supplier")},
    "booking": {"loc": "kode_lokasi", "qty": "qty_booking", "party": ("kode_customer", "customer")},
    "shipment": {"loc": "kode_lokasi_asal", "qty": "qty_kirim", "party": ("kode_customer", "customer"), "berat": "berat_kg"},
}

# Kolom referensi master opsional pada header (diperiksa bila diisi)
HEADER_REF_COLS: dict[str, str] = {
    "kode_karyawan_penerima": "karyawan",
    "kode_karyawan_admin": "karyawan",
    "kode_karyawan_dispatcher": "karyawan",
    "kode_kendaraan": "kendaraan",
    "kode_driver": "driver",
}

_EXTRA_TABLES_READY = False


# =============================================================================
# Utilitas umum
# =============================================================================


def _norm(val: Any) -> str:
    return str(val or "").strip().upper()


def _f(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _num(val: float, digits: int = 2) -> str:
    """Format angka gaya Indonesia: 1.234,5"""
    s = f"{val:,.{digits}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    if digits and "," in s:
        s = s.rstrip("0").rstrip(",")
    return s


def _today() -> date:
    return datetime.now(tz=WIB).date()


def _rows(cur) -> list[dict[str, Any]]:
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def ensure_extra_tables() -> None:
    """Membuat tabel kontrak_penyimpanan & trx_pemeriksaan bila belum ada (untuk database lama)."""
    global _EXTRA_TABLES_READY
    if _EXTRA_TABLES_READY:
        return
    conn = _open_oltp()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*)
                FROM information_schema.tables
                WHERE table_schema IN ('public', 'main')
                  AND table_name IN ('kontrak_penyimpanan', 'trx_pemeriksaan')
                """
            )
            row = cur.fetchone()
            if row and int(row[0]) >= 2:
                _EXTRA_TABLES_READY = True
                return
    except Exception:
        pass
    finally:
        conn.close()

    sql_text = (PROJECT_ROOT / "db" / "oltp" / "02_schema_operasional.sql").read_text(encoding="utf-8")
    statements = [
        s.strip()
        for s in sql_text.split(";")
        if s.strip() and not all(line.strip().startswith("--") or not line.strip() for line in s.strip().splitlines())
    ]
    conn = _open_oltp(force_admin=True)
    try:
        conn.autocommit = True
        for stmt in statements:
            conn.execute(stmt)
    finally:
        conn.close()
    _EXTRA_TABLES_READY = True


def _add_months(d: date, months: int) -> date:
    month_idx = d.month - 1 + months
    year = d.year + month_idx // 12
    month = month_idx % 12 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _parse_iso_date(val: Any, field: str) -> date:
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Format {field} harus YYYY-MM-DD: {val}") from exc


_DATE_FORMATS_ALT = ("%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%Y.%m.%d", "%d %b %Y", "%d %B %Y")


def _parse_any_date(val: Any) -> tuple[date | None, bool]:
    """Mengembalikan (tanggal, format_baku). format_baku=True bila YYYY-MM-DD."""
    s = str(val or "").strip()
    if not s:
        return None, False
    try:
        return date.fromisoformat(s[:10]), len(s) >= 10 and s[4] == "-"
    except ValueError:
        pass
    for fmt in _DATE_FORMATS_ALT:
        try:
            return datetime.strptime(s, fmt).date(), False
        except ValueError:
            continue
    return None, False


# =============================================================================
# Pergerakan stok (Inbound / Booking / Shipment) dari OLTP
# =============================================================================

_MOVEMENT_SQL = {
    "masuk": (
        "trx_inbound_header", "trx_inbound_detail", "d.kode_lokasi", "d.qty",
        "h.tanggal_inbound", "h.kode_warehouse", "h.status_dokumen",
    ),
    "booking": (
        "trx_booking_header", "trx_booking_detail", "d.kode_lokasi", "d.qty_booking",
        "h.tanggal_booking", "h.kode_warehouse", "h.status_booking",
    ),
    "keluar": (
        "trx_shipment_header", "trx_shipment_detail", "d.kode_lokasi_asal", "d.qty_kirim",
        "h.tanggal_berangkat", "h.kode_warehouse_asal", "h.status_shipment",
    ),
}


def _query_stock_summary(
    cur,
    sku_filter: str | None = None,
    exclude_header_id: str | None = None,
) -> dict[tuple[str, str], dict[str, float]]:
    """Agregasi stok langsung di SQL (memanfaatkan index STORING & Composite PK) agar cepat di >=1 juta baris."""
    agg: dict[tuple[str, str], dict[str, float]] = {}
    cancel_sql = ", ".join(f"'{s}'" for s in sorted(CANCEL_STATUSES))

    for kind, (htbl, dtbl, loc_col, qty_col, _date_col, _wh_col, st_col) in _MOVEMENT_SQL.items():
        params: list[Any] = []
        extra = ""
        if sku_filter:
            extra += " AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s"
            params.append(sku_filter)
        if exclude_header_id:
            extra += " AND h.id <> %s"
            params.append(exclude_header_id)

        cur.execute(
            f"""
            SELECT
                UPPER(TRIM(COALESCE(d.sku, ''))) AS sku,
                UPPER(TRIM(COALESCE({loc_col}, ''))) AS kode_lokasi,
                TRIM(COALESCE({qty_col}, '')) AS qty_raw,
                COUNT(*) AS cnt
            FROM {dtbl} d
            JOIN {htbl} h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND UPPER(TRIM(COALESCE({st_col}, ''))) NOT IN ({cancel_sql}){extra}
            GROUP BY 1, 2, 3
            """,
            params,
        )
        for sku_val, loc_val, qty_raw, cnt in cur.fetchall():
            if not sku_val or not loc_val:
                continue
            q = _extract_positive_qty_oltp(qty_raw)
            if q is None:
                continue
            slot = agg.setdefault((sku_val, loc_val), {"masuk": 0.0, "keluar": 0.0, "booking": 0.0})
            slot[kind] += float(q) * int(cnt)
    return agg


def _load_recent_movements(cur, sku_filter: str, limit: int = 30) -> list[dict[str, Any]]:
    """Mengambil riwayat pergerakan stok terbaru untuk 1 SKU (dibatasi LIMIT agar ringan pada 1 juta baris)."""
    out: list[dict[str, Any]] = []
    cancel_sql = ", ".join(f"'{s}'" for s in sorted(CANCEL_STATUSES))
    for kind, (htbl, dtbl, loc_col, qty_col, date_col, wh_col, st_col) in _MOVEMENT_SQL.items():
        cur.execute(
            f"""
            SELECT d.sku, {loc_col} AS kode_lokasi, {qty_col} AS qty, h.id AS header_id,
                   h.no_dokumen, {date_col} AS tanggal, {wh_col} AS kode_warehouse,
                   {st_col} AS status, h.updated_at
            FROM {dtbl} d
            JOIN {htbl} h ON d.header_id = h.id
            WHERE h.is_deleted = false
              AND d.is_deleted = false
              AND UPPER(TRIM(COALESCE(d.sku, ''))) = %s
              AND UPPER(TRIM(COALESCE({st_col}, ''))) NOT IN ({cancel_sql})
            ORDER BY h.updated_at DESC
            LIMIT %s
            """,
            (sku_filter, limit),
        )
        for r in _rows(cur):
            qty = _extract_positive_qty_oltp(r["qty"])
            if qty is None:
                continue
            out.append(
                {
                    "jenis": kind,
                    "sku": _norm(r["sku"]),
                    "kode_lokasi": _norm(r["kode_lokasi"]),
                    "qty": float(qty),
                    "header_id": str(r["header_id"]),
                    "no_dokumen": r["no_dokumen"],
                    "tanggal": r["tanggal"],
                    "kode_warehouse": _norm(r["kode_warehouse"]),
                    "status": r["status"],
                    "updated_at": r["updated_at"],
                }
            )
    return sorted(out, key=lambda m: m["updated_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:limit]


def _stok(slot: dict[str, float]) -> float:
    return max(slot["masuk"] - slot["keluar"], 0.0)


# =============================================================================
# 1. MASTER PRODUK
# =============================================================================


def _load_products(cur) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT p.id, p.sku, p.nama_produk, p.kode_kategori, p.satuan_standar, p.berat_kg,
               p.status_aktif, p.created_at, p.updated_at, k.nama_kategori
        FROM master_produk p
        LEFT JOIN master_kategori_produk k
               ON UPPER(TRIM(k.kode_kategori)) = UPPER(TRIM(p.kode_kategori)) AND k.is_deleted = false
        WHERE p.is_deleted = false
        ORDER BY p.sku
        """
    )
    return _rows(cur)


def _load_categories(cur) -> list[dict[str, Any]]:
    cur.execute(
        "SELECT kode_kategori, nama_kategori FROM master_kategori_produk WHERE is_deleted = false ORDER BY kode_kategori"
    )
    return _rows(cur)


def list_products(
    search: str | None = None,
    kategori: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    with _open_oltp() as conn, conn.cursor() as cur:
        products = _load_products(cur)
        categories = _load_categories(cur)
        stock = _query_stock_summary(cur)

    stok_by_sku: dict[str, dict[str, Any]] = {}
    for (sku, loc), slot in stock.items():
        s = stok_by_sku.setdefault(sku, {"stok": 0.0, "lokasi": 0})
        st = _stok(slot)
        s["stok"] += st
        if st > 0:
            s["lokasi"] += 1

    q = (search or "").strip().lower()
    kat = _norm(kategori)
    items = []
    for p in products:
        if kat and _norm(p["kode_kategori"]) != kat:
            continue
        if q and not any(q in str(p.get(c) or "").lower() for c in ("sku", "nama_produk", "kode_kategori", "nama_kategori")):
            continue
        s = stok_by_sku.get(_norm(p["sku"]), {"stok": 0.0, "lokasi": 0})
        items.append(
            {
                "id": str(p["id"]),
                "sku": p["sku"],
                "nama_produk": p["nama_produk"],
                "kode_kategori": p["kode_kategori"],
                "nama_kategori": p["nama_kategori"] or "-",
                "satuan_standar": p["satuan_standar"],
                "berat_kg": _f(p["berat_kg"]),
                "status_aktif": p["status_aktif"],
                "stok_total": s["stok"],
                "jumlah_lokasi": s["lokasi"],
                "updated_at": p["updated_at"],
            }
        )

    return {
        "total": len(items),
        "items": items[offset : offset + limit],
        "kategori": categories,
    }


def _next_sku(existing: list[str]) -> str:
    max_no = 0
    for sku in existing:
        m = re.match(r"^SKU-(\d+)$", _norm(sku))
        if m:
            max_no = max(max_no, int(m.group(1)))
    return f"SKU-{max_no + 1:04d}"


def create_product(data: dict[str, Any]) -> dict[str, Any]:
    now_ts = datetime.now(tz=timezone.utc)
    with _open_oltp() as conn, conn.cursor() as cur:
        products = _load_products(cur)
        categories = {_norm(c["kode_kategori"]) for c in _load_categories(cur)}
        existing = {_norm(p["sku"]) for p in products}

        sku = _norm(data.get("sku")) or _next_sku(list(existing))
        if sku in existing:
            raise HTTPException(status_code=409, detail=f"SKU {sku} sudah terdaftar. Gunakan SKU lain atau kosongkan agar dibuat otomatis.")
        kode_kat = _norm(data.get("kode_kategori"))
        if kode_kat not in categories:
            raise HTTPException(status_code=400, detail=f"Kategori {kode_kat} tidak ditemukan di master_kategori_produk.")
        nama_baru = str(data["nama_produk"]).strip()
        if any(_norm(p["nama_produk"]) == _norm(nama_baru) for p in products):
            raise HTTPException(status_code=409, detail=f"Produk dengan nama '{nama_baru}' sudah ada.")

        cur.execute(
            """
            INSERT INTO master_produk
                (id, sku, nama_produk, kode_kategori, satuan_standar, berat_kg, status_aktif,
                 created_at, updated_at, is_deleted)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, false)
            """,
            (
                str(uuid.uuid4()), sku, nama_baru, kode_kat, _norm(data.get("satuan_standar") or "PCS"),
                Decimal(str(round(float(data["berat_kg"]), 3))), data.get("status_aktif") or "AKTIF",
                now_ts, now_ts,
            ),
        )
        conn.commit()
    return {"created": True, "sku": sku}


def update_product(sku: str, data: dict[str, Any]) -> dict[str, Any]:
    sku_n = _norm(sku)
    now_ts = datetime.now(tz=timezone.utc)
    with _open_oltp() as conn, conn.cursor() as cur:
        categories = {_norm(c["kode_kategori"]) for c in _load_categories(cur)}
        kode_kat = _norm(data.get("kode_kategori"))
        if kode_kat not in categories:
            raise HTTPException(status_code=400, detail=f"Kategori {kode_kat} tidak ditemukan di master_kategori_produk.")
        cur.execute(
            "SELECT id FROM master_produk WHERE UPPER(TRIM(sku)) = %s AND is_deleted = false", (sku_n,)
        )
        found = cur.fetchall()
        if not found:
            raise HTTPException(status_code=404, detail=f"Produk {sku_n} tidak ditemukan")
        cur.execute(
            """
            UPDATE master_produk
            SET nama_produk = %s, kode_kategori = %s, satuan_standar = %s, berat_kg = %s,
                status_aktif = %s, updated_at = %s
            WHERE UPPER(TRIM(sku)) = %s AND is_deleted = false
            """,
            (
                str(data["nama_produk"]).strip(), kode_kat, _norm(data.get("satuan_standar") or "PCS"),
                Decimal(str(round(float(data["berat_kg"]), 3))), data.get("status_aktif") or "AKTIF",
                now_ts, sku_n,
            ),
        )
        conn.commit()
    return {"updated": True, "sku": sku_n}


# =============================================================================
# 2. STOK PER ITEM & LOKASI
# =============================================================================


def list_stock_items(search: str | None = None, kode_warehouse: str | None = None) -> dict[str, Any]:
    with _open_oltp() as conn, conn.cursor() as cur:
        products = _load_products(cur)
        masters = _load_masters_from_oltp(conn)
        stock = _query_stock_summary(cur)

    loc_wh = {_norm(l["kode_lokasi"]): _norm(l["kode_warehouse"]) for l in masters["master_lokasi"]}
    wh_filter = _norm(kode_warehouse)

    per_sku: dict[str, dict[str, Any]] = {}
    for (sku, loc), slot in stock.items():
        wh = loc_wh.get(loc, "TIDAK DIKENAL")
        if wh_filter and wh != wh_filter:
            continue
        s = per_sku.setdefault(sku, {"masuk": 0.0, "keluar": 0.0, "booking": 0.0, "stok": 0.0, "lokasi": set(), "gudang": set()})
        s["masuk"] += slot["masuk"]
        s["keluar"] += slot["keluar"]
        s["booking"] += slot["booking"]
        st = _stok(slot)
        s["stok"] += st
        if st > 0:
            s["lokasi"].add(loc)
            s["gudang"].add(wh)

    q = (search or "").strip().lower()
    items = []
    for p in products:
        if q and not any(q in str(p.get(c) or "").lower() for c in ("sku", "nama_produk", "kode_kategori", "nama_kategori")):
            continue
        s = per_sku.get(_norm(p["sku"]), {"masuk": 0.0, "keluar": 0.0, "booking": 0.0, "stok": 0.0, "lokasi": set(), "gudang": set()})
        items.append(
            {
                "sku": p["sku"],
                "nama_produk": p["nama_produk"],
                "nama_kategori": p["nama_kategori"] or p["kode_kategori"],
                "satuan_standar": p["satuan_standar"],
                "berat_kg": _f(p["berat_kg"]),
                "total_masuk": s["masuk"],
                "total_keluar": s["keluar"],
                "total_booking": s["booking"],
                "stok": s["stok"],
                "berat_stok_kg": round(s["stok"] * _f(p["berat_kg"]), 3),
                "jumlah_lokasi": len(s["lokasi"]),
                "gudang": sorted(s["gudang"]),
            }
        )
    items.sort(key=lambda x: (-x["stok"], x["sku"]))
    return {
        "total": len(items),
        "items": items,
        "summary": {
            "total_sku": len(items),
            "sku_ada_stok": sum(1 for i in items if i["stok"] > 0),
            "total_stok": sum(i["stok"] for i in items),
            "total_berat_kg": round(sum(i["berat_stok_kg"] for i in items), 3),
        },
    }


def get_stock_item_detail(sku: str) -> dict[str, Any]:
    sku_n = _norm(sku)
    with _open_oltp() as conn, conn.cursor() as cur:
        products = _load_products(cur)
        masters = _load_masters_from_oltp(conn)
        stock = _query_stock_summary(cur, sku_filter=sku_n)
        riwayat = _load_recent_movements(cur, sku_filter=sku_n, limit=30)

    product = next((p for p in products if _norm(p["sku"]) == sku_n), None)
    if not product:
        raise HTTPException(status_code=404, detail=f"Produk {sku_n} tidak ditemukan")

    loc_map = {_norm(l["kode_lokasi"]): l for l in masters["master_lokasi"]}
    wh_map = {_norm(w["kode_warehouse"]): w for w in masters["master_warehouse"]}
    berat = _f(product["berat_kg"])

    lokasi_rows = []
    per_wh: dict[str, dict[str, Any]] = {}
    for (_, loc), slot in stock.items():
        lm = loc_map.get(loc)
        wh = _norm(lm["kode_warehouse"]) if lm else "TIDAK DIKENAL"
        whm = wh_map.get(wh)
        raw_net = slot["masuk"] - slot["keluar"]
        st = _stok(slot)
        if not lm:
            status = "LOKASI TIDAK TERDAFTAR"
        elif raw_net < 0:
            status = "SELISIH (KELUAR > MASUK)"
        elif st > 0:
            status = "ADA STOK"
        else:
            status = "KOSONG"
        lokasi_rows.append(
            {
                "kode_lokasi": loc,
                "kode_warehouse": wh,
                "nama_warehouse": whm["nama_warehouse"] if whm else "-",
                "kota": whm["kota"] if whm else "-",
                "zona": lm["zona"] if lm else "-",
                "lorong": lm["lorong"] if lm else "-",
                "rak": lm["rak"] if lm else "-",
                "bin": lm["bin"] if lm else "-",
                "total_masuk": slot["masuk"],
                "total_keluar": slot["keluar"],
                "total_booking": slot["booking"],
                "stok": st,
                "berat_stok_kg": round(st * berat, 3),
                "sisa_kuota_booking": max(slot["masuk"] - slot["keluar"] - slot["booking"], 0.0),
                "status": status,
            }
        )
        w = per_wh.setdefault(
            wh,
            {
                "kode_warehouse": wh,
                "nama_warehouse": whm["nama_warehouse"] if whm else "-",
                "kota": whm["kota"] if whm else "-",
                "stok": 0.0,
                "berat_stok_kg": 0.0,
                "jumlah_lokasi": 0,
            },
        )
        w["stok"] += st
        w["berat_stok_kg"] = round(w["berat_stok_kg"] + st * berat, 3)
        if st > 0:
            w["jumlah_lokasi"] += 1

    lokasi_rows.sort(key=lambda r: (-r["stok"], r["kode_warehouse"], r["kode_lokasi"]))

    total_stok = sum(r["stok"] for r in lokasi_rows)
    return {
        "product": {
            "sku": product["sku"],
            "nama_produk": product["nama_produk"],
            "kode_kategori": product["kode_kategori"],
            "nama_kategori": product["nama_kategori"],
            "satuan_standar": product["satuan_standar"],
            "berat_kg": berat,
            "status_aktif": product["status_aktif"],
        },
        "summary": {
            "total_masuk": sum(r["total_masuk"] for r in lokasi_rows),
            "total_keluar": sum(r["total_keluar"] for r in lokasi_rows),
            "total_booking": sum(r["total_booking"] for r in lokasi_rows),
            "stok": total_stok,
            "berat_stok_kg": round(total_stok * berat, 3),
            "jumlah_lokasi": sum(1 for r in lokasi_rows if r["stok"] > 0),
            "jumlah_gudang": sum(1 for w in per_wh.values() if w["stok"] > 0),
        },
        "per_gudang": sorted(per_wh.values(), key=lambda w: -w["stok"]),
        "lokasi": lokasi_rows,
        "riwayat": [
            {k: m[k] for k in ("jenis", "no_dokumen", "tanggal", "kode_warehouse", "kode_lokasi", "qty", "status")}
            for m in riwayat
        ],
    }


# =============================================================================
# 3. KAPASITAS GUDANG
# =============================================================================


def _capacity_status(pct: float) -> str:
    if pct > 100:
        return "MELEBIHI KAPASITAS"
    if pct >= 90:
        return "PENUH"
    if pct >= 70:
        return "HAMPIR PENUH"
    return "AMAN"


def _load_contracts(cur) -> list[dict[str, Any]]:
    cur.execute("SELECT * FROM kontrak_penyimpanan WHERE is_deleted = false ORDER BY tanggal_mulai DESC")
    return _rows(cur)


def get_capacity_report(kode_warehouse: str | None = None) -> dict[str, Any]:
    ensure_extra_tables()
    with _open_oltp() as conn, conn.cursor() as cur:
        masters = _load_masters_from_oltp(conn)
        stock = _query_stock_summary(cur)
        contracts = [_enrich_contract(c) for c in _load_contracts(cur)]

    terpakai_loc: dict[str, float] = {}
    booking_loc: dict[str, float] = {}
    sku_loc: dict[str, int] = {}
    for (sku, loc), slot in stock.items():
        st = _stok(slot)
        terpakai_loc[loc] = terpakai_loc.get(loc, 0.0) + st
        booking_loc[loc] = booking_loc.get(loc, 0.0) + slot["booking"]
        if st > 0:
            sku_loc[loc] = sku_loc.get(loc, 0) + 1

    kontrak_wh: dict[str, dict[str, float]] = {}
    for c in contracts:
        if c["status_masa"] in ("AKTIF", "SEGERA BERAKHIR"):
            k = kontrak_wh.setdefault(_norm(c["kode_warehouse"]), {"unit": 0.0, "jumlah": 0, "pendapatan": 0.0})
            k["unit"] += c["kapasitas_unit"]
            k["jumlah"] += 1
            k["pendapatan"] += c["tarif_bulanan"]

    wh_filter = _norm(kode_warehouse)
    locations = []
    for l in masters["master_lokasi"]:
        loc = _norm(l["kode_lokasi"])
        wh = _norm(l["kode_warehouse"])
        if wh_filter and wh != wh_filter:
            continue
        kap = _f(l["kapasitas_unit"])
        used = terpakai_loc.get(loc, 0.0)
        pct = round(used / kap * 100, 1) if kap else 0.0
        locations.append(
            {
                "kode_lokasi": loc,
                "kode_warehouse": wh,
                "zona": l["zona"],
                "lorong": l["lorong"],
                "rak": l["rak"],
                "bin": l["bin"],
                "kapasitas_unit": kap,
                "terpakai_unit": used,
                "dibooking_unit": booking_loc.get(loc, 0.0),
                "sisa_unit": max(kap - used, 0.0),
                "jumlah_sku": sku_loc.get(loc, 0),
                "utilisasi_pct": pct,
                "status": _capacity_status(pct),
            }
        )

    warehouses = []
    for w in masters["master_warehouse"]:
        wh = _norm(w["kode_warehouse"])
        if wh_filter and wh != wh_filter:
            continue
        locs = [l for l in locations if l["kode_warehouse"] == wh]
        kap_total = _f(w["kapasitas_total"])
        used = sum(l["terpakai_unit"] for l in locs)
        pct = round(used / kap_total * 100, 1) if kap_total else 0.0
        k = kontrak_wh.get(wh, {"unit": 0.0, "jumlah": 0, "pendapatan": 0.0})
        warehouses.append(
            {
                "kode_warehouse": wh,
                "nama_warehouse": w["nama_warehouse"],
                "kota": w["kota"],
                "kapasitas_total": kap_total,
                "kapasitas_rak": sum(l["kapasitas_unit"] for l in locs),
                "terpakai_unit": used,
                "sisa_unit": max(kap_total - used, 0.0),
                "utilisasi_pct": pct,
                "status": _capacity_status(pct),
                "jumlah_lokasi": len(locs),
                "lokasi_penuh": sum(1 for l in locs if l["utilisasi_pct"] >= 90),
                "kapasitas_dikontrak": k["unit"],
                "sisa_bisa_dikontrak": max(kap_total - k["unit"], 0.0),
                "jumlah_kontrak_aktif": k["jumlah"],
                "pendapatan_bulanan": k["pendapatan"],
            }
        )

    kap_sum = sum(w["kapasitas_total"] for w in warehouses)
    used_sum = sum(w["terpakai_unit"] for w in warehouses)
    return {
        "summary": {
            "kapasitas_total": kap_sum,
            "terpakai_unit": used_sum,
            "sisa_unit": max(kap_sum - used_sum, 0.0),
            "utilisasi_pct": round(used_sum / kap_sum * 100, 1) if kap_sum else 0.0,
            "jumlah_gudang": len(warehouses),
            "lokasi_penuh": sum(1 for l in locations if l["utilisasi_pct"] >= 90),
            "jumlah_lokasi": len(locations),
        },
        "warehouses": warehouses,
        "locations": sorted(locations, key=lambda l: (l["kode_warehouse"], l["kode_lokasi"])),
    }


# =============================================================================
# 4. KONTRAK PENYIMPANAN (TARIF BULANAN & MASA BERLAKU)
# =============================================================================


def _billing_months(start: date, end: date) -> int:
    months = 0
    while _add_months(start, months) <= end:
        months += 1
    return months


def _enrich_contract(c: dict[str, Any], today: date | None = None, with_schedule: bool = False) -> dict[str, Any]:
    today = today or _today()
    start = _parse_iso_date(c["tanggal_mulai"], "tanggal_mulai")
    end = _parse_iso_date(c["tanggal_selesai"], "tanggal_selesai")
    tarif = _f(c["tarif_bulanan"])
    durasi = _billing_months(start, end)
    if today < start:
        berjalan = 0
    else:
        berjalan = min(_billing_months(start, min(today, end)), durasi)
    sisa_hari = (end - today).days

    if _norm(c.get("status_kontrak")) == "DIBATALKAN":
        status_masa = "DIBATALKAN"
    elif today < start:
        status_masa = "BELUM MULAI"
    elif today > end:
        status_masa = "BERAKHIR"
    elif sisa_hari <= 30:
        status_masa = "SEGERA BERAKHIR"
    else:
        status_masa = "AKTIF"

    out = {
        "id": str(c["id"]),
        "no_kontrak": c["no_kontrak"],
        "kode_customer": c["kode_customer"],
        "kode_warehouse": c["kode_warehouse"],
        "tanggal_mulai": start.isoformat(),
        "tanggal_selesai": end.isoformat(),
        "tarif_bulanan": tarif,
        "kapasitas_unit": int(c.get("kapasitas_unit") or 0),
        "status_kontrak": c.get("status_kontrak"),
        "catatan": c.get("catatan"),
        "durasi_bulan": durasi,
        "total_nilai": tarif * durasi,
        "bulan_berjalan": berjalan,
        "tagihan_berjalan": tarif * berjalan,
        "sisa_nilai": tarif * (durasi - berjalan),
        "sisa_hari": sisa_hari,
        "status_masa": status_masa,
        "updated_at": c.get("updated_at"),
    }
    if with_schedule:
        schedule = []
        for i in range(durasi):
            p_start = _add_months(start, i)
            p_end = min(_add_months(start, i + 1) - timedelta(days=1), end)
            schedule.append(
                {
                    "periode_ke": i + 1,
                    "mulai": p_start.isoformat(),
                    "selesai": p_end.isoformat(),
                    "jatuh_tempo": p_start.isoformat(),
                    "nominal": tarif,
                    "status": "SUDAH JATUH TEMPO" if p_start <= today else "AKAN DATANG",
                }
            )
        out["jadwal_tagihan"] = schedule
    return out


def _attach_contract_names(items: list[dict[str, Any]], masters: dict[str, list[dict]]) -> None:
    cust = {_norm(c["kode_customer"]): c["nama_customer"] for c in masters["master_customer"]}
    whs = {_norm(w["kode_warehouse"]): w for w in masters["master_warehouse"]}
    for it in items:
        it["nama_customer"] = cust.get(_norm(it["kode_customer"]), "-")
        w = whs.get(_norm(it["kode_warehouse"]))
        it["nama_warehouse"] = w["nama_warehouse"] if w else "-"
        it["kota"] = w["kota"] if w else "-"


def list_contracts(search: str | None = None, status: str | None = None, kode_warehouse: str | None = None) -> dict[str, Any]:
    ensure_extra_tables()
    with _open_oltp() as conn, conn.cursor() as cur:
        raw = _load_contracts(cur)
        masters = _load_masters_from_oltp(conn)
    items = [_enrich_contract(c) for c in raw]
    _attach_contract_names(items, masters)

    q = (search or "").strip().lower()
    st = _norm(status)
    wh = _norm(kode_warehouse)
    filtered = [
        it
        for it in items
        if (not q or any(q in str(it.get(k) or "").lower() for k in ("no_kontrak", "kode_customer", "nama_customer", "kode_warehouse", "catatan")))
        and (not st or it["status_masa"] == st)
        and (not wh or _norm(it["kode_warehouse"]) == wh)
    ]
    berjalan = [it for it in items if it["status_masa"] in ("AKTIF", "SEGERA BERAKHIR")]
    return {
        "total": len(filtered),
        "items": filtered,
        "summary": {
            "kontrak_aktif": len(berjalan),
            "segera_berakhir": sum(1 for it in items if it["status_masa"] == "SEGERA BERAKHIR"),
            "berakhir": sum(1 for it in items if it["status_masa"] == "BERAKHIR"),
            "pendapatan_bulanan": sum(it["tarif_bulanan"] for it in berjalan),
            "total_nilai_aktif": sum(it["total_nilai"] for it in berjalan),
            "sisa_nilai_aktif": sum(it["sisa_nilai"] for it in berjalan),
            "kapasitas_dikontrak": sum(it["kapasitas_unit"] for it in berjalan),
        },
        "default_tarif_bulanan": float(DEFAULT_TARIF_BULANAN),
    }


def get_contract(contract_id: str) -> dict[str, Any]:
    ensure_extra_tables()
    cid = _validate_uuid(contract_id)
    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM kontrak_penyimpanan WHERE id = %s AND is_deleted = false", (cid,))
        rows = _rows(cur)
        if not rows:
            raise HTTPException(status_code=404, detail="Kontrak tidak ditemukan")
        masters = _load_masters_from_oltp(conn)
    item = _enrich_contract(rows[0], with_schedule=True)
    _attach_contract_names([item], masters)
    return item


def _resolve_contract_dates(data: dict[str, Any]) -> tuple[date, date]:
    start = _parse_iso_date(data.get("tanggal_mulai"), "tanggal_mulai")
    if data.get("tanggal_selesai"):
        end = _parse_iso_date(data["tanggal_selesai"], "tanggal_selesai")
    elif data.get("durasi_bulan"):
        end = _add_months(start, int(data["durasi_bulan"])) - timedelta(days=1)
    else:
        raise HTTPException(status_code=400, detail="Isi tanggal_selesai atau durasi_bulan kontrak.")
    if end < start:
        raise HTTPException(status_code=400, detail="Tanggal selesai kontrak tidak boleh sebelum tanggal mulai.")
    return start, end


def _validate_contract_refs(cur, conn, data: dict[str, Any], exclude_id: str | None, start: date, end: date) -> None:
    masters = _load_masters_from_oltp(conn)
    if _norm(data["kode_customer"]) not in {_norm(c["kode_customer"]) for c in masters["master_customer"]}:
        raise HTTPException(status_code=400, detail=f"Customer {data['kode_customer']} tidak terdaftar.")
    wh_row = next((w for w in masters["master_warehouse"] if _norm(w["kode_warehouse"]) == _norm(data["kode_warehouse"])), None)
    if not wh_row:
        raise HTTPException(status_code=400, detail=f"Gudang {data['kode_warehouse']} tidak terdaftar.")

    unit = int(data.get("kapasitas_unit") or 0)
    if unit <= 0 or data.get("status_kontrak") == "DIBATALKAN":
        return
    # Kapasitas yang sudah dialokasikan kontrak lain yang masa berlakunya beririsan
    allocated = 0
    for c in _load_contracts(cur):
        if exclude_id and str(c["id"]) == exclude_id:
            continue
        if _norm(c["kode_warehouse"]) != _norm(data["kode_warehouse"]) or _norm(c["status_kontrak"]) == "DIBATALKAN":
            continue
        c_start = _parse_iso_date(c["tanggal_mulai"], "tanggal_mulai")
        c_end = _parse_iso_date(c["tanggal_selesai"], "tanggal_selesai")
        if c_start <= end and c_end >= start:
            allocated += int(c["kapasitas_unit"] or 0)
    kap = int(_f(wh_row["kapasitas_total"]))
    if allocated + unit > kap:
        def fmt(n: int) -> str:
            return f"{n:,}".replace(",", ".")

        raise HTTPException(
            status_code=409,
            detail=(
                f"Kapasitas gudang {wh_row['kode_warehouse']} tidak cukup untuk kontrak ini. "
                f"Kapasitas total: {fmt(kap)} unit, sudah dikontrak pada periode yang sama: {fmt(allocated)} unit, "
                f"sisa: {fmt(max(kap - allocated, 0))} unit, diminta: {fmt(unit)} unit."
            ),
        )


def create_contract(data: dict[str, Any]) -> dict[str, Any]:
    ensure_extra_tables()
    start, end = _resolve_contract_dates(data)
    now_ts = datetime.now(tz=timezone.utc)
    new_id = str(uuid.uuid4())
    with _open_oltp() as conn, conn.cursor() as cur:
        _validate_contract_refs(cur, conn, data, None, start, end)
        no_kontrak = (data.get("no_kontrak") or "").strip().upper()
        existing = {_norm(c["no_kontrak"]) for c in _load_contracts(cur)}
        if not no_kontrak:
            seq = len(existing) + 1
            no_kontrak = f"KTR-{start.strftime('%Y%m')}-{seq:04d}"
            while no_kontrak in existing:
                seq += 1
                no_kontrak = f"KTR-{start.strftime('%Y%m')}-{seq:04d}"
        elif no_kontrak in existing:
            raise HTTPException(status_code=409, detail=f"No. kontrak {no_kontrak} sudah dipakai.")
        cur.execute(
            """
            INSERT INTO kontrak_penyimpanan
                (id, no_kontrak, kode_customer, kode_warehouse, tanggal_mulai, tanggal_selesai,
                 tarif_bulanan, kapasitas_unit, status_kontrak, catatan, created_at, updated_at, is_deleted)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, false)
            """,
            (
                new_id, no_kontrak, _norm(data["kode_customer"]), _norm(data["kode_warehouse"]), start, end,
                Decimal(str(data.get("tarif_bulanan") or DEFAULT_TARIF_BULANAN)), int(data.get("kapasitas_unit") or 0),
                data.get("status_kontrak") or "AKTIF", data.get("catatan"), now_ts, now_ts,
            ),
        )
        conn.commit()
    return get_contract(new_id)


def update_contract(contract_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ensure_extra_tables()
    cid = _validate_uuid(contract_id)
    start, end = _resolve_contract_dates(data)
    now_ts = datetime.now(tz=timezone.utc)
    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, no_kontrak FROM kontrak_penyimpanan WHERE id = %s AND is_deleted = false", (cid,))
        rows = _rows(cur)
        if not rows:
            raise HTTPException(status_code=404, detail="Kontrak tidak ditemukan")
        _validate_contract_refs(cur, conn, data, cid, start, end)
        cur.execute(
            """
            UPDATE kontrak_penyimpanan
            SET kode_customer = %s, kode_warehouse = %s, tanggal_mulai = %s, tanggal_selesai = %s,
                tarif_bulanan = %s, kapasitas_unit = %s, status_kontrak = %s, catatan = %s, updated_at = %s
            WHERE id = %s
            """,
            (
                _norm(data["kode_customer"]), _norm(data["kode_warehouse"]), start, end,
                Decimal(str(data.get("tarif_bulanan") or DEFAULT_TARIF_BULANAN)), int(data.get("kapasitas_unit") or 0),
                data.get("status_kontrak") or "AKTIF", data.get("catatan"), now_ts, cid,
            ),
        )
        conn.commit()
    return get_contract(cid)


def delete_contract(contract_id: str) -> dict[str, Any]:
    ensure_extra_tables()
    cid = _validate_uuid(contract_id)
    now_ts = datetime.now(tz=timezone.utc)
    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM kontrak_penyimpanan WHERE id = %s AND is_deleted = false", (cid,))
        if not cur.fetchall():
            raise HTTPException(status_code=404, detail="Kontrak tidak ditemukan")
        cur.execute("UPDATE kontrak_penyimpanan SET is_deleted = true, updated_at = %s WHERE id = %s", (now_ts, cid))
        conn.commit()
    return {"deleted": True, "id": cid}


def seed_sample_contracts(conn, masters: dict[str, list[dict]], today: date | None = None) -> int:
    """Membuat contoh kontrak (dipakai seed_oltp.py) bila tabel kontrak masih kosong."""
    today = today or _today()
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM kontrak_penyimpanan WHERE is_deleted = false")
        if cur.fetchall()[0][0] > 0:
            return 0
        customers = masters["master_customer"][:6]
        warehouses = masters["master_warehouse"]
        now_ts = datetime.now(tz=timezone.utc)
        plans = [(-10, 12, 3000), (-11, 12, 2500), (-3, 6, 4000), (-2, 24, 5000), (-14, 12, 2000), (1, 12, 3500)]
        count = 0
        for i, (cust, (offset_m, durasi, unit)) in enumerate(zip(customers, plans)):
            wh = warehouses[i % len(warehouses)]
            start = _add_months(today.replace(day=1), offset_m)
            end = _add_months(start, durasi) - timedelta(days=1)
            cur.execute(
                """
                INSERT INTO kontrak_penyimpanan
                    (id, no_kontrak, kode_customer, kode_warehouse, tanggal_mulai, tanggal_selesai,
                     tarif_bulanan, kapasitas_unit, status_kontrak, catatan, created_at, updated_at, is_deleted)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'AKTIF', %s, %s, %s, false)
                """,
                (
                    str(uuid.uuid4()), f"KTR-{start.strftime('%Y%m')}-{i + 1:04d}", cust["kode_customer"],
                    wh["kode_warehouse"], start, end, DEFAULT_TARIF_BULANAN, unit,
                    f"Sewa ruang simpan {durasi} bulan untuk {cust['nama_customer']}", now_ts, now_ts,
                ),
            )
            count += 1
    return count


# =============================================================================
# 5. PENGECEKAN BARANG SETIAP TRANSAKSI
# =============================================================================

_RANK = {"OK": 0, "WARN": 1, "FAIL": 2}


def _chk(kode: str, label: str, status: str, pesan: str) -> dict[str, str]:
    return {"kode": kode, "label": label, "status": status, "pesan": pesan}


def _worst(checks: list[dict[str, str]]) -> str:
    worst = "OK"
    for c in checks:
        if _RANK[c["status"]] > _RANK[worst]:
            worst = c["status"]
    return worst


def _qty_check(raw: Any, label: str) -> tuple[dict[str, str], float | None]:
    s = str(raw if raw is not None else "").strip()
    if not s:
        return _chk("QTY", label, "FAIL", f"{label} kosong"), None
    try:
        val = float(Decimal(s.replace(",", ".")))
        if val <= 0:
            return _chk("QTY", label, "FAIL", f"{label} harus lebih dari 0 (tercatat: {s})"), None
        return _chk("QTY", label, "OK", f"{label} valid: {s}"), val
    except Exception:
        q = _extract_positive_qty_oltp(s)
        if q is not None:
            return _chk("QTY", label, "WARN", f"{label} bercampur teks satuan ('{s}'), terbaca {q}"), float(q)
        return _chk("QTY", label, "FAIL", f"{label} bukan angka valid: '{s}'"), None


def run_auto_check(
    conn,
    trx_type: str,
    header: dict[str, Any],
    details: list[dict[str, Any]],
    exclude_header_id: str | None = None,
) -> dict[str, Any]:
    """Validasi otomatis kelengkapan dokumen, referensi master, qty, satuan, stok, kapasitas & berat."""
    spec = _validate_trx_type(trx_type)
    cspec = CHECK_SPEC[trx_type]
    masters = _load_masters_from_oltp(conn)
    prod_map = {_norm(p["sku"]): p for p in masters["master_produk"]}
    loc_map = {_norm(l["kode_lokasi"]): l for l in masters["master_lokasi"]}
    ref_sets = {
        "warehouse": {_norm(w["kode_warehouse"]) for w in masters["master_warehouse"]},
        "supplier": {_norm(s["kode_supplier"]) for s in masters["master_supplier"]},
        "customer": {_norm(c["kode_customer"]) for c in masters["master_customer"]},
        "karyawan": {_norm(k["kode_karyawan"]) for k in masters["master_karyawan"]},
        "kendaraan": {_norm(k["kode_kendaraan"]) for k in masters["master_kendaraan"]},
        "driver": {_norm(d["kode_driver"]) for d in masters["master_driver"]},
    }

    with conn.cursor() as cur:
        stock_all = _query_stock_summary(cur)
        stock = _query_stock_summary(cur, exclude_header_id=exclude_header_id) if exclude_header_id else stock_all
        no_dok = _norm(header.get("no_dokumen"))
        dup_ids: list[str] = []
        if no_dok:
            cur.execute(
                f"SELECT id FROM {spec['header_table']} WHERE UPPER(TRIM(COALESCE(no_dokumen, ''))) = %s AND is_deleted = false",
                (no_dok,),
            )
            dup_ids = [str(r[0]) for r in cur.fetchall() if str(r[0]) != (exclude_header_id or "")]

    used_by_loc: dict[str, float] = {}
    for (sku, loc), slot in stock_all.items():
        used_by_loc[loc] = used_by_loc.get(loc, 0.0) + _stok(slot)

    # ---------------- Header ----------------
    hc: list[dict[str, str]] = []
    if not no_dok:
        hc.append(_chk("NO_DOKUMEN", "No. Dokumen", "FAIL", "No. dokumen kosong"))
    elif dup_ids:
        hc.append(_chk("NO_DOKUMEN", "No. Dokumen", "FAIL", f"No. dokumen {no_dok} sudah dipakai {len(dup_ids)} transaksi lain (duplikat)"))
    else:
        hc.append(_chk("NO_DOKUMEN", "No. Dokumen", "OK", f"{no_dok} unik"))

    tgl_raw = header.get(spec["date_col"])
    tgl, baku = _parse_any_date(tgl_raw)
    if tgl is None:
        hc.append(_chk("TANGGAL", "Tanggal", "FAIL", f"Tanggal tidak valid / kosong: '{tgl_raw or ''}'"))
    elif not baku:
        hc.append(_chk("TANGGAL", "Tanggal", "WARN", f"Format tanggal tidak baku '{tgl_raw}' (terbaca {tgl.isoformat()}); gunakan YYYY-MM-DD"))
    elif tgl > _today() + timedelta(days=60):
        hc.append(_chk("TANGGAL", "Tanggal", "WARN", f"Tanggal {tgl.isoformat()} terlalu jauh di masa depan"))
    else:
        hc.append(_chk("TANGGAL", "Tanggal", "OK", tgl.isoformat()))

    wh_hdr = _norm(header.get(spec["wh_col"]))
    if not wh_hdr:
        hc.append(_chk("GUDANG", "Gudang", "FAIL", "Kode gudang kosong"))
    elif wh_hdr not in ref_sets["warehouse"]:
        hc.append(_chk("GUDANG", "Gudang", "FAIL", f"Gudang {wh_hdr} tidak terdaftar"))
    else:
        hc.append(_chk("GUDANG", "Gudang", "OK", wh_hdr))

    if cspec["party"]:
        col, ref = cspec["party"]
        val = _norm(header.get(col))
        label = "Supplier / Penitip" if ref == "supplier" else "Customer"
        if not val:
            hc.append(_chk("MITRA", label, "WARN", f"Kode {label.lower()} kosong"))
        elif val not in ref_sets[ref]:
            hc.append(_chk("MITRA", label, "FAIL", f"{label} {val} tidak terdaftar"))
        else:
            hc.append(_chk("MITRA", label, "OK", val))

    for col, ref in HEADER_REF_COLS.items():
        if col in spec["header_cols"]:
            val = _norm(header.get(col))
            if val and val not in ref_sets[ref]:
                hc.append(_chk("REFERENSI", col.replace("_", " ").title(), "FAIL", f"{val} tidak terdaftar di master {ref}"))

    status_val = _norm(header.get(spec["status_col"]))
    if not status_val:
        hc.append(_chk("STATUS", "Status Dokumen", "WARN", "Status dokumen kosong"))
    elif status_val in CANCEL_STATUSES:
        hc.append(_chk("STATUS", "Status Dokumen", "WARN", f"Dokumen berstatus {status_val} (tidak mempengaruhi stok)"))
    else:
        hc.append(_chk("STATUS", "Status Dokumen", "OK", status_val))

    if not details:
        hc.append(_chk("DETAIL", "Detail Item", "FAIL", "Transaksi tidak memiliki detail barang"))

    # ---------------- Detail barang ----------------
    requested: dict[tuple[str, str], float] = {}
    items_out = []
    for idx, det in enumerate(details, start=1):
        checks: list[dict[str, str]] = []
        sku = _norm(det.get("sku"))
        loc = _norm(det.get(cspec["loc"]))
        prod = prod_map.get(sku)
        locm = loc_map.get(loc)

        if not sku:
            checks.append(_chk("SKU", "Barang (SKU)", "FAIL", "SKU kosong"))
        elif not prod:
            checks.append(_chk("SKU", "Barang (SKU)", "FAIL", f"SKU {sku} tidak terdaftar di master produk"))
        elif _norm(prod.get("status_aktif")) not in ("", "AKTIF"):
            checks.append(_chk("SKU", "Barang (SKU)", "WARN", f"{sku} — {prod['nama_produk']} berstatus {prod['status_aktif']}"))
        else:
            checks.append(_chk("SKU", "Barang (SKU)", "OK", f"{sku} — {prod['nama_produk']}"))

        if not loc:
            checks.append(_chk("LOKASI", "Lokasi Rak", "FAIL", "Kode lokasi kosong"))
        elif not locm:
            checks.append(_chk("LOKASI", "Lokasi Rak", "FAIL", f"Lokasi {loc} tidak terdaftar"))
        elif wh_hdr and _norm(locm["kode_warehouse"]) != wh_hdr:
            checks.append(_chk("LOKASI", "Lokasi Rak", "FAIL", f"Lokasi {loc} milik gudang {locm['kode_warehouse']}, bukan {wh_hdr}"))
        else:
            checks.append(_chk("LOKASI", "Lokasi Rak", "OK", f"{loc} ({locm['zona']} / {locm['rak']})"))

        qty_label = {"inbound": "Qty Masuk", "booking": "Qty Booking", "shipment": "Qty Kirim"}[trx_type]
        q_chk, qty = _qty_check(det.get(cspec["qty"]), qty_label)
        checks.append(q_chk)

        satuan = _norm(det.get("satuan"))
        if prod:
            std = _norm(prod.get("satuan_standar"))
            if not satuan:
                checks.append(_chk("SATUAN", "Satuan", "WARN", f"Satuan kosong (standar: {std})"))
            elif satuan != std:
                checks.append(_chk("SATUAN", "Satuan", "WARN", f"Satuan {satuan} berbeda dari satuan standar {std}"))
            else:
                checks.append(_chk("SATUAN", "Satuan", "OK", satuan))

        key = (sku, loc)
        slot = stock.get(key, {"masuk": 0.0, "keluar": 0.0, "booking": 0.0})
        if qty is not None and prod and locm:
            prev_req = requested.get(key, 0.0)
            requested[key] = prev_req + qty
            total_req = requested[key]
            if trx_type == "booking":
                avail = slot["masuk"] - slot["keluar"] - slot["booking"]
                if slot["masuk"] <= 0:
                    checks.append(_chk("STOK", "Ketersediaan Stok", "FAIL", f"Belum ada barang masuk untuk {sku} di {loc}"))
                elif total_req > avail:
                    info = f"sudah overbooking {_num(-avail)}" if avail < 0 else f"tersedia {_num(avail)}"
                    checks.append(_chk("STOK", "Ketersediaan Stok", "FAIL", f"Stok untuk booking tidak cukup ({info}), diminta {_num(total_req)}"))
                else:
                    checks.append(_chk("STOK", "Ketersediaan Stok", "OK", f"Tersedia {_num(avail)}, diminta {_num(total_req)}"))
            elif trx_type == "shipment":
                avail = _stok(slot)
                if total_req > avail:
                    checks.append(_chk("STOK", "Stok di Rak", "FAIL", f"Stok di rak {_num(avail)}, akan diproses {_num(total_req)}"))
                else:
                    checks.append(_chk("STOK", "Stok di Rak", "OK", f"Stok di rak {_num(avail)}, diproses {_num(total_req)}"))
            elif trx_type == "inbound":
                kap = _f(locm.get("kapasitas_unit"))
                used = used_by_loc.get(loc, 0.0)
                if kap and exclude_header_id is None and used + total_req > kap:
                    checks.append(_chk("KAPASITAS", "Kapasitas Rak", "WARN", f"Rak terisi {_num(used)}/{_num(kap)} unit; tambah {_num(total_req)} melebihi kapasitas"))
                elif kap and exclude_header_id is not None and used > kap:
                    checks.append(_chk("KAPASITAS", "Kapasitas Rak", "WARN", f"Rak terisi {_num(used)}/{_num(kap)} unit (melebihi kapasitas rak)"))
                elif kap:
                    checks.append(_chk("KAPASITAS", "Kapasitas Rak", "OK", f"Rak terisi {_num(used)}/{_num(kap)} unit"))

        if cspec.get("berat") and qty is not None and prod:
            raw_b = det.get(cspec["berat"])
            expected = qty * _f(prod.get("berat_kg"))
            try:
                b_val = float(str(raw_b).replace(",", ".")) if raw_b not in (None, "") else None
            except ValueError:
                b_val = None
            if b_val is None:
                checks.append(_chk("BERAT", "Berat (Kg)", "WARN", f"Berat kosong/tidak valid; estimasi {_num(expected)} kg"))
            elif expected and abs(b_val - expected) / expected > 0.2:
                checks.append(_chk("BERAT", "Berat (Kg)", "WARN", f"Berat {_num(b_val)} kg menyimpang >20% dari estimasi {_num(expected)} kg"))
            else:
                checks.append(_chk("BERAT", "Berat (Kg)", "OK", f"{_num(b_val)} kg (estimasi {_num(expected)} kg)"))

        if trx_type == "inbound":
            kondisi = _norm(det.get("kondisi_barang"))
            if kondisi and kondisi != "BAIK":
                checks.append(_chk("KONDISI", "Kondisi Barang", "WARN", f"Kondisi barang: {kondisi}"))

        items_out.append(
            {
                "line_no": int(det.get("line_no") or idx),
                "sku": sku or "-",
                "nama_produk": prod["nama_produk"] if prod else "-",
                "kode_lokasi": loc or "-",
                "qty": det.get(cspec["qty"]),
                "satuan": det.get("satuan"),
                "status": _worst(checks),
                "checks": checks,
            }
        )

    all_checks = hc + [c for it in items_out for c in it["checks"]]
    worst = _worst(all_checks)
    return {
        "trx_type": trx_type,
        "no_dokumen": header.get("no_dokumen"),
        "status": {"OK": "LOLOS", "WARN": "PERLU PERHATIAN", "FAIL": "GAGAL"}[worst],
        "summary": {
            "ok": sum(1 for c in all_checks if c["status"] == "OK"),
            "warn": sum(1 for c in all_checks if c["status"] == "WARN"),
            "fail": sum(1 for c in all_checks if c["status"] == "FAIL"),
            "item_total": len(items_out),
            "item_bermasalah": sum(1 for it in items_out if it["status"] == "FAIL"),
        },
        "header_checks": hc,
        "items": items_out,
    }


def preview_check(trx_type: str, header: dict[str, Any], details: list[dict[str, Any]], header_id: str | None = None) -> dict[str, Any]:
    """Pengecekan barang untuk draft transaksi (sebelum disimpan)."""
    exclude = _validate_uuid(header_id) if header_id else None
    with _open_oltp() as conn:
        return run_auto_check(conn, trx_type, header, details, exclude_header_id=exclude)


def _load_trx(conn, trx_type: str, header_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec = _validate_trx_type(trx_type)
    with conn.cursor() as cur:
        cur.execute(f"SELECT * FROM {spec['header_table']} WHERE id = %s AND is_deleted = false", (header_id,))
        hdr = _rows(cur)
        if not hdr:
            raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")
        cur.execute(
            f"SELECT * FROM {spec['detail_table']} WHERE header_id = %s AND is_deleted = false ORDER BY line_no ASC",
            (header_id,),
        )
        return hdr[0], _rows(cur)


def _check_history(cur, trx_type: str, header_id: str) -> list[dict[str, Any]]:
    cur.execute(
        """
        SELECT id, hasil, hasil_otomatis, diperiksa_oleh, catatan, detail_json, diperiksa_at
        FROM trx_pemeriksaan
        WHERE trx_type = %s AND header_id = %s AND is_deleted = false
        ORDER BY diperiksa_at DESC
        """,
        (trx_type, header_id),
    )
    out = []
    for r in _rows(cur):
        r["id"] = str(r["id"])
        try:
            r["items"] = json.loads(r.pop("detail_json") or "[]")
        except ValueError:
            r["items"] = []
        out.append(r)
    return out


def get_transaction_check(trx_type: str, header_id: str) -> dict[str, Any]:
    ensure_extra_tables()
    _validate_trx_type(trx_type)
    hid = _validate_uuid(header_id)
    with _open_oltp() as conn:
        header, details = _load_trx(conn, trx_type, hid)
        result = run_auto_check(conn, trx_type, header, details, exclude_header_id=hid)
        with conn.cursor() as cur:
            result["riwayat"] = _check_history(cur, trx_type, hid)
    result["header_id"] = hid
    result["header"] = header
    return result


def submit_transaction_check(trx_type: str, header_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ensure_extra_tables()
    _validate_trx_type(trx_type)
    hid = _validate_uuid(header_id)
    now_ts = datetime.now(tz=timezone.utc)
    with _open_oltp() as conn:
        header, details = _load_trx(conn, trx_type, hid)
        auto = run_auto_check(conn, trx_type, header, details, exclude_header_id=hid)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO trx_pemeriksaan
                    (id, trx_type, header_id, no_dokumen, hasil, hasil_otomatis, diperiksa_oleh, catatan,
                     detail_json, diperiksa_at, created_at, updated_at, is_deleted)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, false)
                """,
                (
                    str(uuid.uuid4()), trx_type, hid, header.get("no_dokumen"), data["hasil"], auto["status"],
                    data["diperiksa_oleh"].strip(), data.get("catatan"),
                    json.dumps(data.get("items") or []), now_ts, now_ts, now_ts,
                ),
            )
        conn.commit()
    return get_transaction_check(trx_type, hid)


def attach_check_status(cur, trx_type: str, items: list[dict[str, Any]]) -> None:
    """Menambahkan status pengecekan terakhir ke daftar transaksi (dipakai list_transactions)."""
    ids = [str(it["id"]) for it in items]
    for it in items:
        it["cek_hasil"] = None
        it["cek_at"] = None
        it["cek_oleh"] = None
    if not ids:
        return
    placeholders = ", ".join(["%s"] * len(ids))
    cur.execute(
        f"""
        SELECT header_id, hasil, diperiksa_at, diperiksa_oleh
        FROM trx_pemeriksaan
        WHERE trx_type = %s AND is_deleted = false AND header_id IN ({placeholders})
        """,
        [trx_type] + ids,
    )
    latest: dict[str, tuple] = {}
    for hid, hasil, at, oleh in cur.fetchall():
        if hid not in latest or at > latest[hid][1]:
            latest[hid] = (hasil, at, oleh)
    for it in items:
        rec = latest.get(str(it["id"]))
        if rec:
            it["cek_hasil"], it["cek_at"], it["cek_oleh"] = rec


def get_checks_overview(limit: int = 50) -> dict[str, Any]:
    ensure_extra_tables()
    per_type = []
    with _open_oltp() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, trx_type, header_id, no_dokumen, hasil, hasil_otomatis, diperiksa_oleh, catatan, diperiksa_at
            FROM trx_pemeriksaan WHERE is_deleted = false
            """
        )
        all_checks = [c for c in _rows(cur) if c["trx_type"] in TRX_CRUD_SPEC]
        for trx_type, spec in TRX_CRUD_SPEC.items():
            cur.execute(f"SELECT COUNT(*) FROM {spec['header_table']} WHERE is_deleted = false")
            total_trx = int(cur.fetchone()[0])

            trx_checks = [c for c in all_checks if c["trx_type"] == trx_type]
            cand_ids = sorted({c["header_id"] for c in trx_checks if c["header_id"]})
            active_checked: set[str] = set()
            if cand_ids:
                ph = ", ".join(["%s"] * len(cand_ids))
                cur.execute(
                    f"SELECT id FROM {spec['header_table']} WHERE is_deleted = false AND id IN ({ph})",
                    tuple(cand_ids),
                )
                active_checked = {str(r[0]) for r in cur.fetchall()}

            latest: dict[str, dict[str, Any]] = {}
            for c in trx_checks:
                if c["header_id"] not in active_checked:
                    continue
                if c["header_id"] not in latest or c["diperiksa_at"] > latest[c["header_id"]]["diperiksa_at"]:
                    latest[c["header_id"]] = c
            sesuai = sum(1 for c in latest.values() if c["hasil"] == "SESUAI")
            per_type.append(
                {
                    "trx_type": trx_type,
                    "total_transaksi": total_trx,
                    "sudah_dicek": len(latest),
                    "belum_dicek": max(total_trx - len(latest), 0),
                    "sesuai": sesuai,
                    "tidak_sesuai": len(latest) - sesuai,
                }
            )
    recent = sorted(all_checks, key=lambda c: c["diperiksa_at"], reverse=True)[:limit]
    for r in recent:
        r["id"] = str(r["id"])
    return {
        "per_transaksi": per_type,
        "riwayat": recent,
        "summary": {
            "total_pemeriksaan": len(all_checks),
            "sesuai": sum(1 for c in all_checks if c["hasil"] == "SESUAI"),
            "tidak_sesuai": sum(1 for c in all_checks if c["hasil"] == "TIDAK_SESUAI"),
            "belum_dicek": sum(p["belum_dicek"] for p in per_type),
        },
    }


def seed_sample_inspections(
    conn,
    transactions: dict[str, dict[str, Any]],
    masters: dict[str, list[dict]],
) -> int:
    """Membuat contoh pemeriksaan barang (1 per jenis transaksi) untuk seed_oltp.py bila tabel kosong."""
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM trx_pemeriksaan WHERE is_deleted = false")
        if cur.fetchall()[0][0] > 0:
            return 0
        karyawan = masters.get("master_karyawan") or []
        now_ts = datetime.now(tz=timezone.utc)
        count = 0
        for idx, (trx_type, bundle) in enumerate(transactions.items()):
            headers = bundle.get("headers") or []
            details = bundle.get("details") or []
            if not headers:
                continue
            # Pilih header bersih pertama yang punya no_dokumen standar
            target_h = next((h for h in headers if (h.get("no_dokumen") or "").strip()), headers[0])
            h_id = str(target_h["id"])
            h_dets = [d for d in details if str(d.get("header_id")) == h_id]
            petugas = karyawan[idx % len(karyawan)]["nama_karyawan"] if karyawan else "Petugas Gudang"
            items_payload = [
                {
                    "line_no": int(d.get("line_no") or (i + 1)),
                    "qty_diperiksa": str(d.get(CHECK_SPEC[trx_type]["qty"]) or ""),
                    "sesuai": True,
                }
                for i, d in enumerate(h_dets)
            ]
            cur.execute(
                """
                INSERT INTO trx_pemeriksaan
                    (id, trx_type, header_id, no_dokumen, hasil, hasil_otomatis, diperiksa_oleh,
                     catatan, detail_json, diperiksa_at, created_at, updated_at, is_deleted)
                VALUES (%s, %s, %s, %s, 'SESUAI', 'LOLOS', %s, %s, %s, %s, %s, %s, false)
                """,
                (
                    str(uuid.uuid4()), trx_type, h_id, target_h.get("no_dokumen"),
                    petugas, f"Verifikasi awal contoh dokumen {trx_type}",
                    json.dumps(items_payload), now_ts, now_ts, now_ts,
                ),
            )
            count += 1
    return count


# =============================================================================
# 6. EXPORT CSV LAPORAN OPERASIONAL (Kapasitas, Stok Item, Kontrak)
# =============================================================================


def _dicts_to_csv(columns: list[str], rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for row in rows:
        out_row = []
        for col in columns:
            val = row.get(col)
            if isinstance(val, list):
                out_row.append("; ".join(str(v) for v in val))
            else:
                out_row.append("" if val is None else val)
        writer.writerow(out_row)
    return buf.getvalue()


def export_capacity_csv(kode_warehouse: str | None = None) -> str:
    data = get_capacity_report(kode_warehouse=kode_warehouse)
    wh_names = {w["kode_warehouse"]: w["nama_warehouse"] for w in data["warehouses"]}
    rows = [
        {**loc, "nama_warehouse": wh_names.get(loc["kode_warehouse"], "-")}
        for loc in data["locations"]
    ]
    cols = [
        "kode_warehouse", "nama_warehouse", "kode_lokasi", "zona", "lorong", "rak", "bin",
        "kapasitas_unit", "terpakai_unit", "dibooking_unit", "sisa_unit",
        "jumlah_sku", "utilisasi_pct", "status",
    ]
    return _dicts_to_csv(cols, rows)


def export_stock_items_csv(search: str | None = None, kode_warehouse: str | None = None) -> str:
    data = list_stock_items(search=search, kode_warehouse=kode_warehouse)
    cols = [
        "sku", "nama_produk", "nama_kategori", "satuan_standar", "berat_kg",
        "total_masuk", "total_keluar", "total_booking", "stok", "berat_stok_kg",
        "jumlah_lokasi", "gudang",
    ]
    return _dicts_to_csv(cols, data["items"])


def export_contracts_csv(
    search: str | None = None,
    status: str | None = None,
    kode_warehouse: str | None = None,
) -> str:
    data = list_contracts(search=search, status=status, kode_warehouse=kode_warehouse)
    cols = [
        "no_kontrak", "kode_customer", "nama_customer", "kode_warehouse", "nama_warehouse",
        "tanggal_mulai", "tanggal_selesai", "durasi_bulan", "tarif_bulanan", "total_nilai",
        "bulan_berjalan", "tagihan_berjalan", "sisa_nilai", "kapasitas_unit", "status_masa", "catatan",
    ]
    return _dicts_to_csv(cols, data["items"])
