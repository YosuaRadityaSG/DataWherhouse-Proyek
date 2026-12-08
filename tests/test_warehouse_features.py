"""Pengujian fitur operasional gudang: produk, stok per item & lokasi, kapasitas,
kontrak penyimpanan (tarif bulanan & masa berlaku), serta pengecekan barang per transaksi.

OLTP CockroachDB disimulasikan dengan DuckDB (pola yang sama dengan test_etl_pipeline.py).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from fastapi.testclient import TestClient

import backend.oltp_service as oltp_service
import backend.warehouse_service as ws
from scripts.seed_oltp import build_seed_payload
from tests.test_etl_pipeline import _insert_oltp

ROOT = Path(__file__).resolve().parent.parent


class _Cur:
    def __init__(self, conn):
        self._conn = conn
        self._rows = []
        self.description = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        # GROUP BY primary key (h.id) sah di CockroachDB/PostgreSQL, DuckDB butuh GROUP BY ALL
        sql = query.replace("%s", "?").replace("GROUP BY h.id", "GROUP BY ALL")
        rel = self._conn.execute(sql, list(params) if params else [])
        if rel.description:
            self.description = [SimpleNamespace(name=d[0]) for d in rel.description]
            self._rows = rel.fetchall()
        else:
            self.description, self._rows = [], []

    def executemany(self, query, seq):
        for params in seq:
            self.execute(query, params)

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _Conn:
    """Adapter mirip psycopg.Connection di atas 1 koneksi DuckDB bersama (tidak ditutup saat keluar `with`)."""

    autocommit = False

    def __init__(self, conn):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return _Cur(self._conn)

    def execute(self, query, params=None):
        return self._conn.execute(query.replace("%s", "?"), list(params) if params else [])

    def commit(self):
        pass

    def close(self):
        pass


def _ddl_for_duckdb(path: Path) -> str:
    stmts = []
    for raw_stmt in path.read_text(encoding="utf-8").split(";"):
        clean_lines = [ln for ln in raw_stmt.splitlines() if ln.strip() and not ln.strip().startswith("--")]
        stmt = "\n".join(clean_lines).strip()
        if not stmt:
            continue
        up = stmt.upper()
        if up.startswith(("CREATE DATABASE", "SET DATABASE", "CREATE INDEX")):
            continue
        stmts.append(
            stmt.replace("UUID PRIMARY KEY DEFAULT gen_random_uuid()", "VARCHAR PRIMARY KEY")
            .replace("UUID NOT NULL DEFAULT gen_random_uuid()", "VARCHAR NOT NULL")
            .replace("UUID NOT NULL", "VARCHAR NOT NULL")
            .replace("STRING", "VARCHAR")
            .replace("DEFAULT now()", "")
            + ";"
        )
    return "\n".join(stmts)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DUCKDB_LAKE_PATH", str(tmp_path / "test_lake.duckdb"))
    monkeypatch.setenv("DUCKDB_DW_PATH", str(tmp_path / "test_warehouse_dw.duckdb"))

    raw = duckdb.connect(str(tmp_path / "test_oltp.duckdb"))
    raw.execute(_ddl_for_duckdb(ROOT / "db" / "oltp" / "01_schema_oltp.sql"))
    raw.execute(_ddl_for_duckdb(ROOT / "db" / "oltp" / "02_schema_operasional.sql"))
    payload = build_seed_payload(count_per_trx=60, dirty_ratio=0.0)
    for tbl, rows in payload["masters"].items():
        _insert_oltp(raw, tbl, rows)
    for trx_type, bundle in payload["transactions"].items():
        _insert_oltp(raw, f"trx_{trx_type}_header", bundle["headers"])
        _insert_oltp(raw, f"trx_{trx_type}_detail", bundle["details"])

    adapter = _Conn(raw)
    monkeypatch.setattr(ws, "_open_oltp", lambda: adapter)
    monkeypatch.setattr(oltp_service, "_open_oltp", lambda: adapter)
    monkeypatch.setattr(ws, "_EXTRA_TABLES_READY", True)

    from backend.main import app

    with TestClient(app) as c:
        c.raw = raw
        c.masters = payload["masters"]
        yield c
    raw.close()


def test_product_search_create_update(client):
    res = client.get("/api/products", params={"search": "sku-0001"})
    assert res.status_code == 200
    assert [p["sku"] for p in res.json()["items"]] == ["SKU-0001"]
    assert len(res.json()["kategori"]) == 6

    kat = res.json()["kategori"][0]["kode_kategori"]
    new = client.post("/api/products", json={"nama_produk": "Kardus Arsip Besar", "kode_kategori": kat, "satuan_standar": "BOX", "berat_kg": 1.25})
    assert new.status_code == 201, new.text
    assert new.json()["sku"] == "SKU-0041"

    # Nama duplikat & SKU duplikat ditolak, kategori fiktif ditolak
    assert client.post("/api/products", json={"nama_produk": "kardus arsip besar", "kode_kategori": kat, "berat_kg": 1}).status_code == 409
    assert client.post("/api/products", json={"sku": "SKU-0001", "nama_produk": "Lain", "kode_kategori": kat, "berat_kg": 1}).status_code == 409
    assert client.post("/api/products", json={"nama_produk": "Produk X", "kode_kategori": "KAT-FIKTIF", "berat_kg": 1}).status_code == 400
    assert client.post("/api/products", json={"nama_produk": "Produk X", "kode_kategori": kat, "berat_kg": 0}).status_code == 422

    found = client.get("/api/products", params={"search": "arsip"}).json()["items"]
    assert len(found) == 1 and found[0]["satuan_standar"] == "BOX" and found[0]["stok_total"] == 0

    upd = client.put("/api/products/SKU-0041", json={"nama_produk": "Kardus Arsip Jumbo", "kode_kategori": kat, "satuan_standar": "BOX", "berat_kg": 2.5})
    assert upd.status_code == 200
    item = client.get("/api/products", params={"search": "SKU-0041"}).json()["items"][0]
    assert item["nama_produk"] == "Kardus Arsip Jumbo" and item["berat_kg"] == 2.5


def test_stock_per_item_and_location_is_consistent(client):
    res = client.get("/api/stock/items").json()
    assert res["summary"]["total_sku"] == 40
    top = res["items"][0]
    assert top["stok"] > 0 and top["gudang"]

    detail = client.get(f"/api/stock/items/{top['sku']}").json()
    # Total stok di ringkasan = jumlah stok seluruh lokasi = jumlah stok per gudang
    assert detail["summary"]["stok"] == pytest.approx(top["stok"])
    assert sum(l["stok"] for l in detail["lokasi"]) == pytest.approx(top["stok"])
    assert sum(w["stok"] for w in detail["per_gudang"]) == pytest.approx(top["stok"])
    assert sorted(w["kode_warehouse"] for w in detail["per_gudang"] if w["stok"] > 0) == top["gudang"]
    for l in detail["lokasi"]:
        assert l["stok"] == pytest.approx(max(l["total_masuk"] - l["total_keluar"], 0))
    assert detail["riwayat"]

    # Filter gudang hanya menghitung lokasi milik gudang itu
    wh = top["gudang"][0]
    filtered = client.get("/api/stock/items", params={"kode_warehouse": wh, "search": top["sku"]}).json()["items"][0]
    expected = sum(w["stok"] for w in detail["per_gudang"] if w["kode_warehouse"] == wh)
    assert filtered["stok"] == pytest.approx(expected)

    assert client.get("/api/stock/items/SKU-9999").status_code == 404


def test_capacity_report(client):
    res = client.get("/api/capacity").json()
    assert len(res["warehouses"]) == 5
    assert len(res["locations"]) == 40
    for w in res["warehouses"]:
        assert w["utilisasi_pct"] == pytest.approx(round(w["terpakai_unit"] / w["kapasitas_total"] * 100, 1))
        assert w["sisa_unit"] == pytest.approx(max(w["kapasitas_total"] - w["terpakai_unit"], 0))
    total_used = sum(w["terpakai_unit"] for w in res["warehouses"])
    assert res["summary"]["terpakai_unit"] == pytest.approx(total_used)
    assert sum(l["terpakai_unit"] for l in res["locations"]) == pytest.approx(total_used)

    one = client.get("/api/capacity", params={"kode_warehouse": "WH-JKT-01"}).json()
    assert [w["kode_warehouse"] for w in one["warehouses"]] == ["WH-JKT-01"]
    assert all(l["kode_warehouse"] == "WH-JKT-01" for l in one["locations"])


def test_contract_fee_and_period_calculation():
    base = {"id": "x", "no_kontrak": "K", "kode_customer": "C", "kode_warehouse": "W", "tarif_bulanan": 30_000_000, "kapasitas_unit": 10, "status_kontrak": "AKTIF"}
    c = ws._enrich_contract({**base, "tanggal_mulai": date(2026, 1, 1), "tanggal_selesai": date(2026, 12, 31)}, today=date(2026, 3, 15), with_schedule=True)
    assert c["durasi_bulan"] == 12
    assert c["total_nilai"] == 360_000_000
    assert c["bulan_berjalan"] == 3 and c["tagihan_berjalan"] == 90_000_000
    assert c["sisa_nilai"] == 270_000_000
    assert c["status_masa"] == "AKTIF"
    assert len(c["jadwal_tagihan"]) == 12
    assert c["jadwal_tagihan"][1]["mulai"] == "2026-02-01" and c["jadwal_tagihan"][1]["selesai"] == "2026-02-28"

    assert ws._enrich_contract({**base, "tanggal_mulai": date(2026, 1, 1), "tanggal_selesai": date(2026, 12, 31)}, today=date(2026, 12, 10))["status_masa"] == "SEGERA BERAKHIR"
    assert ws._enrich_contract({**base, "tanggal_mulai": date(2026, 1, 1), "tanggal_selesai": date(2026, 12, 31)}, today=date(2027, 1, 2))["status_masa"] == "BERAKHIR"
    future = ws._enrich_contract({**base, "tanggal_mulai": date(2027, 1, 1), "tanggal_selesai": date(2027, 6, 30)}, today=date(2026, 12, 1))
    assert future["status_masa"] == "BELUM MULAI" and future["tagihan_berjalan"] == 0 and future["durasi_bulan"] == 6
    # Tanggal 31 Jan + 1 bulan -> akhir Februari
    assert ws._add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


def test_contract_crud_and_capacity_guard(client):
    cust = client.masters["master_customer"][0]["kode_customer"]
    body = {"kode_customer": cust, "kode_warehouse": "WH-JKT-01", "tanggal_mulai": "2026-01-01", "durasi_bulan": 12, "kapasitas_unit": 2000}
    res = client.post("/api/contracts", json=body)
    assert res.status_code == 201, res.text
    k = res.json()
    assert k["tarif_bulanan"] == 30_000_000  # tarif default
    assert k["tanggal_selesai"] == "2026-12-31"
    assert k["total_nilai"] == 360_000_000
    assert len(k["jadwal_tagihan"]) == 12
    assert k["no_kontrak"].startswith("KTR-202601-")

    # Melebihi kapasitas gudang pada periode yang sama -> 409
    over = client.post("/api/contracts", json={**body, "kapasitas_unit": 10_000_000})
    assert over.status_code == 409 and "Kapasitas gudang" in over.json()["detail"]
    # Referensi fiktif & tanggal terbalik ditolak
    assert client.post("/api/contracts", json={**body, "kode_customer": "CUST-FIKTIF"}).status_code == 400
    assert client.post("/api/contracts", json={**body, "durasi_bulan": None, "tanggal_selesai": "2025-01-01"}).status_code == 400

    upd = client.put(f"/api/contracts/{k['id']}", json={**body, "tarif_bulanan": 35_000_000, "durasi_bulan": 6})
    assert upd.status_code == 200
    assert upd.json()["total_nilai"] == 210_000_000 and upd.json()["tanggal_selesai"] == "2026-06-30"

    lst = client.get("/api/contracts", params={"search": cust}).json()
    assert lst["total"] == 1 and lst["default_tarif_bulanan"] == 30_000_000

    cap = client.get("/api/capacity", params={"kode_warehouse": "WH-JKT-01"}).json()["warehouses"][0]
    assert cap["kapasitas_dikontrak"] in (0, 2000)  # tergantung apakah kontrak masih berjalan hari ini

    assert client.delete(f"/api/contracts/{k['id']}").status_code == 200
    assert client.get(f"/api/contracts/{k['id']}").status_code == 404


def test_check_preview_detects_problems(client):
    bad = {
        "header": {"no_dokumen": "", "tanggal_booking": "24/11/2026", "kode_warehouse": "WH-JKT-01", "kode_customer": "CUST-XXX"},
        "details": [
            {"sku": "SKU-0001", "kode_lokasi": "LOC-SBY-A01", "qty_booking": "5 pcs", "satuan": "BOX"},
            {"sku": "SKU-FIKTIF", "kode_lokasi": "LOC-JKT-A01", "qty_booking": "-3", "satuan": "PCS"},
        ],
    }
    res = client.post("/api/checks/preview/booking", json=bad).json()
    assert res["status"] == "GAGAL"
    hc = {c["kode"]: c["status"] for c in res["header_checks"]}
    assert hc["NO_DOKUMEN"] == "FAIL" and hc["TANGGAL"] == "WARN" and hc["MITRA"] == "FAIL"
    l1 = {c["kode"]: c["status"] for c in res["items"][0]["checks"]}
    assert l1["LOKASI"] == "FAIL"  # lokasi milik gudang lain
    assert l1["QTY"] == "WARN" and l1["SATUAN"] == "WARN"
    l2 = {c["kode"]: c["status"] for c in res["items"][1]["checks"]}
    assert l2["SKU"] == "FAIL" and l2["QTY"] == "FAIL"

    # Inbound yang benar tidak memiliki kesalahan fatal
    prod = next(p for p in client.masters["master_produk"] if p["sku"] == "SKU-0002")
    loc = next(l for l in client.masters["master_lokasi"] if l["kode_warehouse"] == "WH-JKT-01")
    good = {
        "header": {
            "no_dokumen": "INB-UJI-0001", "tanggal_inbound": "2026-11-20", "kode_warehouse": "WH-JKT-01",
            "kode_supplier": client.masters["master_supplier"][0]["kode_supplier"], "status_dokumen": "DITERIMA",
        },
        "details": [{"sku": "SKU-0002", "kode_lokasi": loc["kode_lokasi"], "qty": "10", "satuan": prod["satuan_standar"], "kondisi_barang": "BAIK"}],
    }
    ok = client.post("/api/checks/preview/inbound", json=good).json()
    assert ok["summary"]["fail"] == 0, ok
    assert ok["status"] in ("LOLOS", "PERLU PERHATIAN")


def test_check_submit_and_status_in_transaction_list(client):
    lst = client.get("/api/transactions/shipment", params={"limit": 5}).json()
    assert lst["items"] and all(it["cek_hasil"] is None for it in lst["items"])
    target = lst["items"][0]

    auto = client.get(f"/api/transactions/shipment/{target['id']}/check").json()
    assert auto["status"] in ("LOLOS", "PERLU PERHATIAN", "GAGAL")
    assert auto["riwayat"] == []
    # No. dokumen transaksi sendiri tidak boleh dianggap duplikat
    assert {c["kode"]: c["status"] for c in auto["header_checks"]}["NO_DOKUMEN"] == "OK"

    sub = client.post(
        f"/api/transactions/shipment/{target['id']}/check",
        json={"hasil": "TIDAK_SESUAI", "diperiksa_oleh": "Budi", "catatan": "1 dus penyok", "items": [{"line_no": 1, "qty_diperiksa": "9", "sesuai": False}]},
    )
    assert sub.status_code == 201
    riwayat = sub.json()["riwayat"]
    assert len(riwayat) == 1 and riwayat[0]["hasil"] == "TIDAK_SESUAI" and riwayat[0]["items"][0]["qty_diperiksa"] == "9"

    after = client.get("/api/transactions/shipment", params={"limit": 5}).json()["items"]
    row = next(it for it in after if it["id"] == target["id"])
    assert row["cek_hasil"] == "TIDAK_SESUAI" and row["cek_oleh"] == "Budi"

    ov = client.get("/api/checks").json()
    ship = next(p for p in ov["per_transaksi"] if p["trx_type"] == "shipment")
    assert ship["sudah_dicek"] == 1 and ship["tidak_sesuai"] == 1 and ship["belum_dicek"] == ship["total_transaksi"] - 1
    assert ov["summary"]["total_pemeriksaan"] == 1

    assert client.post(f"/api/transactions/shipment/{target['id']}/check", json={"hasil": "OK", "diperiksa_oleh": "Budi"}).status_code == 422
    assert client.get("/api/transactions/shipment/bukan-uuid/check").status_code == 400


def test_operational_csv_exports_and_saved_inbound_capacity_warning(client):
    # Export CSV untuk kapasitas, stok per item, dan kontrak
    csv_cap = client.get("/api/capacity/export.csv", params={"kode_warehouse": "WH-JKT-01"})
    assert csv_cap.status_code == 200 and "text/csv" in csv_cap.headers["content-type"]
    assert "kode_lokasi" in csv_cap.text and "LOC-JKT-" in csv_cap.text

    csv_stk = client.get("/api/stock/items/export.csv")
    assert csv_stk.status_code == 200 and "text/csv" in csv_stk.headers["content-type"]
    assert "sku" in csv_stk.text and "SKU-0001" in csv_stk.text

    cust = client.masters["master_customer"][0]["kode_customer"]
    created_ktr = client.post(
        "/api/contracts",
        json={"kode_customer": cust, "kode_warehouse": "WH-JKT-01", "tanggal_mulai": "2026-01-01", "durasi_bulan": 3, "kapasitas_unit": 1000},
    )
    assert created_ktr.status_code == 201
    csv_ktr = client.get("/api/contracts/export.csv")
    assert csv_ktr.status_code == 200 and "text/csv" in csv_ktr.headers["content-type"]
    assert "no_kontrak" in csv_ktr.text and created_ktr.json()["no_kontrak"] in csv_ktr.text

    # Cek inbound tersimpan yang melebihi kapasitas rak tetap memunculkan WARN KAPASITAS
    loc = next(l for l in client.masters["master_lokasi"] if l["kode_warehouse"] == "WH-JKT-01")
    over_qty = int(loc["kapasitas_unit"]) + 500
    inb = client.post(
        "/api/transactions/inbound",
        json={
            "header": {
                "no_dokumen": "INB-OVERCAP-001",
                "tanggal_inbound": "2026-11-24",
                "kode_warehouse": "WH-JKT-01",
                "kode_supplier": client.masters["master_supplier"][0]["kode_supplier"],
                "status_dokumen": "DITERIMA",
            },
            "details": [
                {"sku": "SKU-0001", "kode_lokasi": loc["kode_lokasi"], "qty": str(over_qty), "satuan": "PCS", "kondisi_barang": "BAIK"}
            ],
        },
    )
    assert inb.status_code == 201
    chk = client.get(f"/api/transactions/inbound/{inb.json()['header']['id']}/check")
    assert chk.status_code == 200
    kap_chk = next(c for c in chk.json()["items"][0]["checks"] if c["kode"] == "KAPASITAS")
    assert kap_chk["status"] == "WARN" and "melebihi kapasitas" in kap_chk["pesan"]
