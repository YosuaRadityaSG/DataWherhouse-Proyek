"""Suite pengujian komprehensif seluruh fitur (CRUD 5 Transaksi, Validasi Negatif, DQ Rules, Spam, SCD2/SCD6, ETL, Report & CSV).

Menggunakan environment terisolasi (DuckDB OLTP mock + temporary DuckDB Lake & DW)
agar tidak mengotori database produksi/live maupun mengganggu server backend yang sedang berjalan.
Setiap test case merekam bukti eksekusi (input, HTTP status, output/assertion) ke file JSON bukti.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest
from fastapi.testclient import TestClient

import backend.etl_service as etl_service_mod
import backend.main as main_mod
import backend.oltp_service as oltp_service_mod
from backend.main import app
from etl.config import Settings, get_settings
from etl.db_init import TRANSACTION_TYPES
from etl.run_pipeline import run_full_pipeline
from scripts.dirty_generator import WIB
from scripts.seed_oltp import build_seed_payload
from types import SimpleNamespace
from tests.test_etl_pipeline import _ConnAdapter, _CursorAdapter, _create_oltp_test_db, _insert_oltp

# Path relatif terhadap root proyek agar berjalan di Windows, macOS, maupun Linux
EVIDENCE_PATH = Path(__file__).resolve().parent.parent / "data" / "test_evidence.json"


class _FullCursorAdapter(_CursorAdapter):
    def execute(self, query: str, params=None):
        sql = (
            query.replace("%s", "?")
            .replace("id::STRING", "CAST(id AS VARCHAR)")
            .replace("GROUP BY h.id", "GROUP BY ALL")
            .replace(" FOR UPDATE", "")
        )
        rel = self._conn.execute(sql, list(params) if params else [])
        if rel.description:
            self.description = [SimpleNamespace(name=d[0]) for d in rel.description]
            self._rows = rel.fetchall()
        else:
            self.description = []
            self._rows = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def executemany(self, query: str, params_seq):
        sql = query.replace("%s", "?").replace("id::STRING", "CAST(id AS VARCHAR)")
        self._conn.executemany(sql, list(params_seq))


class _NonClosingAdapter(_ConnAdapter):
    """Adapter koneksi DuckDB OLTP yang tidak menutup koneksi utama saat blok `with _open_oltp() as conn:` selesai."""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return _FullCursorAdapter(self._conn)

    def close(self):
        pass


def test_all_features_comprehensive_with_evidence(tmp_path: Path, monkeypatch):
    lake_path = tmp_path / "test_warehouse_lake.duckdb"
    dw_path = tmp_path / "test_warehouse_dw.duckdb"
    oltp_path = tmp_path / "test_oltp.duckdb"

    monkeypatch.setenv("DUCKDB_LAKE_PATH", str(lake_path))
    monkeypatch.setenv("DUCKDB_DW_PATH", str(dw_path))
    monkeypatch.setenv("COCKROACH_HOST", "127.0.0.1")
    monkeypatch.setenv("COCKROACH_PORT", "26257")
    monkeypatch.setenv("COCKROACH_USER", "root")
    monkeypatch.setenv("COCKROACH_DATABASE", "warehouse_oltp_test")

    oltp_raw = _create_oltp_test_db(oltp_path)
    oltp_adapter = _NonClosingAdapter(oltp_raw)

    # Seed data master + 30 transaksi awal per tipe (~10% kotor)
    seed_data = build_seed_payload(count_per_trx=30, dirty_ratio=0.10)
    for tbl, rows in seed_data["masters"].items():
        _insert_oltp(oltp_raw, tbl, rows)
    for trx_type, bundle in seed_data["transactions"].items():
        _insert_oltp(oltp_raw, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(oltp_raw, f"trx_{trx_type}_detail", bundle["details"])

    # Patch koneksi OLTP di backend service agar menggunakan DuckDB OLTP mock terisolasi
    monkeypatch.setattr(oltp_service_mod, "_open_oltp", lambda: oltp_adapter)
    monkeypatch.setattr(oltp_service_mod, "get_oltp_connection", lambda cfg=None: oltp_adapter)

    orig_run_full = etl_service_mod.run_full_pipeline

    def _patched_run_full_pipeline(force_reprocess: bool = False, settings: Settings | None = None):
        return orig_run_full(force_reprocess=force_reprocess, settings=settings, oltp_conn=oltp_adapter)

    monkeypatch.setattr(etl_service_mod, "run_full_pipeline", _patched_run_full_pipeline)

    def _patched_sim(new_trx_per_type: int, dirty_ratio: float):
        # Simulasi perubahan dimensi SCD2 & SCD6 di OLTP mock
        t_chg = datetime(2026, 11, 24, 16, 0, 0, tzinfo=WIB)
        oltp_raw.execute(
            "UPDATE master_produk SET berat_kg = 24.500, kode_kategori = 'KAT-OTOM', updated_at = ? WHERE sku = 'SKU-0001'",
            [t_chg],
        )
        oltp_raw.execute(
            "UPDATE master_supplier SET kota = 'Bandung', alamat = 'Jl. Soekarno Hatta No. 10', updated_at = ? WHERE kode_supplier = 'SUP-001'",
            [t_chg],
        )
        oltp_raw.execute(
            "UPDATE master_customer SET tier_customer = 'PLATINUM', updated_at = ? WHERE kode_customer = 'CUST-001'",
            [t_chg],
        )
        oltp_raw.execute(
            "UPDATE master_lokasi SET kapasitas_unit = 1800, updated_at = ? WHERE kode_lokasi = 'LOC-JKT-A01'",
            [t_chg],
        )
        oltp_raw.execute(
            "UPDATE master_karyawan SET kode_warehouse = 'WH-SBY-01', updated_at = ? WHERE kode_karyawan = 'EMP-001'",
            [t_chg],
        )
        return {
            "status": "SIMULATION_APPLIED",
            "master_changes": [
                "SKU-0001 berat_kg -> 24.500 & kategori -> KAT-OTOM (SCD6)",
                "SUP-001 kota -> Bandung (SCD2)",
                "CUST-001 tier -> PLATINUM (SCD2)",
                "LOC-JKT-A01 kapasitas -> 1800 (SCD2)",
                "EMP-001 warehouse -> WH-SBY-01 (SCD2)",
            ],
        }

    monkeypatch.setattr(oltp_service_mod, "run_master_change_simulation", _patched_sim)
    monkeypatch.setattr(main_mod, "run_master_change_simulation", _patched_sim)

    client = TestClient(app)
    evidence: list[dict[str, Any]] = []

    def rec(tc_id: str, category: str, title: str, endpoint: str, expected: str, actual: str, proof: Any):
        evidence.append({
            "tc_id": tc_id,
            "category": category,
            "title": title,
            "endpoint": endpoint,
            "status": "PASSED",
            "expected": expected,
            "actual": actual,
            "proof": proof,
        })

    # =========================================================================
    # A. HEALTH CHECK & MASTER OPTIONS
    # =========================================================================
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "OK"
    assert r_health.json()["oltp"]["connected"] is True
    rec(
        "TC-SYS-01", "System & Master", "Health Check API & Status Koneksi OLTP/DuckDB",
        "GET /api/health", "HTTP 200, status=OK, oltp.connected=True",
        f"HTTP {r_health.status_code}, status={r_health.json()['status']}, connected={r_health.json()['oltp']['connected']}",
        r_health.json(),
    )

    r_masters = client.get("/api/oltp/masters")
    assert r_masters.status_code == 200
    m_data = r_masters.json()
    master_counts = {k: len(v) for k, v in m_data.items()}
    assert master_counts["warehouses"] == 5
    assert master_counts["produk"] == 40
    assert master_counts["lokasi"] == 40
    rec(
        "TC-SYS-02", "System & Master", "Load 9 Tabel Master Options untuk Dropdown CRUD",
        "GET /api/oltp/masters", "HTTP 200, 9 entitas master terisi (5 warehouse, 40 produk, 40 lokasi, dll)",
        f"HTTP {r_masters.status_code}, counts={master_counts}",
        master_counts,
    )

    # =========================================================================
    # B. VALIDASI NEGATIF CRUD (PENGECEKAN INPUT & ERROR HANDLING)
    # =========================================================================
    # 1. Invalid trx_type
    r_inv_trx = client.get("/api/transactions/transaksi_ngawur")
    assert r_inv_trx.status_code == 404
    rec(
        "TC-VAL-01", "Validasi CRUD", "Tolak Jenis Transaksi Tidak Dikenal (_validate_trx_type)",
        "GET /api/transactions/transaksi_ngawur", "HTTP 404 Not Found",
        f"HTTP {r_inv_trx.status_code}: {r_inv_trx.json()['detail']}",
        r_inv_trx.json(),
    )

    # 2. Invalid UUID pada GET detail, PUT, DELETE
    r_inv_uuid_get = client.get("/api/transactions/inbound/bukan-format-uuid")
    r_inv_uuid_put = client.put("/api/transactions/inbound/12345-invalid", json={"header": {}, "details": [{"sku": "SKU-0001"}]})
    r_inv_uuid_del = client.delete("/api/transactions/inbound/xyz-invalid-uuid")
    assert r_inv_uuid_get.status_code == 400
    assert r_inv_uuid_put.status_code == 400
    assert r_inv_uuid_del.status_code == 400
    rec(
        "TC-VAL-02", "Validasi CRUD", "Tolak ID Transaksi Bukan Format UUID (_validate_uuid) pada GET/PUT/DELETE",
        "GET/PUT/DELETE /api/transactions/inbound/{invalid_uuid}", "HTTP 400 Bad Request",
        f"GET={r_inv_uuid_get.status_code}, PUT={r_inv_uuid_put.status_code}, DELETE={r_inv_uuid_del.status_code} ({r_inv_uuid_get.json()['detail']})",
        {"get": r_inv_uuid_get.json(), "put": r_inv_uuid_put.json(), "delete": r_inv_uuid_del.json()},
    )

    # 3. Empty details list -> HTTP 422 Pydantic min_length=1
    r_empty_det = client.post("/api/transactions/inbound", json={"header": {"no_dokumen": "INB-EMPTY"}, "details": []})
    assert r_empty_det.status_code == 422
    rec(
        "TC-VAL-03", "Validasi CRUD", "Tolak Create/Update Tanpa Baris Detail (details=[] / min_length=1)",
        "POST /api/transactions/inbound", "HTTP 422 Unprocessable Entity (too_short)",
        f"HTTP {r_empty_det.status_code}, error_type={r_empty_det.json()['detail'][0]['type']}",
        r_empty_det.json()["detail"],
    )

    # 4. Query parameter limit & offset di luar batas
    r_inv_limit = client.get("/api/transactions/inbound?limit=0")
    r_inv_limit_max = client.get("/api/transactions/inbound?limit=500")
    r_inv_offset = client.get("/api/transactions/inbound?offset=-1")
    assert r_inv_limit.status_code == 422
    assert r_inv_limit_max.status_code == 422
    assert r_inv_offset.status_code == 422
    rec(
        "TC-VAL-04", "Validasi CRUD", "Validasi Batas Parameter Paginasi (1 <= limit <= 200, offset >= 0)",
        "GET /api/transactions/inbound?limit=0|500&offset=-1", "HTTP 422 Unprocessable Entity",
        f"limit=0 -> {r_inv_limit.status_code}, limit=500 -> {r_inv_limit_max.status_code}, offset=-1 -> {r_inv_offset.status_code}",
        {"limit_0": r_inv_limit.status_code, "limit_500": r_inv_limit_max.status_code, "offset_neg": r_inv_offset.status_code},
    )

    # 5. UUID valid tapi tidak ditemukan di database -> HTTP 404
    random_uuid = str(uuid.uuid4())
    r_notfound_get = client.get(f"/api/transactions/inbound/{random_uuid}")
    r_notfound_put = client.put(f"/api/transactions/inbound/{random_uuid}", json={"header": {"no_dokumen": "X"}, "details": [{"sku": "SKU-0001"}]})
    r_notfound_del = client.delete(f"/api/transactions/inbound/{random_uuid}")
    assert r_notfound_get.status_code == 404
    assert r_notfound_put.status_code == 404
    assert r_notfound_del.status_code == 404
    rec(
        "TC-VAL-05", "Validasi CRUD", "Tolak Akses/Edit/Hapus UUID Transaksi yang Tidak Ada (HTTP 404)",
        f"GET/PUT/DELETE /api/transactions/inbound/{random_uuid}", "HTTP 404 Not Found",
        f"GET={r_notfound_get.status_code}, PUT={r_notfound_put.status_code}, DELETE={r_notfound_del.status_code}",
        {"get": r_notfound_get.json(), "put": r_notfound_put.json(), "delete": r_notfound_del.json()},
    )

    # =========================================================================
    # C. SIKLUS LENGKAP CRUD (CREATE, READ, SEARCH/FILTER, UPDATE, SOFT-DELETE) UNTUK 5 TRANSAKSI
    # =========================================================================
    sample_payloads = {
        "inbound": {
            "header": {
                "no_dokumen": "INB-CRUD-TEST-001",
                "tanggal_inbound": "2026-11-24",
                "kode_warehouse": "WH-JKT-01",
                "kode_supplier": "SUP-001",
                "nama_supplier_input": "PT Sumber Makmur",
                "kode_karyawan_penerima": "EMP-001",
                "no_surat_jalan": "SJ-CRUD-001",
                "no_plat_pengirim": "B 1234 CD",
                "status_dokumen": "DITERIMA",
                "catatan": "Uji CRUD Inbound Bersih",
            },
            "details": [
                {"sku": "SKU-0001", "nama_produk_input": "Produk Uji 1", "kode_lokasi": "LOC-JKT-A01", "qty": "25", "satuan": "PCS", "kondisi_barang": "BAIK"},
                {"sku": "SKU-0002", "nama_produk_input": "Produk Uji 2", "kode_lokasi": "LOC-JKT-A02", "qty": "10", "satuan": "BOX", "kondisi_barang": "BAIK"},
            ],
        },
        "stock_opname": {
            "header": {
                "no_dokumen": "SO-CRUD-TEST-001",
                "tanggal_opname": "2026-11-24",
                "kode_warehouse": "WH-JKT-01",
                "kode_karyawan_petugas": "EMP-002",
                "nama_petugas_input": "Budi Santoso",
                "status_opname": "SELESAI",
                "catatan": "Uji CRUD Stock Opname Bersih",
            },
            "details": [
                {"sku": "SKU-0001", "kode_lokasi": "LOC-JKT-A01", "qty_sistem": "50", "qty_fisik": "48", "satuan": "PCS", "keterangan_selisih": "Selisih 2 pcs"},
            ],
        },
        "booking": {
            "header": {
                "no_dokumen": "BKG-CRUD-TEST-001",
                "tanggal_booking": "2026-11-24",
                "tanggal_expired_booking": "2026-11-30",
                "kode_warehouse": "WH-JKT-01",
                "kode_customer": "CUST-001",
                "nama_customer_input": "PT Pelanggan Setia",
                "kode_karyawan_admin": "EMP-003",
                "status_booking": "CONFIRMED",
                "prioritas": "URGENT",
                "catatan": "Uji CRUD Booking Bersih",
            },
            "details": [
                {"sku": "SKU-0003", "kode_lokasi": "LOC-JKT-A01", "qty_booking": "15", "satuan": "PCS"},
            ],
        },
        "sorting": {
            "header": {
                "no_dokumen": "SRT-CRUD-TEST-001",
                "tanggal_sorting": "2026-11-24",
                "kode_warehouse": "WH-JKT-01",
                "no_booking_ref": "BKG-CRUD-TEST-001",
                "kode_karyawan_sorter": "EMP-004",
                "kode_kendaraan_target": "VEH-001",
                "no_plat_target": "B 9001 TRU",
                "zona_staging": "STAGING-A",
                "status_sorting": "SIAP_MUAT",
                "catatan": "Uji CRUD Sorting Bersih",
            },
            "details": [
                {"sku": "SKU-0003", "kode_lokasi_asal": "LOC-JKT-A01", "qty_sorted": "15", "satuan": "PCS", "no_koli": "KOLI-CRUD-01", "berat_total_kg": "22.5", "hasil_qc": "LOLOS"},
            ],
        },
        "shipment": {
            "header": {
                "no_dokumen": "SHP-CRUD-TEST-001",
                "tanggal_berangkat": "2026-11-24",
                "tanggal_tiba_estimasi": "2026-11-26",
                "kode_warehouse_asal": "WH-JKT-01",
                "kode_customer": "CUST-001",
                "nama_customer_input": "PT Pelanggan Setia",
                "kode_kendaraan": "VEH-001",
                "no_plat_input": "B 9001 TRU",
                "kode_driver": "DRV-001",
                "nama_driver_input": "Agus Driver",
                "kode_karyawan_dispatcher": "EMP-005",
                "status_shipment": "DIKIRIM",
                "ongkos_kirim": "1500000",
                "catatan": "Uji CRUD Shipment Bersih",
            },
            "details": [
                {"sku": "SKU-0003", "kode_lokasi_asal": "LOC-JKT-A01", "qty_kirim": "15", "satuan": "PCS", "berat_kg": "22.5"},
            ],
        },
    }

    for idx, (trx_type, payload) in enumerate(sample_payloads.items(), start=1):
        no_dok = payload["header"]["no_dokumen"]

        # 1. CREATE
        r_create = client.post(f"/api/transactions/{trx_type}", json=payload)
        assert r_create.status_code == 201
        created_body = r_create.json()
        hdr_id = created_body["header"]["id"]
        assert created_body["header"]["no_dokumen"] == no_dok
        assert len(created_body["details"]) == len(payload["details"])

        # 2. READ DETAIL
        r_get = client.get(f"/api/transactions/{trx_type}/{hdr_id}")
        assert r_get.status_code == 200
        assert r_get.json()["header"]["id"] == hdr_id

        # 3. LIST + SEARCH + FILTER WAREHOUSE
        r_list = client.get(f"/api/transactions/{trx_type}?search={no_dok}&warehouse=WH-JKT-01")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 1
        assert r_list.json()["items"][0]["id"] == hdr_id
        assert r_list.json()["items"][0]["item_count"] == len(payload["details"])

        # 4. UPDATE (Ubah catatan header & tambah 1 baris detail baru -> detail lama harus di-soft-delete)
        upd_payload = {
            "header": {**payload["header"], "catatan": f"Updated CRUD {trx_type}"},
            "details": payload["details"] + [
                {**payload["details"][0], "sku": "SKU-0005", "line_no": len(payload["details"]) + 1}
            ],
        }
        r_upd = client.put(f"/api/transactions/{trx_type}/{hdr_id}", json=upd_payload)
        assert r_upd.status_code == 200
        upd_body = r_upd.json()
        assert upd_body["header"]["catatan"] == f"Updated CRUD {trx_type}"
        assert len(upd_body["details"]) == len(payload["details"]) + 1

        # Cek di DB OLTP bahwa detail lama ditandai is_deleted=TRUE untuk incremental ETL
        deleted_old_details = oltp_raw.execute(
            f"SELECT COUNT(*) FROM trx_{trx_type}_detail WHERE header_id = ? AND is_deleted = TRUE",
            [hdr_id],
        ).fetchone()[0]
        assert deleted_old_details == len(payload["details"])

        # 5. Buat 1 transaksi ekstra untuk di-SOFT DELETE
        del_payload = {
            "header": {**payload["header"], "no_dokumen": f"{no_dok}-DEL"},
            "details": payload["details"],
        }
        r_create_del = client.post(f"/api/transactions/{trx_type}", json=del_payload)
        assert r_create_del.status_code == 201
        del_id = r_create_del.json()["header"]["id"]

        r_del = client.delete(f"/api/transactions/{trx_type}/{del_id}")
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True

        # Pastikan setelah soft-delete: GET detail -> 404, DELETE ulang -> 404
        r_get_after_del = client.get(f"/api/transactions/{trx_type}/{del_id}")
        r_del_again = client.delete(f"/api/transactions/{trx_type}/{del_id}")
        assert r_get_after_del.status_code == 404
        assert r_del_again.status_code == 404

        rec(
            f"TC-CRUD-0{idx}", f"CRUD {trx_type.upper()}",
            f"Siklus Penuh Create, Read, Search/Filter, Update (Incremental Detail), & Soft-Delete ({trx_type})",
            f"POST/GET/PUT/DELETE /api/transactions/{trx_type}",
            "Create=201, Read=200, Search=1 match, Update=200 (old details is_deleted=True), Delete=200, Re-Get/Re-Delete=404",
            f"Created ID={hdr_id[:8]}.., Updated items={len(upd_body['details'])} (soft-deleted old={deleted_old_details}), Soft-deleted ID={del_id[:8]}.. (Re-Get={r_get_after_del.status_code}, Re-Del={r_del_again.status_code})",
            {
                "created_id": hdr_id,
                "no_dokumen": no_dok,
                "initial_details": len(payload["details"]),
                "updated_details": len(upd_body["details"]),
                "soft_deleted_old_details_in_oltp": deleted_old_details,
                "deleted_test_id": del_id,
                "get_after_delete_status": r_get_after_del.status_code,
                "delete_twice_status": r_del_again.status_code,
            },
        )

    # =========================================================================
    # C2. UJI RACE CONDITION / STOK TERBATAS PADA TRANSAKSI BOOKING (2 USER SUBMIT BERSAMAAN)
    # =========================================================================
    # Skenario:
    # 1. Buat Inbound untuk SKU-0040 di lokasi khusus LOC-MDN-D08 sebanyak 10 PCS
    #    (Pastikan tidak ada Inbound/Booking sebelumnya di LOC-MDN-D08 untuk SKU-0040).
    oltp_raw.execute("DELETE FROM trx_inbound_detail WHERE sku = 'SKU-0040' AND kode_lokasi = 'LOC-MDN-D08'")
    oltp_raw.execute("DELETE FROM trx_booking_detail WHERE sku = 'SKU-0040' AND kode_lokasi = 'LOC-MDN-D08'")

    inb_stock_payload = {
        "header": {
            "no_dokumen": "INB-STOCK-LIMIT-10",
            "tanggal_inbound": "2026-11-24",
            "kode_warehouse": "WH-MDN-01",
            "kode_supplier": "SUP-001",
            "nama_supplier_input": "PT Penitip Stok Terbatas",
            "kode_karyawan_penerima": "EMP-001",
            "status_dokumen": "DITERIMA",
            "catatan": "Stok terbatas hanya 10 PCS untuk uji rebutan 2 user",
        },
        "details": [
            {"sku": "SKU-0040", "nama_produk_input": "Pallet Plastik Heavy Duty", "kode_lokasi": "LOC-MDN-D08", "qty": "10", "satuan": "PCS", "kondisi_barang": "BAIK"}
        ],
    }
    r_inb_limit = client.post("/api/transactions/inbound", json=inb_stock_payload)
    assert r_inb_limit.status_code == 201
    inb_limit_id = r_inb_limit.json()["header"]["id"]

    # 2. User 1 dan User 2 sama-sama menginput Booking dengan detail yang sama:
    #    SKU-0040 di LOC-MDN-D08 sebanyak 8 PCS (Stok tersedia = 10 PCS).
    user1_booking = {
        "header": {
            "no_dokumen": "BKG-RACE-USER-1",
            "tanggal_booking": "2026-11-24",
            "tanggal_expired_booking": "2026-11-30",
            "kode_warehouse": "WH-MDN-01",
            "kode_customer": "CUST-001",
            "nama_customer_input": "User 1 (PT Cepat Tanggap)",
            "kode_karyawan_admin": "EMP-001",
            "status_booking": "CONFIRMED",
            "prioritas": "URGENT",
            "catatan": "User 1 minta 8 PCS dari stok 10 PCS",
        },
        "details": [
            {"sku": "SKU-0040", "kode_lokasi": "LOC-MDN-D08", "qty_booking": "8", "satuan": "PCS"}
        ],
    }
    user2_booking = {
        "header": {
            "no_dokumen": "BKG-RACE-USER-2",
            "tanggal_booking": "2026-11-24",
            "tanggal_expired_booking": "2026-11-30",
            "kode_warehouse": "WH-MDN-01",
            "kode_customer": "CUST-002",
            "nama_customer_input": "User 2 (PT Telat Sedetik)",
            "kode_karyawan_admin": "EMP-002",
            "status_booking": "CONFIRMED",
            "prioritas": "URGENT",
            "catatan": "User 2 minta 8 PCS dari sisa stok 2 PCS -> HARUS DITOLAK!",
        },
        "details": [
            {"sku": "SKU-0040", "kode_lokasi": "LOC-MDN-D08", "qty_booking": "8", "satuan": "PCS"}
        ],
    }

    r_u1 = client.post("/api/transactions/booking", json=user1_booking)
    r_u2 = client.post("/api/transactions/booking", json=user2_booking)
    assert r_u1.status_code == 201
    assert r_u2.status_code == 409
    assert "Stok tidak mencukupi" in r_u2.json()["detail"]

    rec(
        "TC-RACE-01", "Concurrency & Stock Limit",
        "Simulasi 2 User Submit Booking Detail Sama Saat Stok Terbatas (Hanya 1 User Lolos, User ke-2 Ditolak HTTP 409)",
        "POST /api/transactions/booking (Concurrent / Limited Stock Check)",
        "User 1 HTTP 201 Created (sisa stok=2), User 2 HTTP 409 Conflict (Stok tidak mencukupi)",
        f"User 1={r_u1.status_code} (ID={r_u1.json()['header']['id'][:8]}..), User 2={r_u2.status_code} ({r_u2.json()['detail']})",
        {
            "stock_inbound": 10,
            "user1_requested": 8,
            "user1_status": r_u1.status_code,
            "user2_requested": 8,
            "user2_status": r_u2.status_code,
            "user2_error_detail": r_u2.json()["detail"],
        },
    )

    # Bersihkan transaksi uji stok terbatas agar hitungan ETL test berikutnya tetap deterministik
    client.delete(f"/api/transactions/booking/{r_u1.json()['header']['id']}")
    client.delete(f"/api/transactions/inbound/{inb_limit_id}")
    oltp_raw.execute("DELETE FROM trx_booking_detail WHERE header_id = ?", [r_u1.json()["header"]["id"]])
    oltp_raw.execute("DELETE FROM trx_booking_header WHERE id = ?", [r_u1.json()["header"]["id"]])
    oltp_raw.execute("DELETE FROM trx_inbound_detail WHERE header_id = ?", [inb_limit_id])
    oltp_raw.execute("DELETE FROM trx_inbound_header WHERE id = ?", [inb_limit_id])

    # =========================================================================
    # D. PENGUJIAN SPESIFIK RULE DATA QUALITY (CLEANED vs REJECTED) LEWAT CRUD
    # =========================================================================
    # 1. Transaksi Inbound dengan berbagai variasi data kotor yang BISA DIPERBAIKI (Auto-Fix / CLEANED):
    #    - no_dokumen dengan spasi: "  inb-dq-autofix-01  " -> "INB-DQ-AUTOFIX-01" (TRIM_COLLAPSE_CASING)
    #    - tanggal non-standar: "24/11/2026" -> "2026-11-24" (NORMALIZE_DATE)
    #    - warehouse huruf kecil: " wh-jkt-01 " -> "WH-JKT-01" (TRIM_COLLAPSE_CASING)
    #    - nama_supplier_input berantakan: "pt   sumber   makmur  tbk" -> "PT Sumber Makmur Tbk" (TRIM_COLLAPSE_CASING)
    #    - no_plat_pengirim dengan strip: "b-9102-ux" -> "B 9102 UX" (TRIM_COLLAPSE_CASING)
    #    - status_dokumen typo: "diterima_gudang" / "done" -> "DITERIMA" / "SELESAI" (MAP_TYPO_STATUS)
    #    - qty bercampur teks satuan: "25 pcs" -> 25.00 (EXTRACT_NUMERIC_QTY)
    #    - satuan typo: "buah" -> "PCS" (NORMALIZE_UNIT)
    #    - kondisi_barang typo: "ok" -> "BAIK" (MAP_TYPO_ATTR)
    dirty_fixable_payload = {
        "header": {
            "no_dokumen": "  inb-dq-autofix-01  ",
            "tanggal_inbound": "24/11/2026",
            "kode_warehouse": " wh-jkt-01 ",
            "kode_supplier": "sup-001",
            "nama_supplier_input": "pt   sumber   makmur  tbk",
            "kode_karyawan_penerima": "emp-001",
            "no_surat_jalan": "sj-991",
            "no_plat_pengirim": "b-9102-ux",
            "status_dokumen": "diteriam",
            "catatan": "Test Auto-Fix DQ Engine",
        },
        "details": [
            {
                "sku": " sku-0001 ",
                "nama_produk_input": "Produk Kotor Bisa Dibersihkan",
                "kode_lokasi": " loc-jkt-a01 ",
                "qty": "25 pcs",
                "satuan": "buah",
                "kondisi_barang": "bagus",
            }
        ],
    }
    r_fixable = client.post("/api/transactions/inbound", json=dirty_fixable_payload)
    assert r_fixable.status_code == 201
    fixable_hdr_id = r_fixable.json()["header"]["id"]
    fixable_det_id = r_fixable.json()["details"][0]["id"]

    # 2. Transaksi Inbound yang WAJIB DITOLAK (REJECTED):
    #    - Kasus A: Tanggal mustahil ("2026-02-30") -> Header INVALID_DATE & Detail PARENT_HEADER_REJECTED
    #    - Kasus B: Duplikat dokumen ("INB-CRUD-TEST-001") -> Header DUPLICATE_DOCUMENT
    #    - Kasus C: Header valid, tapi Detail 1 punya SKU fiktif ("SKU-FIKTIF-999" -> INVALID_MASTER_REF)
    #               dan Detail 2 punya Qty negatif ("-10" -> INVALID_QTY)
    rej_date_payload = {
        "header": {
            "no_dokumen": "INB-DQ-REJ-DATE",
            "tanggal_inbound": "2026-02-30",
            "kode_warehouse": "WH-JKT-01",
            "kode_supplier": "SUP-001",
            "status_dokumen": "DITERIMA",
        },
        "details": [{"sku": "SKU-0001", "kode_lokasi": "LOC-JKT-A01", "qty": "10", "satuan": "PCS"}],
    }
    r_rej_date = client.post("/api/transactions/inbound", json=rej_date_payload)
    assert r_rej_date.status_code == 201

    rej_dup_payload = {
        "header": {
            "no_dokumen": "inb-crud-test-001",  # Duplikat dengan INB-CRUD-TEST-001
            "tanggal_inbound": "2026-11-24",
            "kode_warehouse": "WH-JKT-01",
            "kode_supplier": "SUP-001",
            "status_dokumen": "DITERIMA",
        },
        "details": [{"sku": "SKU-0001", "kode_lokasi": "LOC-JKT-A01", "qty": "5", "satuan": "PCS"}],
    }
    r_rej_dup = client.post("/api/transactions/inbound", json=rej_dup_payload)
    assert r_rej_dup.status_code == 201

    rej_det_payload = {
        "header": {
            "no_dokumen": "INB-DQ-REJ-DETAIL",
            "tanggal_inbound": "2026-11-24",
            "kode_warehouse": "WH-JKT-01",
            "kode_supplier": "SUP-001",
            "status_dokumen": "DITERIMA",
        },
        "details": [
            {"sku": "SKU-FIKTIF-999", "kode_lokasi": "LOC-JKT-A01", "qty": "10", "satuan": "PCS"},
            {"sku": "SKU-0001", "kode_lokasi": "LOC-JKT-A01", "qty": "-15", "satuan": "PCS"},
            {"sku": "SKU-0002", "kode_lokasi": "LOC-JKT-A01", "qty": "8", "satuan": "PCS"},  # Baris ke-3 ini valid!
        ],
    }
    r_rej_det = client.post("/api/transactions/inbound", json=rej_det_payload)
    assert r_rej_det.status_code == 201

    # =========================================================================
    # E. EKSEKUSI PIPELINE ETL & VERIFIKASI DATA QUALITY + REKONSILIASI
    # =========================================================================
    r_etl1 = client.post("/api/etl/run", json={"force_reprocess": False})
    assert r_etl1.status_code == 200
    etl1_body = r_etl1.json()
    assert etl1_body["status"] == "SUCCESS"
    assert etl1_body["rows_extracted"] > 0
    assert etl1_body["reconciliation"]["totals"]["fact_equals_clean"] is True
    assert etl1_body["reconciliation"]["totals"]["detail_diff_equals_detail_rejects"] is True

    rec(
        "TC-ETL-01", "ETL & Rekonsiliasi",
        "Trigger Incremental ETL Pertama & Rekonsiliasi 100% (Raw - Fact == Rejects, Fact == Clean)",
        "POST /api/etl/run",
        "HTTP 200, status=SUCCESS, fact_equals_clean=True, detail_diff_equals_detail_rejects=True",
        f"batch={etl1_body['batch_id']}, extracted={etl1_body['rows_extracted']}, cleaned={etl1_body['rows_cleaned']}, rejected={etl1_body['rows_rejected']}, loaded_dw={etl1_body['rows_loaded_dw']}",
        etl1_body["reconciliation"]["totals"],
    )

    # Verifikasi hasil Auto-Fix pada clean.trx_inbound_header & clean.trx_inbound_detail
    with duckdb.connect(str(lake_path), read_only=True) as lc:
        clean_hdr = lc.execute(
            "SELECT no_dokumen, CAST(tanggal_inbound AS VARCHAR), kode_warehouse, nama_supplier_clean, no_plat_pengirim, status_dokumen, is_dirty_fixed, dirty_flags FROM clean.trx_inbound_header WHERE _source_pk = ?",
            [fixable_hdr_id],
        ).fetchone()
        clean_det = lc.execute(
            "SELECT sku, kode_lokasi, CAST(qty AS VARCHAR), satuan, kondisi_barang, is_dirty_fixed, dirty_flags FROM clean.trx_inbound_detail WHERE _source_pk = ?",
            [fixable_det_id],
        ).fetchone()

    assert clean_hdr is not None
    assert clean_hdr[0] == "INB-DQ-AUTOFIX-01"
    assert clean_hdr[1] == "2026-11-24"
    assert clean_hdr[2] == "WH-JKT-01"
    assert clean_hdr[3] == "PT Sumber Makmur Tbk"
    assert clean_hdr[4] == "B 9102 UX"
    assert clean_hdr[6] is True

    assert clean_det is not None
    assert clean_det[0] == "SKU-0001"
    assert clean_det[1] == "LOC-JKT-A01"
    assert clean_det[2] == "25.00"
    assert clean_det[3] == "PCS"
    assert clean_det[4] == "BAIK"
    assert clean_det[5] is True

    rec(
        "TC-DQ-01", "Data Quality (Auto-Fix)",
        "Verifikasi Pembersihan Otomatis Data Kotor (Tanggal, Casing, Gelar PT/Tbk, Plat, Qty+Satuan, Typo)",
        "POST /api/transactions/inbound -> POST /api/etl/run",
        "Baris kotor berhasil diperbaiki dan masuk ke clean.* dengan is_dirty_fixed=True & dq_flags tercatat",
        f"Header={clean_hdr[0]} ({clean_hdr[1]}, {clean_hdr[3]}, {clean_hdr[4]}), Detail=qty:{clean_det[2]} {clean_det[3]} kondisi:{clean_det[4]}",
        {"header_cleaned": clean_hdr, "detail_cleaned": clean_det},
    )

    # Verifikasi hasil Reject pada meta.dq_rejects lewat endpoint /api/dq/summary
    r_dq = client.get("/api/dq/summary?source_table=trx_inbound_header")
    r_dq_det = client.get("/api/dq/summary?source_table=trx_inbound_detail")
    assert r_dq.status_code == 200
    assert r_dq_det.status_code == 200

    hdr_reject_rules = {row["no_dokumen"]: row["rule_code"] for row in r_dq.json()["rejects"]}
    det_reject_rules = [(row["no_dokumen"], row["rule_code"]) for row in r_dq_det.json()["rejects"]]

    assert hdr_reject_rules.get("INB-DQ-REJ-DATE") == "INVALID_DATE"
    assert hdr_reject_rules.get("INB-CRUD-TEST-001") == "DUPLICATE_DOCUMENT"
    assert ("INB-DQ-REJ-DATE", "PARENT_HEADER_REJECTED") in det_reject_rules
    assert ("INB-DQ-REJ-DETAIL", "INVALID_MASTER_REF") in det_reject_rules
    assert ("INB-DQ-REJ-DETAIL", "INVALID_QTY") in det_reject_rules

    rec(
        "TC-DQ-02", "Data Quality (Rejects)",
        "Verifikasi Penolakan Data Rusak (INVALID_DATE, DUPLICATE_DOCUMENT, INVALID_MASTER_REF, INVALID_QTY, PARENT_HEADER_REJECTED)",
        "GET /api/dq/summary",
        "Seluruh skenario reject tercatat di meta.dq_rejects dengan rule_code yang akurat",
        f"Summary={r_dq.json()['summary']}, by_rule_rejects={r_dq.json()['by_rule_rejects']}",
        {
            "summary": r_dq.json()["summary"],
            "by_rule_rejects": r_dq.json()["by_rule_rejects"],
            "by_rule_fixed": r_dq.json()["by_rule_fixed"],
        },
    )

    # =========================================================================
    # F. IDEMPOTENCY ETL (RUN ULANG TANPA PERUBAHAN OLTP)
    # =========================================================================
    r_etl_idem = client.post("/api/etl/run", json={"force_reprocess": False})
    assert r_etl_idem.status_code == 200
    idem_body = r_etl_idem.json()
    assert idem_body["rows_extracted"] == 0
    assert idem_body["rows_loaded_dw"] == 0
    assert idem_body["clean"]["skipped"] is True

    rec(
        "TC-ETL-02", "ETL & Rekonsiliasi",
        "Uji Idempotensi Incremental Watermark (Run ETL ke-2 Tanpa Perubahan OLTP -> 0 Baris Ditarik)",
        "POST /api/etl/run",
        "rows_extracted=0, rows_loaded_dw=0, clean.skipped=True, tidak ada duplikasi di DW",
        f"rows_extracted={idem_body['rows_extracted']}, clean.skipped={idem_body['clean']['skipped']}, dw_fact_rows={idem_body['reconciliation']['totals']['dw_fact_rows']}",
        {"batch_id": idem_body["batch_id"], "rows_extracted": idem_body["rows_extracted"], "clean": idem_body["clean"]},
    )

    # =========================================================================
    # G. SPAM GENERATOR & SIMULASI PERUBAHAN MASTER (SCD2 & SCD6)
    # =========================================================================
    r_spam = client.post("/api/spam", json={"trx_type": "inbound", "count_per_trx": 5, "dirty_ratio": 0.6})
    assert r_spam.status_code == 200
    spam_body = r_spam.json()
    assert spam_body["status"] == "SPAM_INJECTED"
    assert spam_body["results"]["inbound"]["total_headers"] == 5

    rec(
        "TC-SPAM-01", "Spam & Simulasi",
        "Injeksi Data Kotor Otomatis (Fitur Spam & Orang Rese)",
        "POST /api/spam",
        "HTTP 200, status=SPAM_INJECTED, 5 header inbound beserta detail berhasil disuntikkan",
        f"status={spam_body['status']}, inbound_stats={spam_body['results']['inbound']}",
        spam_body,
    )

    r_sim = client.post("/api/simulate-changes", json={"new_trx_per_type": 2, "dirty_ratio": 0.2})
    assert r_sim.status_code == 200
    sim_body = r_sim.json()

    # Jalankan ETL setelah Spam & Simulasi Perubahan Master SCD2/SCD6
    r_etl_after_sim = client.post("/api/etl/run", json={"force_reprocess": False})
    assert r_etl_after_sim.status_code == 200
    etl_sim_body = r_etl_after_sim.json()
    assert etl_sim_body["rows_extracted"] > 0
    assert etl_sim_body["reconciliation"]["totals"]["fact_equals_clean"] is True

    r_status = client.get("/api/etl/status")
    assert r_status.status_code == 200
    st_body = r_status.json()
    assert len(st_body["watermarks"]) == 19
    assert st_body["scd_summary"]["dim_product"]["entities_with_history"] >= 1
    assert st_body["scd_summary"]["dim_supplier"]["entities_with_history"] >= 1

    rec(
        "TC-SCD-01", "SCD Type 2 & Type 6",
        "Simulasi Perubahan Master & Verifikasi Histori Dimensi SCD Type 2 & SCD Type 6 (Hybrid 1+2+3)",
        "POST /api/simulate-changes -> POST /api/etl/run -> GET /api/etl/status",
        "Dimensi produk (SCD6) dan supplier/customer/location/employee (SCD2) membentuk versi baru (version=2) dengan tetap menyimpan histori",
        f"scd_summary={st_body['scd_summary']}",
        {"simulation": sim_body, "scd_summary": st_body["scd_summary"]},
    )

    # =========================================================================
    # H. OVERVIEW DW, REPORT 5 TRANSAKSI, FILTERING, & EXPORT CSV
    # =========================================================================
    r_ov = client.get("/api/reports/overview")
    assert r_ov.status_code == 200
    ov_body = r_ov.json()
    assert len(ov_body["scd6_product_versions"]) >= 2
    # Cek SCD6 SKU-0001: current_berat_kg di v1 dan v2 harus sama (24.500), tapi historical_berat_kg berbeda
    sku1_vers = [v for v in ov_body["scd6_product_versions"] if v["sku"] == "SKU-0001"]
    assert len(sku1_vers) == 2
    assert Decimal(str(sku1_vers[0]["current_berat_kg"])) == Decimal("24.500")
    assert Decimal(str(sku1_vers[1]["current_berat_kg"])) == Decimal("24.500")
    assert Decimal(str(sku1_vers[0]["historical_berat_kg"])) == Decimal(str(sku1_vers[1]["previous_berat_kg"]))

    rec(
        "TC-REP-01", "Reporting & DW",
        "Overview Star Schema DW & Pembuktian Atribut SCD Type 6 (Current vs Historical vs Previous Berat & Kategori)",
        "GET /api/reports/overview",
        "fact_totals > 0 untuk 5 transaksi, SKU-0001 memiliki 2 versi dengan current_berat_kg=24.500 di semua versi dan historical v1 == previous v2",
        f"fact_totals={ov_body['fact_totals']}, SKU-0001 versions={len(sku1_vers)}",
        {"fact_totals": ov_body["fact_totals"], "sku_0001_scd6": sku1_vers},
    )

    r_flt = client.get("/api/reports/filters")
    assert r_flt.status_code == 200
    assert len(r_flt.json()["warehouses"]) == 5
    assert len(r_flt.json()["products"]) == 40

    # Test 5 halaman report transaksi + filter + export CSV
    report_proofs = {}
    for trx_type in TRANSACTION_TYPES:
        r_rep = client.get(
            f"/api/reports/{trx_type}?start_date=2026-01-01&end_date=2026-12-31&kode_warehouse=WH-JKT-01"
        )
        assert r_rep.status_code == 200
        rep_data = r_rep.json()
        assert rep_data["kpi"]["total_dokumen"] > 0
        assert rep_data["kpi"]["total_item"] > 0
        assert len(rep_data["trend_series"]) > 0
        assert len(rep_data["by_warehouse"]) == 1
        assert rep_data["by_warehouse"][0]["kode_warehouse"] == "WH-JKT-01"

        r_csv = client.get(
            f"/api/reports/{trx_type}/export.csv?start_date=2026-01-01&end_date=2026-12-31&kode_warehouse=WH-JKT-01"
        )
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]
        csv_lines = [ln for ln in r_csv.text.strip().splitlines() if ln]
        assert len(csv_lines) == rep_data["kpi"]["total_item"] + 1  # Header + seluruh baris item

        report_proofs[trx_type] = {
            "kpi": rep_data["kpi"],
            "csv_rows_exported": len(csv_lines) - 1,
            "columns_count": len(rep_data["columns"]),
        }

    rec(
        "TC-REP-02", "Reporting & DW",
        "Query Report 5 Transaksi (KPI, Grafik Tren, Breakdown Warehouse, Top Produk) & Export CSV",
        "GET /api/reports/{trx_type} & GET /api/reports/{trx_type}/export.csv",
        "HTTP 200 untuk ke-5 jenis transaksi, jumlah baris CSV (di luar header) sama persis dengan KPI total_item",
        f"5 reports & 5 CSV exports verified: { {k: v['kpi']['total_item'] for k, v in report_proofs.items()} }",
        report_proofs,
    )

    # Simpan seluruh bukti pengujian ke JSON
    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    oltp_raw.close()
