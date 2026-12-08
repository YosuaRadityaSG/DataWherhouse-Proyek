"""Generator data master, transaksi warehouse, dan injeksi data kotor ("orang rese").

Digunakan oleh:
1. scripts/seed_oltp.py untuk seeding deterministik 1000 header per transaksi (~5% kotor).
2. Backend API endpoint /api/spam untuk demo "Spam & Orang Rese" di frontend.
"""

from __future__ import annotations

import random
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from faker import Faker

# Zona waktu WIB (+07:00)
WIB = timezone(timedelta(hours=7))

# Rentang tanggal 10 tahun terakhir sampai 24 Nov 2026
DATE_END = date(2026, 11, 24)
DATE_START = date(2016, 11, 25)
DEFAULT_SEED = 20261124

# Jenis data kotor minimal (semua 8 kategori wajib)
DIRTY_TYPES = [
    "FORMAT_TANGGAL_BERAGAM",
    "QTY_TIDAK_VALID",
    "SPASI_CASING_ACAK",
    "TYPO_NAMA_STATUS",
    "KOLOM_WAJIB_KOSONG",
    "DUPLICATE_DOCUMENT",
    "SATUAN_TIDAK_KONSISTEN",
    "KODE_MASTER_TIDAK_ADA",
]

# Daftar nilai kotor terstruktur
DIRTY_STATUS_MAP = {
    "inbound": ["teriam", "selesia", "slsai", "complet", "drft", "btal"],
    "stock_opname": ["terverfikasi", "verif", "selesia", "prosess", "proes"],
    "booking": ["konfirm", "confrmed", "pnding", "relesed", "cancled"],
    "sorting": ["siap_mut", "sap_muat", "pross_sorting", "selesia"],
    "shipment": ["dikirm", "dikriim", "dlm_perjalanan", "terkirm", "btal"],
}

DIRTY_UNITS = ["buah", "bh", "pcs", "Pcs", "unit", "unt", "dus", "karton", "ktn", "kilogram", "gram", "gr"]
DIRTY_QTYS_UNFIXABLE = ["-5", "-12", "0", "lima puluh kotak", "dua belas", "N/A", "kosong", "abc"]
DIRTY_QTYS_FIXABLE = ["10 pcs", "25 unit", "15 dus"]
INVALID_DATES = ["32-13-2026", "tgl-ngasal", "2026/99/01", "bukan-tanggal"]

DOC_PREFIX = {
    "inbound": "INB",
    "stock_opname": "SO",
    "booking": "BKG",
    "sorting": "SRT",
    "shipment": "SHP",
}


def _det_uuid(rng: random.Random) -> str:
    """UUID deterministik berbasis random.Random."""
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def _messy_case_space(text: str, rng: random.Random) -> str:
    """Mengacak huruf besar-kecil dan menambah spasi berlebih."""
    chars = [c.upper() if rng.random() > 0.5 else c.lower() for c in text]
    return f"  {''.join(chars)}   "


def _format_dirty_date(d: date, rng: random.Random) -> tuple[str, bool]:
    """Mengembalikan (string_tanggal_kotor, is_fixable)."""
    if rng.random() < 0.25:
        return rng.choice(INVALID_DATES), False
    bulan_en = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    fmt_choice = rng.randint(0, 4)
    if fmt_choice == 0:
        return d.strftime("%d/%m/%Y"), True
    if fmt_choice == 1:
        return d.strftime("%Y.%m.%d"), True
    if fmt_choice == 2:
        return f"{d.day:02d}-{bulan_en[d.month - 1]}-{d.year}", True
    if fmt_choice == 3:
        return d.strftime("%Y/%m/%d"), True
    return f"{d.day:02d} {bulan_en[d.month - 1]} {d.year}", True


def generate_master_data(seed: int = DEFAULT_SEED, base_ts: datetime | None = None) -> dict[str, list[dict[str, Any]]]:
    """Menghasilkan seluruh dataset 9 tabel master secara deterministik (Faker id_ID)."""
    rng = random.Random(seed)
    fake = Faker("id_ID")
    fake.seed_instance(seed)

    ts = base_ts or datetime(2016, 11, 1, 8, 0, 0, tzinfo=WIB)

    # 1. Warehouse (5 gudang)
    wh_specs = [
        ("WH-JKT-01", "Gudang Pusat Jakarta Utara", "Jakarta Utara", 50000),
        ("WH-SBY-01", "Gudang Regional Surabaya", "Surabaya", 38000),
        ("WH-BDG-01", "Gudang Distribusi Bandung", "Bandung", 25000),
        ("WH-SMG-01", "Gudang Transit Semarang", "Semarang", 22000),
        ("WH-MDN-01", "Gudang Hub Medan", "Medan", 28000),
    ]
    warehouses = [
        {
            "id": _det_uuid(rng),
            "kode_warehouse": kode,
            "nama_warehouse": nama,
            "kota": kota,
            "alamat": fake.street_address() + f", {kota}",
            "kapasitas_total": kap,
            "status_aktif": "AKTIF",
            "created_at": ts,
            "updated_at": ts,
            "is_deleted": False,
        }
        for kode, nama, kota, kap in wh_specs
    ]

    # 2. Lokasi / Rak / Bin (8 lokasi per warehouse = 40 lokasi)
    # Distribusi bobot kapasitas per rak (total bobot = 1.00) agar jumlah kapasitas rak
    # sama persis dengan kapasitas_total gudang dan realistis untuk 1000 transaksi.
    rack_weights = [0.09, 0.10, 0.11, 0.12, 0.13, 0.14, 0.15, 0.16]
    lokasi_list: list[dict[str, Any]] = []
    for wh in warehouses:
        kode_wh = wh["kode_warehouse"]
        short_wh = kode_wh.split("-")[1]
        wh_kap = int(wh["kapasitas_total"])
        allocated = 0
        for idx in range(1, 9):
            zona = ["ZONA-A", "ZONA-B", "ZONA-C", "ZONA-COLD"][(idx - 1) % 4]
            lorong = f"L{((idx - 1) // 2) + 1:02d}"
            rak = f"R{idx:02d}"
            bin_code = f"B{(idx % 3) + 1:02d}"
            if idx < 8:
                kap_rak = int(round(wh_kap * rack_weights[idx - 1]))
                allocated += kap_rak
            else:
                kap_rak = max(100, wh_kap - allocated)
            lokasi_list.append(
                {
                    "id": _det_uuid(rng),
                    "kode_lokasi": f"LOC-{short_wh}-{zona[-1]}{idx:02d}",
                    "kode_warehouse": kode_wh,
                    "zona": zona,
                    "lorong": lorong,
                    "rak": rak,
                    "bin": bin_code,
                    "kapasitas_unit": kap_rak,
                    "status_aktif": "AKTIF",
                    "created_at": ts,
                    "updated_at": ts,
                    "is_deleted": False,
                }
            )

    # 3. Kategori Produk (6 kategori)
    kat_specs = [
        ("KAT-ELEK", "Elektronik & Perangkat", "Barang elektronik industri dan ritel"),
        ("KAT-FMCG", "Konsumsi & FMCG", "Produk makanan kemasan dan kebutuhan harian"),
        ("KAT-OTOM", "Suku Cadang Otomotif", "Komponen kendaraan dan pelumas"),
        ("KAT-FARM", "Farmasi & Alat Kesehatan", "Obat-obatan dan perlengkapan medis"),
        ("KAT-BANG", "Material Bangunan", "Peralatan konstruksi dan bahan bangunan"),
        ("KAT-TEKS", "Tekstil & Garmen", "Kain, seragam, dan produk tekstil"),
    ]
    kategori_list = [
        {
            "id": _det_uuid(rng),
            "kode_kategori": kode,
            "nama_kategori": nama,
            "deskripsi": desk,
            "created_at": ts,
            "updated_at": ts,
            "is_deleted": False,
        }
        for kode, nama, desk in kat_specs
    ]

    # 4. Produk (40 SKU)
    produk_names = [
        "Scanner Barcode Wireless", "Printer Thermal Resi", "Router Gudang Industri", "Monitor CCTV 4K",
        "Baterai Forklift 48V", "Timbangan Digital 150kg", "Air Mineral Galon 19L", "Minyak Goreng Kemasan 2L",
        "Kopi Instan Karton", "Susu UHT Full Cream", "Mie Instan Box 40pcs", "Biskuit Kaleng Assorted",
        "Oli Mesin Diesel 5L", "Kampas Rem Truk Heavy", "Filter Udara Truk", "Ban Radial Niaga 16R",
        "Aki Kering 12V 100Ah", "Lampu LED Sorot Gudang", "Masker Medis Box 50", "Hand Sanitizer 5L",
        "Sarung Tangan Nitril", "Termometer Inframerah", "Kotak P3K Standar", "Perban Steril Roll",
        "Cat Tembok Interior 20kg", "Pipa PVC 4 Inch", "Kabel Listrik NYM 50m", "Baut Baja M12 Box",
        "Kunci Pas Set 12pcs", "Helm Proyek SNI", "Rompi Safety Reflektif", "Sepatu Boot Safety",
        "Kain Katun Combed Roll", "Benang Jahit Industri", "Seragam Kerja Gudang", "Handuk Hotel Lusin",
        "Stretch Film Wrapping", "Lakban Bening 48mm Box", "Kardus Packing 40x30x30", "Pallet Plastik Heavy Duty",
    ]
    produk_list: list[dict[str, Any]] = []
    for i, nama in enumerate(produk_names, start=1):
        kat = kategori_list[(i - 1) % len(kategori_list)]
        satuan = rng.choice(["PCS", "BOX", "KG", "LITER", "PALLET"]) if i % 4 == 0 else "PCS"
        produk_list.append(
            {
                "id": _det_uuid(rng),
                "sku": f"SKU-{i:04d}",
                "nama_produk": nama,
                "kode_kategori": kat["kode_kategori"],
                "satuan_standar": satuan,
                "berat_kg": Decimal(str(round(rng.uniform(0.3, 28.0), 3))),
                "status_aktif": "AKTIF",
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    # 5. Supplier (20 supplier)
    supplier_list: list[dict[str, Any]] = []
    for i in range(1, 21):
        kota = fake.city()
        supplier_list.append(
            {
                "id": _det_uuid(rng),
                "kode_supplier": f"SUP-{i:03d}",
                "nama_supplier": fake.company(),
                "alamat": fake.street_address(),
                "kota": kota,
                "telepon": fake.phone_number(),
                "email": f"supply{i:03d}@{fake.free_email_domain()}",
                "kategori_pemasok": rng.choice(["PRINSIPAL", "DISTRIBUTOR", "IMPORTIR", "MANUFAKTUR"]),
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    # 6. Customer (30 customer)
    customer_list: list[dict[str, Any]] = []
    for i in range(1, 31):
        customer_list.append(
            {
                "id": _det_uuid(rng),
                "kode_customer": f"CUST-{i:03d}",
                "nama_customer": fake.company(),
                "tier_customer": rng.choice(["PLATINUM", "GOLD", "SILVER", "REGULER"]),
                "alamat": fake.street_address(),
                "kota": fake.city(),
                "telepon": fake.phone_number(),
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    # 7. Karyawan (25 karyawan tersebar di 5 warehouse)
    jabatan_list = ["Admin Gudang", "Operator Receiving", "Petugas Opname", "Koordinator Sorting", "Dispatcher"]
    dept_list = ["Inbound", "Inventory Control", "Outbound", "Logistik", "Operasional"]
    karyawan_list: list[dict[str, Any]] = []
    for i in range(1, 26):
        wh = warehouses[(i - 1) % len(warehouses)]
        karyawan_list.append(
            {
                "id": _det_uuid(rng),
                "kode_karyawan": f"EMP-{i:03d}",
                "nama_karyawan": fake.name(),
                "jabatan": jabatan_list[(i - 1) % len(jabatan_list)],
                "departemen": dept_list[(i - 1) % len(dept_list)],
                "kode_warehouse": wh["kode_warehouse"],
                "status_aktif": "AKTIF",
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    # 8. Kendaraan / Truk (15 unit)
    plat_prefix = ["B", "L", "D", "H", "BK"]
    jenis_truk = ["CDD Box", "CDE Engkel", "Fuso Wingbox", "Tronton", "Pickup Box"]
    kendaraan_list: list[dict[str, Any]] = []
    for i in range(1, 16):
        pref = plat_prefix[(i - 1) % len(plat_prefix)]
        nomor = rng.randint(1000, 9999)
        huruf = "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ", k=2))
        kendaraan_list.append(
            {
                "id": _det_uuid(rng),
                "kode_kendaraan": f"TRK-{i:03d}",
                "no_plat": f"{pref} {nomor} {huruf}",
                "jenis_truk": jenis_truk[(i - 1) % len(jenis_truk)],
                "kapasitas_kg": Decimal(str(rng.choice([2000, 4000, 8000, 12000, 18000]))),
                "status_kendaraan": "TERSEDIA",
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    # 9. Driver (15 driver)
    driver_list: list[dict[str, Any]] = []
    for i in range(1, 16):
        driver_list.append(
            {
                "id": _det_uuid(rng),
                "kode_driver": f"DRV-{i:03d}",
                "nama_driver": fake.name(),
                "no_sim": f"SIM-B2-{rng.randint(10000000, 99999999)}",
                "telepon": fake.phone_number(),
                "status_driver": "AKTIF",
                "created_at": ts,
                "updated_at": ts,
                "is_deleted": False,
            }
        )

    return {
        "master_warehouse": warehouses,
        "master_lokasi": lokasi_list,
        "master_kategori_produk": kategori_list,
        "master_produk": produk_list,
        "master_supplier": supplier_list,
        "master_customer": customer_list,
        "master_karyawan": karyawan_list,
        "master_kendaraan": kendaraan_list,
        "master_driver": driver_list,
    }


def _build_clean_header_and_details(
    trx_type: str,
    seq_no: int,
    trx_date: date,
    audit_ts: datetime,
    masters: dict[str, list[dict[str, Any]]],
    rng: random.Random,
    num_details: int,
    *,
    wh_weights: list[int] | None = None,
    wh_locs_map: dict[str, list[dict[str, Any]]] | None = None,
    wh_emps_map: dict[str, list[dict[str, Any]]] | None = None,
    large_scale: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Membangun 1 transaksi header + N detail yang valid dan bersih."""
    # Pilih gudang secara proporsional terhadap kapasitas_total agar utilisasi antar gudang seimbang
    if wh_weights is None:
        wh_weights = [max(1, int(w.get("kapasitas_total") or 1)) for w in masters["master_warehouse"]]
    wh = rng.choices(masters["master_warehouse"], weights=wh_weights, k=1)[0]
    wh_code = wh["kode_warehouse"]
    if wh_locs_map is not None:
        wh_locs = wh_locs_map.get(wh_code) or masters["master_lokasi"]
    else:
        wh_locs = sorted(
            [loc for loc in masters["master_lokasi"] if loc["kode_warehouse"] == wh_code],
            key=lambda x: str(x["kode_lokasi"]),
        ) or masters["master_lokasi"]
    if wh_emps_map is not None:
        wh_emps = wh_emps_map.get(wh_code) or masters["master_karyawan"]
    else:
        wh_emps = [emp for emp in masters["master_karyawan"] if emp["kode_warehouse"] == wh_code]
    emp = rng.choice(wh_emps or masters["master_karyawan"])

    header_id = _det_uuid(rng)
    doc_no = f"{DOC_PREFIX[trx_type]}-{trx_date.strftime('%Y%m')}-{seq_no:05d}"
    date_str = trx_date.isoformat()

    if trx_type == "inbound":
        sup = rng.choice(masters["master_supplier"])
        trk = rng.choice(masters["master_kendaraan"])
        header = {
            "id": header_id,
            "no_dokumen": doc_no,
            "tanggal_inbound": date_str,
            "kode_warehouse": wh_code,
            "kode_supplier": sup["kode_supplier"],
            "nama_supplier_input": sup["nama_supplier"],
            "kode_karyawan_penerima": emp["kode_karyawan"],
            "no_surat_jalan": f"SJ-{trx_date.strftime('%y%m%d')}-{seq_no:04d}",
            "no_plat_pengirim": trk["no_plat"],
            "status_dokumen": rng.choice(["DITERIMA", "SELESAI"]),
            "catatan": f"Penerimaan rutin di {wh_code}",
            "created_at": audit_ts,
            "updated_at": audit_ts,
            "is_deleted": False,
        }
    elif trx_type == "stock_opname":
        header = {
            "id": header_id,
            "no_dokumen": doc_no,
            "tanggal_opname": date_str,
            "kode_warehouse": wh_code,
            "kode_karyawan_petugas": emp["kode_karyawan"],
            "nama_petugas_input": emp["nama_karyawan"],
            "status_opname": rng.choice(["TERVERIFIKASI", "SELESAI"]),
            "catatan": f"Stock opname berkala {wh_code}",
            "created_at": audit_ts,
            "updated_at": audit_ts,
            "is_deleted": False,
        }
    elif trx_type == "booking":
        cust = rng.choice(masters["master_customer"])
        exp_date = trx_date + timedelta(days=rng.randint(2, 14))
        if large_scale and trx_date < date(2026, 6, 1):
            st_bkg = "CANCELLED" if rng.random() < 0.85 else rng.choice(["CONFIRMED", "RELEASED"])
        else:
            st_bkg = rng.choice(["CONFIRMED", "RELEASED", "PENDING"])
        header = {
            "id": header_id,
            "no_dokumen": doc_no,
            "tanggal_booking": date_str,
            "tanggal_expired_booking": exp_date.isoformat(),
            "kode_warehouse": wh_code,
            "kode_customer": cust["kode_customer"],
            "nama_customer_input": cust["nama_customer"],
            "kode_karyawan_admin": emp["kode_karyawan"],
            "status_booking": st_bkg,
            "prioritas": rng.choice(["NORMAL", "NORMAL", "URGENT"]),
            "catatan": f"Alokasi stok untuk {cust['nama_customer']}",
            "created_at": audit_ts,
            "updated_at": audit_ts,
            "is_deleted": False,
        }
    elif trx_type == "sorting":
        trk = rng.choice(masters["master_kendaraan"])
        header = {
            "id": header_id,
            "no_dokumen": doc_no,
            "tanggal_sorting": date_str,
            "kode_warehouse": wh_code,
            "no_booking_ref": f"BKG-{trx_date.strftime('%Y%m')}-{max(1, seq_no):05d}",
            "kode_karyawan_sorter": emp["kode_karyawan"],
            "kode_kendaraan_target": trk["kode_kendaraan"],
            "no_plat_target": trk["no_plat"],
            "zona_staging": rng.choice(["STAGING-A", "STAGING-B", "DOCK-1", "DOCK-2"]),
            "status_sorting": rng.choice(["SIAP_MUAT", "SELESAI"]),
            "catatan": f"Sorting muatan {trk['kode_kendaraan']}",
            "created_at": audit_ts,
            "updated_at": audit_ts,
            "is_deleted": False,
        }
    elif trx_type == "shipment":
        cust = rng.choice(masters["master_customer"])
        trk = rng.choice(masters["master_kendaraan"])
        drv = rng.choice(masters["master_driver"])
        eta = trx_date + timedelta(days=rng.randint(1, 5))
        header = {
            "id": header_id,
            "no_dokumen": doc_no,
            "tanggal_berangkat": date_str,
            "tanggal_tiba_estimasi": eta.isoformat(),
            "kode_warehouse_asal": wh_code,
            "kode_customer": cust["kode_customer"],
            "nama_customer_input": cust["nama_customer"],
            "kode_kendaraan": trk["kode_kendaraan"],
            "no_plat_input": trk["no_plat"],
            "kode_driver": drv["kode_driver"],
            "nama_driver_input": drv["nama_driver"],
            "kode_karyawan_dispatcher": emp["kode_karyawan"],
            "status_shipment": rng.choice(["DIKIRIM", "DALAM_PERJALANAN", "TERKIRIM"]),
            "ongkos_kirim": str(rng.randrange(250000, 4500000, 50000)),
            "catatan": f"Pengiriman menuju {cust['kota']}",
            "created_at": audit_ts,
            "updated_at": audit_ts,
            "is_deleted": False,
        }
    else:
        raise ValueError(f"Jenis transaksi tidak dikenal: {trx_type}")

    details: list[dict[str, Any]] = []
    chosen_products = rng.sample(masters["master_produk"], k=num_details)
    for line_no, prod in enumerate(chosen_products, start=1):
        # Fixed-bin slotting: setiap SKU menempati rak tetap di masing-masing gudang
        # agar arus inbound, booking, dan shipment seimbang dan realistis saat dicek stoknya.
        try:
            sku_num = int(str(prod["sku"]).split("-")[-1])
        except (ValueError, IndexError):
            sku_num = line_no
        loc = wh_locs[(sku_num - 1) % len(wh_locs)]

        # Rentang qty realistis: inbound (restock) lebih besar daripada shipment & booking
        if large_scale:
            if trx_type == "inbound":
                qty_val = rng.randint(10, 15)
            elif trx_type == "shipment":
                qty_val = rng.randint(10, 14)
            elif trx_type == "booking":
                qty_val = rng.randint(1, 2)
            elif trx_type == "sorting":
                qty_val = rng.randint(5, 12)
            else:
                qty_val = rng.randint(5, 15)
        elif trx_type == "inbound":
            qty_val = rng.randint(50, 140)
        elif trx_type == "shipment":
            qty_val = rng.randint(10, 65)
        elif trx_type == "booking":
            qty_val = rng.randint(5, 45)
        elif trx_type == "sorting":
            qty_val = rng.randint(10, 60)
        else:  # stock_opname
            qty_val = rng.randint(15, 90)
        berat = round(float(prod["berat_kg"]) * qty_val, 3)

        if trx_type == "inbound":
            det = {
                "id": _det_uuid(rng),
                "header_id": header_id,
                "line_no": line_no,
                "sku": prod["sku"],
                "nama_produk_input": prod["nama_produk"],
                "kode_lokasi": loc["kode_lokasi"],
                "qty": str(qty_val),
                "satuan": prod["satuan_standar"],
                "kondisi_barang": "BAIK",
                "created_at": audit_ts,
                "updated_at": audit_ts,
                "is_deleted": False,
            }
        elif trx_type == "stock_opname":
            selisih = rng.choice([0, 0, 0, -2, -1, 1, 2])
            qty_fisik = max(1, qty_val + selisih)
            det = {
                "id": _det_uuid(rng),
                "header_id": header_id,
                "line_no": line_no,
                "sku": prod["sku"],
                "kode_lokasi": loc["kode_lokasi"],
                "qty_sistem": str(qty_val),
                "qty_fisik": str(qty_fisik),
                "satuan": prod["satuan_standar"],
                "keterangan_selisih": "Sesuai" if qty_fisik == qty_val else "Selisih perhitungan fisik",
                "created_at": audit_ts,
                "updated_at": audit_ts,
                "is_deleted": False,
            }
        elif trx_type == "booking":
            det = {
                "id": _det_uuid(rng),
                "header_id": header_id,
                "line_no": line_no,
                "sku": prod["sku"],
                "kode_lokasi": loc["kode_lokasi"],
                "qty_booking": str(qty_val),
                "satuan": prod["satuan_standar"],
                "created_at": audit_ts,
                "updated_at": audit_ts,
                "is_deleted": False,
            }
        elif trx_type == "sorting":
            det = {
                "id": _det_uuid(rng),
                "header_id": header_id,
                "line_no": line_no,
                "sku": prod["sku"],
                "kode_lokasi_asal": loc["kode_lokasi"],
                "qty_sorted": str(qty_val),
                "satuan": prod["satuan_standar"],
                "no_koli": f"KOLI-{seq_no:04d}-{line_no}",
                "berat_total_kg": str(berat),
                "hasil_qc": "LOLOS",
                "created_at": audit_ts,
                "updated_at": audit_ts,
                "is_deleted": False,
            }
        else:  # shipment
            det = {
                "id": _det_uuid(rng),
                "header_id": header_id,
                "line_no": line_no,
                "sku": prod["sku"],
                "kode_lokasi_asal": loc["kode_lokasi"],
                "qty_kirim": str(qty_val),
                "satuan": prod["satuan_standar"],
                "berat_kg": str(berat),
                "created_at": audit_ts,
                "updated_at": audit_ts,
                "is_deleted": False,
            }
        details.append(det)

    return header, details


def _apply_dirty_mutation(
    trx_type: str,
    header: dict[str, Any],
    details: list[dict[str, Any]],
    dirty_kind: str,
    trx_date: date,
    existing_clean_docs: list[str],
    rng: random.Random,
) -> None:
    """Menyuntikkan 1 dari 8 kategori data kotor secara terkendali ke header/detail."""
    date_field_map = {
        "inbound": "tanggal_inbound",
        "stock_opname": "tanggal_opname",
        "booking": "tanggal_booking",
        "sorting": "tanggal_sorting",
        "shipment": "tanggal_berangkat",
    }
    wh_field = "kode_warehouse_asal" if trx_type == "shipment" else "kode_warehouse"
    status_field_map = {
        "inbound": "status_dokumen",
        "stock_opname": "status_opname",
        "booking": "status_booking",
        "sorting": "status_sorting",
        "shipment": "status_shipment",
    }
    qty_field_map = {
        "inbound": "qty",
        "stock_opname": "qty_fisik",
        "booking": "qty_booking",
        "sorting": "qty_sorted",
        "shipment": "qty_kirim",
    }

    target_det = details[0]

    if dirty_kind == "FORMAT_TANGGAL_BERAGAM":
        dirty_date, _ = _format_dirty_date(trx_date, rng)
        header[date_field_map[trx_type]] = dirty_date

    elif dirty_kind == "QTY_TIDAK_VALID":
        qty_col = qty_field_map[trx_type]
        if rng.random() < 0.25:
            target_det[qty_col] = rng.choice(DIRTY_QTYS_FIXABLE)
        else:
            target_det[qty_col] = rng.choice(DIRTY_QTYS_UNFIXABLE)

    elif dirty_kind == "SPASI_CASING_ACAK":
        header[wh_field] = _messy_case_space(header[wh_field], rng)
        if "nama_supplier_input" in header:
            header["nama_supplier_input"] = _messy_case_space(header["nama_supplier_input"], rng)
        if "nama_customer_input" in header:
            header["nama_customer_input"] = _messy_case_space(header["nama_customer_input"], rng)
        if "no_plat_pengirim" in header:
            header["no_plat_pengirim"] = _messy_case_space(header["no_plat_pengirim"], rng)
        if "no_plat_target" in header:
            header["no_plat_target"] = _messy_case_space(header["no_plat_target"], rng)
        if "no_plat_input" in header:
            header["no_plat_input"] = _messy_case_space(header["no_plat_input"], rng)
        target_det["sku"] = _messy_case_space(target_det["sku"], rng)

    elif dirty_kind == "TYPO_NAMA_STATUS":
        st_col = status_field_map[trx_type]
        header[st_col] = rng.choice(DIRTY_STATUS_MAP[trx_type])
        if trx_type == "inbound":
            target_det["kondisi_barang"] = rng.choice(["rsk_ringan", "bagus", "bk"])
        elif trx_type == "sorting":
            target_det["hasil_qc"] = rng.choice(["lols", "hld"])
        elif trx_type == "booking":
            header["prioritas"] = rng.choice(["urgen", "norml"])

    elif dirty_kind == "KOLOM_WAJIB_KOSONG":
        choice = rng.randint(0, 3)
        if choice == 0:
            header["no_dokumen"] = ""
        elif choice == 1:
            header[date_field_map[trx_type]] = None
        elif choice == 2:
            header[wh_field] = "   "
        else:
            target_det["sku"] = None

    elif dirty_kind == "DUPLICATE_DOCUMENT":
        if existing_clean_docs:
            header["no_dokumen"] = rng.choice(existing_clean_docs)
        else:
            # Fallback jika belum ada dokumen bersih
            header["no_dokumen"] = f"{DOC_PREFIX[trx_type]}-DUP-00001"
        # Pastikan created_at lebih baru dari dokumen awal agar konsisten jadi duplikat ke-2
        header["created_at"] = header["created_at"] + timedelta(seconds=30)
        header["updated_at"] = header["created_at"]

    elif dirty_kind == "SATUAN_TIDAK_KONSISTEN":
        for d in details:
            d["satuan"] = rng.choice(DIRTY_UNITS)

    elif dirty_kind == "KODE_MASTER_TIDAK_ADA":
        choice = rng.randint(0, 2)
        if choice == 0:
            header[wh_field] = "WH-GHOST-99"
        elif choice == 1:
            target_det["sku"] = "SKU-9999"
        else:
            loc_col = "kode_lokasi_asal" if trx_type in ("sorting", "shipment") else "kode_lokasi"
            target_det[loc_col] = "LOC-PALSU-404"


def generate_transactions(
    trx_type: str,
    count: int,
    dirty_ratio: float,
    masters: dict[str, list[dict[str, Any]]],
    seed: int = DEFAULT_SEED,
    start_seq: int = 1,
    date_start: date = DATE_START,
    date_end: date = DATE_END,
    base_audit_ts: datetime | None = None,
    use_current_ts: bool = False,
    existing_docs: list[str] | None = None,
    large_scale: bool = False,
) -> dict[str, Any]:
    """Menghasilkan batch transaksi (headers + details) beserta statistik data kotor."""
    rng = random.Random(seed)
    span_days = max(1, (date_end - date_start).days)

    dirty_count = int(round(count * dirty_ratio))
    dirty_count = max(0, min(count, dirty_count))
    dirty_indices = set(rng.sample(range(count), dirty_count))

    # Bagi merata seluruh 8 jenis kekotoran pada dirty_indices
    dirty_kind_by_idx: dict[int, str] = {}
    for k, idx in enumerate(sorted(dirty_indices)):
        dirty_kind_by_idx[idx] = DIRTY_TYPES[k % len(DIRTY_TYPES)]

    # Pre-compute lookup per warehouse sekali saja agar generasi ratusan ribu baris cepat
    wh_weights = [max(1, int(w.get("kapasitas_total") or 1)) for w in masters["master_warehouse"]]
    wh_locs_map: dict[str, list[dict[str, Any]]] = {}
    for loc in masters["master_lokasi"]:
        wh_locs_map.setdefault(loc["kode_warehouse"], []).append(loc)
    for k_wh in wh_locs_map:
        wh_locs_map[k_wh].sort(key=lambda x: str(x["kode_lokasi"]))
    wh_emps_map: dict[str, list[dict[str, Any]]] = {}
    for emp in masters["master_karyawan"]:
        wh_emps_map.setdefault(emp["kode_warehouse"], []).append(emp)

    headers: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []
    clean_docs_pool: list[str] = list(existing_docs or [])
    dirty_breakdown: dict[str, int] = {dt: 0 for dt in DIRTY_TYPES}

    default_audit = base_audit_ts or datetime(2026, 11, 24, 9, 0, 0, tzinfo=WIB)
    now_ts = datetime.now(tz=WIB)

    for i in range(count):
        seq_no = start_seq + i
        offset_days = rng.randint(0, span_days)
        trx_date = date_start + timedelta(days=offset_days)

        if use_current_ts:
            audit_ts = now_ts + timedelta(microseconds=i * 100)
        else:
            # Audit timestamp awal <= 24 Nov 2026 10:00 WIB sehingga simulasi selanjutnya > watermark
            audit_ts = default_audit - timedelta(days=span_days - offset_days) + timedelta(minutes=rng.randint(0, 59))

        num_det = rng.choice([1, 2, 2, 3])
        hdr, dets = _build_clean_header_and_details(
            trx_type=trx_type,
            seq_no=seq_no,
            trx_date=trx_date,
            audit_ts=audit_ts,
            masters=masters,
            rng=rng,
            num_details=num_det,
            wh_weights=wh_weights,
            wh_locs_map=wh_locs_map,
            wh_emps_map=wh_emps_map,
            large_scale=large_scale,
        )

        if i in dirty_indices:
            kind = dirty_kind_by_idx[i]
            _apply_dirty_mutation(
                trx_type=trx_type,
                header=hdr,
                details=dets,
                dirty_kind=kind,
                trx_date=trx_date,
                existing_clean_docs=clean_docs_pool,
                rng=rng,
            )
            dirty_breakdown[kind] += 1
        else:
            if len(clean_docs_pool) < 5000:
                clean_docs_pool.append(hdr["no_dokumen"])

        headers.append(hdr)
        details.extend(dets)

    return {
        "trx_type": trx_type,
        "headers": headers,
        "details": details,
        "stats": {
            "total_headers": len(headers),
            "total_details": len(details),
            "dirty_headers": len(dirty_indices),
            "dirty_ratio_actual": round(len(dirty_indices) / max(1, len(headers)), 4),
            "dirty_breakdown": dirty_breakdown,
        },
    }
