"""Script Demo & Uji Konkurensi (Race Condition) pada Transaksi Booking saat Stok Terbatas.

Mensimulasikan 2 User (User A dan User B) yang menekan tombol Submit (POST /api/transactions/booking)
pada milidetik yang sama persis (menggunakan ThreadPoolExecutor + threading.Barrier)
untuk memperebutkan barang (SKU) dan rak (kode_lokasi) yang sama dengan stok terbatas.

Hasil yang wajib terjadi:
- Tepat 1 User BERHASIL (HTTP 201 Created).
- Tepat 1 User DITOLAK (HTTP 409 Conflict - Stok tidak mencukupi / SerializationFailure).
- TIDAK BOLEH kedua user lolos (mencegah double-booking / stok minus).

Cara menjalankan:
    python scripts/demo_concurrent_booking.py [--api-url http://localhost:8000/api] [--cleanup]
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sys
import threading
import time
from typing import Any

import httpx


def run_concurrent_booking_demo(api_url: str, cleanup: bool = False) -> dict[str, Any]:
    base = api_url.rstrip("/")
    test_tag = str(int(time.time()))[-5:]
    sku = "SKU-0001"
    wh = "WH-JKT-01"
    loc = "LOC-JKT-A01"

    with httpx.Client(timeout=20.0) as client:
        # 1. Cek stok Inbound & Booking eksisting pada (sku, loc) melalui penambahan Inbound khusus
        #    Agar demo selalu deterministik berapa pun data yang sudah ada di DB:
        #    Kita uji dulu berapa sisa stok saat ini, atau kita pastikan hanya ada sisa stok 10 PCS.
        print(f"=== [LANGKAH 1] Menyiapkan Skenario Stok Terbatas di {wh} ({loc}, {sku}) ===")

        # Buat 1 Inbound baru sebesar 10 PCS
        inb_doc = f"INB-DEMO-STOCK-{test_tag}"
        inb_payload = {
            "header": {
                "no_dokumen": inb_doc,
                "tanggal_inbound": "2026-11-24",
                "kode_warehouse": wh,
                "kode_supplier": "SUP-001",
                "nama_supplier_input": "PT Penitip Barang Demo",
                "kode_karyawan_penerima": "EMP-001",
                "no_surat_jalan": f"SJ-DEMO-{test_tag}",
                "no_plat_pengirim": "B 1234 DMO",
                "status_dokumen": "DITERIMA",
                "catatan": "Inbound penambah stok 10 PCS untuk uji rebutan 2 user",
            },
            "details": [
                {
                    "sku": sku,
                    "nama_produk_input": "Scanner Barcode Wireless",
                    "kode_lokasi": loc,
                    "qty": "10",
                    "satuan": "PCS",
                    "kondisi_barang": "BAIK",
                }
            ],
        }
        r_inb = client.post(f"{base}/transactions/inbound", json=inb_payload)
        if r_inb.status_code != 201:
            raise RuntimeError(f"Gagal membuat Inbound awal ({r_inb.status_code}): {r_inb.text}")
        inb_id = r_inb.json()["header"]["id"]
        print(f"  -> Inbound {inb_doc} (+10 PCS) berhasil dibuat (ID: {inb_id})")

        # Cek berapa total stok tersedia saat ini dengan mencoba booking pancingan besar (misal 9999999)
        # Pesan error 409 akan memberi tahu nilai persis "Stok Tersedia: X"
        probe_payload = {
            "header": {
                "no_dokumen": f"BKG-PROBE-{test_tag}",
                "tanggal_booking": "2026-11-24",
                "tanggal_expired_booking": "2026-11-30",
                "kode_warehouse": wh,
                "kode_customer": "CUST-001",
                "status_booking": "CONFIRMED",
                "prioritas": "NORMAL",
            },
            "details": [{"sku": sku, "kode_lokasi": loc, "qty_booking": "9999999", "satuan": "PCS"}],
        }
        r_probe = client.post(f"{base}/transactions/booking", json=probe_payload)
        assert r_probe.status_code == 409, f"Probe harusnya 409, dapat {r_probe.status_code}: {r_probe.text}"
        detail_msg = r_probe.json()["detail"]
        # Ekstrak angka Stok Tersedia dari pesan
        # Format: "... Stok Tersedia: 10 (Total Inbound: ..., Sudah Dibooking: ...), ..."
        avail_str = detail_msg.split("Stok Tersedia:")[1].split("(")[0].strip()
        avail_val = float(avail_str)
        print(f"  -> Total Stok Tersedia saat ini untuk ({sku}, {loc}): {avail_val} PCS")

        # Masing-masing dari 2 user akan meminta 60% dari stok tersedia (misal stok 10 -> tiap user minta 8 PCS)
        # Sehingga User 1 + User 2 = 120% (> 100% stok tersedia): HANYA 1 user yang boleh lolos!
        req_qty = int(round(avail_val * 0.6))
        if req_qty * 2 <= avail_val:
            req_qty = int(avail_val)

        print(
            f"\n=== [LANGKAH 2] 2 User Men-submit Booking Secara Bersamaan (Simultan) ===\n"
            f"  -> Stok Tersedia : {avail_val} PCS\n"
            f"  -> User 1 meminta: {req_qty} PCS (No. Dokumen: BKG-USER1-{test_tag})\n"
            f"  -> User 2 meminta: {req_qty} PCS (No. Dokumen: BKG-USER2-{test_tag})\n"
            f"  -> Total diminta : {req_qty * 2} PCS (Melebihi stok {avail_val} PCS!)"
        )

        barrier = threading.Barrier(2)

        def _submit_user(user_no: int) -> dict[str, Any]:
            payload = {
                "header": {
                    "no_dokumen": f"BKG-USER{user_no}-{test_tag}",
                    "tanggal_booking": "2026-11-24",
                    "tanggal_expired_booking": "2026-11-30",
                    "kode_warehouse": wh,
                    "kode_customer": f"CUST-00{user_no}",
                    "nama_customer_input": f"User {user_no} Concurrent Demo",
                    "kode_karyawan_admin": f"EMP-00{user_no}",
                    "status_booking": "CONFIRMED",
                    "prioritas": "URGENT",
                    "catatan": f"Simulasi submit bersamaan User {user_no}",
                },
                "details": [
                    {
                        "sku": sku,
                        "kode_lokasi": loc,
                        "qty_booking": str(req_qty),
                        "satuan": "PCS",
                    }
                ],
            }
            with httpx.Client(timeout=20.0) as c:
                # Tunggu sampai kedua thread siap, lalu tembak request di milidetik yang sama!
                barrier.wait()
                t0 = time.perf_counter()
                resp = c.post(f"{base}/transactions/booking", json=payload)
                elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
                return {
                    "user": f"User {user_no}",
                    "no_dokumen": payload["header"]["no_dokumen"],
                    "requested_qty": req_qty,
                    "http_status": resp.status_code,
                    "elapsed_ms": elapsed_ms,
                    "response": resp.json(),
                }

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_submit_user, 1)
            f2 = pool.submit(_submit_user, 2)
            res1 = f1.result()
            res2 = f2.result()

        results = [res1, res2]
        winners = [r for r in results if r["http_status"] == 201]
        losers = [r for r in results if r["http_status"] == 409]

        print("\n=== [LANGKAH 3] Hasil Eksekusi Konkuren ===")
        for r in results:
            if r["http_status"] == 201:
                print(
                    f"  [LOLOS - HTTP 201] {r['user']} ({r['no_dokumen']}) berhasil menyimpan booking {r['requested_qty']} PCS "
                    f"dalam {r['elapsed_ms']} ms (ID: {r['response']['header']['id']})"
                )
            else:
                print(
                    f"  [DITOLAK - HTTP {r['http_status']}] {r['user']} ({r['no_dokumen']}) gagal menyimpan booking "
                    f"dalam {r['elapsed_ms']} ms -> Alasan: {r['response'].get('detail')}"
                )

        assert len(winners) == 1 and len(losers) == 1, (
            f"Harus tepat 1 user lolos (201) dan 1 user ditolak (409), tetapi hasilnya: {[r['http_status'] for r in results]}"
        )
        print("\n[VERIFIKASI BERHASIL] Tepat 1 User lolos (HTTP 201) dan 1 User ditolak (HTTP 409 Conflict)!")

        if cleanup:
            print("\n=== [CLEANUP] Menghapus data simulasi sementara ===")
            for w in winners:
                w_id = w["response"]["header"]["id"]
                client.delete(f"{base}/transactions/booking/{w_id}")
            client.delete(f"{base}/transactions/inbound/{inb_id}")
            print("  -> Data simulasi telah di-soft-delete.")

        return {
            "stock_available_before": avail_val,
            "requested_per_user": req_qty,
            "winner": winners[0]["user"],
            "loser": losers[0]["user"],
            "results": results,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Demo 2 User Submit Booking Bersamaan Saat Stok Terbatas")
    parser.add_argument("--api-url", default="http://localhost:8000/api", help="Base URL Backend FastAPI")
    parser.add_argument("--cleanup", action="store_true", help="Soft-delete data demo setelah pengujian selesai")
    args = parser.parse_args()

    try:
        run_concurrent_booking_demo(api_url=args.api_url, cleanup=args.cleanup)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
