# Diagram ERD OLTP (CockroachDB)

Sistem OLTP pada CockroachDB terdiri atas **21 tabel**: **9 tabel master**, **10 tabel transaksi (5 Header + 5 Detail)**, dan **2 tabel operasional** (`kontrak_penyimpanan` dan `trx_pemeriksaan` di `db/oltp/02_schema_operasional.sql`).
Seluruh 21 tabel memiliki kolom `created_at`, `updated_at`, dan `is_deleted` untuk penarikan **incremental + soft delete** ke Data Lake dan Data Warehouse.

> **Catatan Desain Data Kotor**: Pada tabel transaksi (`trx_*_header` dan `trx_*_detail`), kolom yang rawan kesalahan input manusia (`tanggal_*`, `sku`, `qty*`, `satuan`, `status_*`, `no_plat*`, `nama_*_input`, `kode_*`) bertipe `STRING` tanpa constraint `FOREIGN KEY` keras atau `UNIQUE` pada `no_dokumen`. Hal ini disengaja agar simulasi data kotor (~5%) seperti kode master fiktif, duplikat dokumen, format tanggal beragam, qty teks/negatif, dan kolom wajib kosong dapat masuk ke OLTP sebelum dibersihkan di Data Lake.

```mermaid
erDiagram
    MASTER_WAREHOUSE ||--o{ MASTER_LOKASI : "memiliki rak/bin"
    MASTER_WAREHOUSE ||--o{ MASTER_KARYAWAN : "menempatkan"
    MASTER_KATEGORI_PRODUK ||--o{ MASTER_PRODUK : "mengelompokkan"

    MASTER_WAREHOUSE ||--o{ TRX_INBOUND_HEADER : "tujuan (logis)"
    MASTER_SUPPLIER ||--o{ TRX_INBOUND_HEADER : "mengirim (logis)"
    MASTER_KARYAWAN ||--o{ TRX_INBOUND_HEADER : "menerima (logis)"
    TRX_INBOUND_HEADER ||--|{ TRX_INBOUND_DETAIL : "memuat"
    MASTER_PRODUK ||--o{ TRX_INBOUND_DETAIL : "item (logis)"
    MASTER_LOKASI ||--o{ TRX_INBOUND_DETAIL : "disimpan di (logis)"

    MASTER_WAREHOUSE ||--o{ TRX_STOCK_OPNAME_HEADER : "gudang (logis)"
    MASTER_KARYAWAN ||--o{ TRX_STOCK_OPNAME_HEADER : "petugas (logis)"
    TRX_STOCK_OPNAME_HEADER ||--|{ TRX_STOCK_OPNAME_DETAIL : "memuat"
    MASTER_PRODUK ||--o{ TRX_STOCK_OPNAME_DETAIL : "item (logis)"
    MASTER_LOKASI ||--o{ TRX_STOCK_OPNAME_DETAIL : "rak (logis)"

    MASTER_WAREHOUSE ||--o{ TRX_BOOKING_HEADER : "gudang (logis)"
    MASTER_CUSTOMER ||--o{ TRX_BOOKING_HEADER : "memesan (logis)"
    MASTER_KARYAWAN ||--o{ TRX_BOOKING_HEADER : "admin (logis)"
    TRX_BOOKING_HEADER ||--|{ TRX_BOOKING_DETAIL : "memuat"
    MASTER_PRODUK ||--o{ TRX_BOOKING_DETAIL : "item (logis)"
    MASTER_LOKASI ||--o{ TRX_BOOKING_DETAIL : "lokasi (logis)"

    MASTER_WAREHOUSE ||--o{ TRX_SORTING_HEADER : "gudang (logis)"
    MASTER_KARYAWAN ||--o{ TRX_SORTING_HEADER : "sorter (logis)"
    MASTER_KENDARAAN ||--o{ TRX_SORTING_HEADER : "target truk (logis)"
    TRX_SORTING_HEADER ||--|{ TRX_SORTING_DETAIL : "memuat"
    MASTER_PRODUK ||--o{ TRX_SORTING_DETAIL : "item (logis)"
    MASTER_LOKASI ||--o{ TRX_SORTING_DETAIL : "rak asal (logis)"

    MASTER_WAREHOUSE ||--o{ TRX_SHIPMENT_HEADER : "asal (logis)"
    MASTER_CUSTOMER ||--o{ TRX_SHIPMENT_HEADER : "tujuan (logis)"
    MASTER_KENDARAAN ||--o{ TRX_SHIPMENT_HEADER : "armada (logis)"
    MASTER_DRIVER ||--o{ TRX_SHIPMENT_HEADER : "pengemudi (logis)"
    MASTER_KARYAWAN ||--o{ TRX_SHIPMENT_HEADER : "dispatcher (logis)"
    TRX_SHIPMENT_HEADER ||--|{ TRX_SHIPMENT_DETAIL : "memuat"
    MASTER_PRODUK ||--o{ TRX_SHIPMENT_DETAIL : "item (logis)"
    MASTER_LOKASI ||--o{ TRX_SHIPMENT_DETAIL : "rak asal (logis)"

    MASTER_WAREHOUSE ||--o{ KONTRAK_PENYIMPANAN : "menyewakan ruang"
    MASTER_CUSTOMER ||--o{ KONTRAK_PENYIMPANAN : "menyewa (tarif bulanan)"
    TRX_INBOUND_HEADER ||--o{ TRX_PEMERIKSAAN : "diperiksa (polimorfik)"
    TRX_STOCK_OPNAME_HEADER ||--o{ TRX_PEMERIKSAAN : "diperiksa (polimorfik)"
    TRX_BOOKING_HEADER ||--o{ TRX_PEMERIKSAAN : "diperiksa (polimorfik)"
    TRX_SORTING_HEADER ||--o{ TRX_PEMERIKSAAN : "diperiksa (polimorfik)"
    TRX_SHIPMENT_HEADER ||--o{ TRX_PEMERIKSAAN : "diperiksa (polimorfik)"

    MASTER_WAREHOUSE {
        uuid id PK
        string kode_warehouse UK
        string nama_warehouse
        string kota
        int kapasitas_total
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_LOKASI {
        uuid id PK
        string kode_lokasi UK
        string kode_warehouse
        string zona
        string lorong
        string rak
        string bin
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_KATEGORI_PRODUK {
        uuid id PK
        string kode_kategori UK
        string nama_kategori
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_PRODUK {
        uuid id PK
        string sku UK
        string nama_produk
        string kode_kategori
        string satuan_standar
        decimal berat_kg
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_SUPPLIER {
        uuid id PK
        string kode_supplier UK
        string nama_supplier
        string alamat
        string kota
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_CUSTOMER {
        uuid id PK
        string kode_customer UK
        string nama_customer
        string tier_customer
        string alamat
        string kota
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_KARYAWAN {
        uuid id PK
        string kode_karyawan UK
        string nama_karyawan
        string jabatan
        string kode_warehouse
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_KENDARAAN {
        uuid id PK
        string kode_kendaraan UK
        string no_plat
        string jenis_truk
        decimal kapasitas_kg
        timestamptz updated_at
        boolean is_deleted
    }
    MASTER_DRIVER {
        uuid id PK
        string kode_driver UK
        string nama_driver
        string no_sim
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_INBOUND_HEADER {
        uuid id PK
        string no_dokumen
        string tanggal_inbound
        string kode_warehouse
        string kode_supplier
        string status_dokumen
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_INBOUND_DETAIL {
        uuid id PK
        uuid header_id
        string sku
        string kode_lokasi
        string qty
        string satuan
        string kondisi_barang
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_STOCK_OPNAME_HEADER {
        uuid id PK
        string no_dokumen
        string tanggal_opname
        string kode_warehouse
        string status_opname
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_STOCK_OPNAME_DETAIL {
        uuid id PK
        uuid header_id
        string sku
        string kode_lokasi
        string qty_sistem
        string qty_fisik
        string satuan
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_BOOKING_HEADER {
        uuid id PK
        string no_dokumen
        string tanggal_booking
        string kode_warehouse
        string kode_customer
        string status_booking
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_BOOKING_DETAIL {
        uuid id PK
        uuid header_id
        string sku
        string kode_lokasi
        string qty_booking
        string satuan
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_SORTING_HEADER {
        uuid id PK
        string no_dokumen
        string tanggal_sorting
        string kode_warehouse
        string kode_kendaraan_target
        string status_sorting
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_SORTING_DETAIL {
        uuid id PK
        uuid header_id
        string sku
        string kode_lokasi_asal
        string qty_sorted
        string satuan
        string berat_total_kg
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_SHIPMENT_HEADER {
        uuid id PK
        string no_dokumen
        string tanggal_berangkat
        string kode_warehouse_asal
        string kode_customer
        string kode_kendaraan
        string kode_driver
        string status_shipment
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_SHIPMENT_DETAIL {
        uuid id PK
        uuid header_id
        string sku
        string kode_lokasi_asal
        string qty_kirim
        string satuan
        string berat_kg
        timestamptz updated_at
        boolean is_deleted
    }
    KONTRAK_PENYIMPANAN {
        uuid id PK
        string no_kontrak
        string kode_customer
        string kode_warehouse
        date tanggal_mulai
        date tanggal_selesai
        decimal tarif_bulanan
        int kapasitas_unit
        string status_kontrak
        timestamptz updated_at
        boolean is_deleted
    }
    TRX_PEMERIKSAAN {
        uuid id PK
        string trx_type
        string header_id
        string no_dokumen
        string hasil
        string hasil_otomatis
        string diperiksa_oleh
        string detail_json
        timestamptz diperiksa_at
        timestamptz updated_at
        boolean is_deleted
    }
```
