# Diagram Star Schema Data Warehouse (DuckDB)

Data Warehouse disimpan pada file DuckDB terpisah (`warehouse_dw.duckdb`) dengan arsitektur **ETLT**:
1. Extract dari `clean.*` Data Lake -> Transformasi ringan (hitung turunan & hash perubahan) -> Load ke schema `stg.*` di DW.
2. Transformasi akhir di DW: pembaruan dimensi **SCD Tipe 2** dan **SCD Tipe 6**, serta pengisian **7 Fact Tables** (5 transaksi gudang utama + 2 fact operasional `fact_contract` & `fact_inspection`) dengan **as-of join** berdasarkan rentang tanggal efektif (`effective_from <= trx_timestamp < effective_to`), dengan fallback ke **Unknown Member (`-1`)**.

```mermaid
erDiagram
    DIM_DATE ||--o{ FACT_INBOUND : "date_sk"
    DIM_WAREHOUSE ||--o{ FACT_INBOUND : "warehouse_sk (SCD2)"
    DIM_LOCATION ||--o{ FACT_INBOUND : "location_sk (SCD2)"
    DIM_PRODUCT ||--o{ FACT_INBOUND : "product_sk (SCD6)"
    DIM_SUPPLIER ||--o{ FACT_INBOUND : "supplier_sk (SCD2)"
    DIM_EMPLOYEE ||--o{ FACT_INBOUND : "employee_sk (SCD2)"

    DIM_DATE ||--o{ FACT_STOCK_OPNAME : "date_sk"
    DIM_WAREHOUSE ||--o{ FACT_STOCK_OPNAME : "warehouse_sk (SCD2)"
    DIM_LOCATION ||--o{ FACT_STOCK_OPNAME : "location_sk (SCD2)"
    DIM_PRODUCT ||--o{ FACT_STOCK_OPNAME : "product_sk (SCD6)"
    DIM_EMPLOYEE ||--o{ FACT_STOCK_OPNAME : "employee_sk (SCD2)"

    DIM_DATE ||--o{ FACT_BOOKING : "date_sk & expired_date_sk"
    DIM_WAREHOUSE ||--o{ FACT_BOOKING : "warehouse_sk (SCD2)"
    DIM_LOCATION ||--o{ FACT_BOOKING : "location_sk (SCD2)"
    DIM_PRODUCT ||--o{ FACT_BOOKING : "product_sk (SCD6)"
    DIM_CUSTOMER ||--o{ FACT_BOOKING : "customer_sk (SCD2)"
    DIM_EMPLOYEE ||--o{ FACT_BOOKING : "employee_sk (SCD2)"

    DIM_DATE ||--o{ FACT_SORTING : "date_sk"
    DIM_WAREHOUSE ||--o{ FACT_SORTING : "warehouse_sk (SCD2)"
    DIM_LOCATION ||--o{ FACT_SORTING : "location_sk (SCD2)"
    DIM_PRODUCT ||--o{ FACT_SORTING : "product_sk (SCD6)"
    DIM_EMPLOYEE ||--o{ FACT_SORTING : "employee_sk (SCD2)"
    DIM_VEHICLE ||--o{ FACT_SORTING : "vehicle_sk (SCD2)"

    DIM_DATE ||--o{ FACT_SHIPMENT : "date_sk & estimasi_date_sk"
    DIM_WAREHOUSE ||--o{ FACT_SHIPMENT : "warehouse_sk (SCD2)"
    DIM_LOCATION ||--o{ FACT_SHIPMENT : "location_sk (SCD2)"
    DIM_PRODUCT ||--o{ FACT_SHIPMENT : "product_sk (SCD6)"
    DIM_CUSTOMER ||--o{ FACT_SHIPMENT : "customer_sk (SCD2)"
    DIM_VEHICLE ||--o{ FACT_SHIPMENT : "vehicle_sk (SCD2)"
    DIM_DRIVER ||--o{ FACT_SHIPMENT : "driver_sk (SCD2)"
    DIM_EMPLOYEE ||--o{ FACT_SHIPMENT : "employee_sk (SCD2)"

    DIM_DATE ||--o{ FACT_CONTRACT : "start_date_sk & end_date_sk"
    DIM_WAREHOUSE ||--o{ FACT_CONTRACT : "warehouse_sk (SCD2)"
    DIM_CUSTOMER ||--o{ FACT_CONTRACT : "customer_sk (SCD2)"

    DIM_DATE ||--o{ FACT_INSPECTION : "date_sk"
    DIM_WAREHOUSE ||--o{ FACT_INSPECTION : "warehouse_sk (SCD2)"

    DIM_DATE {
        int date_sk PK
        date full_date
        string day_name_id
        string month_name_id
        int quarter
        int year
        boolean is_weekend
    }
    DIM_PRODUCT {
        bigint product_sk PK
        string sku
        string nama_produk
        string current_nama_kategori "SCD6 Type1"
        decimal current_berat_kg "SCD6 Type1"
        string historical_nama_kategori "SCD6 Type2"
        decimal historical_berat_kg "SCD6 Type2"
        string previous_nama_kategori "SCD6 Type3"
        decimal previous_berat_kg "SCD6 Type3"
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_SUPPLIER {
        bigint supplier_sk PK
        string kode_supplier
        string nama_supplier
        string alamat
        string kota
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_CUSTOMER {
        bigint customer_sk PK
        string kode_customer
        string nama_customer
        string tier_customer
        string alamat
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_LOCATION {
        bigint location_sk PK
        string kode_lokasi
        string kode_warehouse
        string zona
        string lorong
        string rak
        string bin
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_EMPLOYEE {
        bigint employee_sk PK
        string kode_karyawan
        string nama_karyawan
        string jabatan
        string kode_warehouse
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_WAREHOUSE {
        bigint warehouse_sk PK
        string kode_warehouse
        string nama_warehouse
        string kota
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_VEHICLE {
        bigint vehicle_sk PK
        string kode_kendaraan
        string no_plat
        string jenis_truk
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    DIM_DRIVER {
        bigint driver_sk PK
        string kode_driver
        string nama_driver
        string no_sim
        timestamptz effective_from
        timestamptz effective_to
        boolean is_current
        int version
    }
    FACT_INBOUND {
        string source_detail_pk PK
        int date_sk FK
        bigint warehouse_sk FK
        bigint location_sk FK
        bigint product_sk FK
        bigint supplier_sk FK
        bigint employee_sk FK
        string no_dokumen
        decimal qty_diterima
        decimal berat_total_kg
    }
    FACT_STOCK_OPNAME {
        string source_detail_pk PK
        int date_sk FK
        bigint warehouse_sk FK
        bigint location_sk FK
        bigint product_sk FK
        bigint employee_sk FK
        string no_dokumen
        decimal qty_sistem
        decimal qty_fisik
        decimal qty_selisih
        decimal berat_selisih_kg
    }
    FACT_BOOKING {
        string source_detail_pk PK
        int date_sk FK
        bigint warehouse_sk FK
        bigint location_sk FK
        bigint product_sk FK
        bigint customer_sk FK
        bigint employee_sk FK
        string no_dokumen
        decimal qty_booking
        decimal berat_booking_kg
    }
    FACT_SORTING {
        string source_detail_pk PK
        int date_sk FK
        bigint warehouse_sk FK
        bigint location_sk FK
        bigint product_sk FK
        bigint employee_sk FK
        bigint vehicle_sk FK
        string no_dokumen
        decimal qty_sorted
        decimal berat_total_kg
    }
    FACT_SHIPMENT {
        string source_detail_pk PK
        int date_sk FK
        bigint warehouse_sk FK
        bigint location_sk FK
        bigint product_sk FK
        bigint customer_sk FK
        bigint vehicle_sk FK
        bigint driver_sk FK
        bigint employee_sk FK
        string no_dokumen
        decimal qty_kirim
        decimal berat_kg
        decimal ongkos_kirim_alokasi
    }
    FACT_CONTRACT {
        string source_contract_pk PK
        int start_date_sk FK
        int end_date_sk FK
        bigint warehouse_sk FK
        bigint customer_sk FK
        string no_kontrak
        string status_kontrak
        int kapasitas_unit
        int durasi_bulan
        decimal tarif_bulanan
        decimal total_nilai_kontrak
    }
    FACT_INSPECTION {
        string source_inspection_pk PK
        string source_header_pk
        int date_sk FK
        bigint warehouse_sk FK
        string trx_type
        string no_dokumen
        string hasil
        string hasil_otomatis
        string diperiksa_oleh
        int jumlah_item_diperiksa
        int jumlah_item_tidak_sesuai
        int is_sesuai
    }
```

## Strategi SCD & As-Of Join
- **Unknown Member (`-1`)**: Seluruh tabel dimensi memiliki baris surrogate key `-1` agar baris fact yang referensinya tidak terpetakan tetap terjaga integritasnya.
- **SCD Tipe 2** (`dim_supplier`, `dim_customer`, `dim_location`, `dim_employee`, `dim_warehouse`, `dim_vehicle`, `dim_driver`): perubahan atribut menutup baris lama (`is_current = FALSE`, `effective_to = source_updated_at`) dan menyisipkan baris baru (`version + 1`, `is_current = TRUE`).
- **SCD Tipe 6** (`dim_product`): kombinasi Tipe 1 (`current_berat_kg`, `current_nama_kategori` diupdate di semua versi SKU terkait), Tipe 2 (`historical_*`, `effective_from`, `effective_to`, `is_current`, `version`), dan Tipe 3 (`previous_berat_kg`, `previous_nama_kategori`).
- **As-Of Join**: Fact table mencocokkan `trx_timestamp >= dim.effective_from AND trx_timestamp < dim.effective_to` agar transaksi historis terhubung ke versi atribut dimensi yang berlaku pada saat transaksi terjadi.
