-- =============================================================================
-- DDL DATA WAREHOUSE (DuckDB) - Star Schema (SCD Tipe 2, SCD Tipe 6, Staging ETLT)
-- =============================================================================
-- File DuckDB terpisah dari Data Lake (DUCKDB_DW_PATH).
-- Schema:
-- - stg : staging untuk pola ETLT (Extract dari lake, Transform ringan, Load ke stg,
--         Transform akhir SCD + as-of join fact di DW).
-- - dw  : Star Schema lengkap dengan surrogate keys, unknown member (-1),
--         dim_date, SCD Tipe 2, SCD Tipe 6 (dim_product), 5 Fact Transaksi
--         Utama + 2 Fact Operasional (fact_contract & fact_inspection).
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dw;

-- Sequence Surrogate Key untuk dimensi
CREATE SEQUENCE IF NOT EXISTS dw.seq_warehouse_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_location_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_product_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_supplier_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_customer_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_employee_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_vehicle_sk START 1;
CREATE SEQUENCE IF NOT EXISTS dw.seq_driver_sk START 1;

-- =============================================================================
-- BAGIAN A: TABEL DIMENSI STAR SCHEMA
-- =============================================================================

CREATE TABLE IF NOT EXISTS dw.dim_date (
    date_sk INTEGER PRIMARY KEY, -- YYYYMMDD, -1 = Unknown
    full_date DATE NOT NULL,
    day_of_week INTEGER NOT NULL,
    day_name_id VARCHAR NOT NULL,
    day_of_month INTEGER NOT NULL,
    day_of_year INTEGER NOT NULL,
    week_of_year INTEGER NOT NULL,
    month_num INTEGER NOT NULL,
    month_name_id VARCHAR NOT NULL,
    quarter INTEGER NOT NULL,
    year INTEGER NOT NULL,
    is_weekend BOOLEAN NOT NULL
);

-- SCD Tipe 2: Warehouse
CREATE TABLE IF NOT EXISTS dw.dim_warehouse (
    warehouse_sk BIGINT PRIMARY KEY,
    warehouse_id_nk VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    nama_warehouse VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kapasitas_total INTEGER NOT NULL,
    status_aktif VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2 WAJIB: dim_location (rak/bin + referensi warehouse)
CREATE TABLE IF NOT EXISTS dw.dim_location (
    location_sk BIGINT PRIMARY KEY,
    location_id_nk VARCHAR NOT NULL,
    kode_lokasi VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    nama_warehouse VARCHAR NOT NULL,
    zona VARCHAR NOT NULL,
    lorong VARCHAR NOT NULL,
    rak VARCHAR NOT NULL,
    bin VARCHAR NOT NULL,
    kapasitas_unit INTEGER NOT NULL,
    status_aktif VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 6 (Hybrid 1+2+3) WAJIB: dim_product
-- Melacak perubahan kategori dan berat_kg satuan barang titipan:
-- - current_*    : Type 1 (diupdate di SEMUA versi SKU tsb agar report selalu punya nilai terkini)
-- - historical_* : Type 2 (nilai yang berlaku pada rentang effective_from..effective_to)
-- - previous_*   : Type 3 (nilai tepat satu versi sebelumnya)
CREATE TABLE IF NOT EXISTS dw.dim_product (
    product_sk BIGINT PRIMARY KEY,
    product_id_nk VARCHAR NOT NULL,
    sku VARCHAR NOT NULL,
    nama_produk VARCHAR NOT NULL,
    satuan_standar VARCHAR NOT NULL,
    berat_kg DECIMAL(10,3) NOT NULL,
    current_kode_kategori VARCHAR NOT NULL,
    current_nama_kategori VARCHAR NOT NULL,
    current_berat_kg DECIMAL(10,3) NOT NULL,
    historical_kode_kategori VARCHAR NOT NULL,
    historical_nama_kategori VARCHAR NOT NULL,
    historical_berat_kg DECIMAL(10,3) NOT NULL,
    previous_nama_kategori VARCHAR,
    previous_berat_kg DECIMAL(10,3),
    status_aktif VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2 WAJIB: dim_supplier
CREATE TABLE IF NOT EXISTS dw.dim_supplier (
    supplier_sk BIGINT PRIMARY KEY,
    supplier_id_nk VARCHAR NOT NULL,
    kode_supplier VARCHAR NOT NULL,
    nama_supplier VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    telepon VARCHAR,
    email VARCHAR,
    kategori_pemasok VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2 WAJIB: dim_customer
CREATE TABLE IF NOT EXISTS dw.dim_customer (
    customer_sk BIGINT PRIMARY KEY,
    customer_id_nk VARCHAR NOT NULL,
    kode_customer VARCHAR NOT NULL,
    nama_customer VARCHAR NOT NULL,
    tier_customer VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    telepon VARCHAR,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2 WAJIB: dim_employee
CREATE TABLE IF NOT EXISTS dw.dim_employee (
    employee_sk BIGINT PRIMARY KEY,
    employee_id_nk VARCHAR NOT NULL,
    kode_karyawan VARCHAR NOT NULL,
    nama_karyawan VARCHAR NOT NULL,
    jabatan VARCHAR NOT NULL,
    departemen VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    status_aktif VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2: dim_vehicle
CREATE TABLE IF NOT EXISTS dw.dim_vehicle (
    vehicle_sk BIGINT PRIMARY KEY,
    vehicle_id_nk VARCHAR NOT NULL,
    kode_kendaraan VARCHAR NOT NULL,
    no_plat VARCHAR NOT NULL,
    jenis_truk VARCHAR NOT NULL,
    kapasitas_kg DECIMAL(10,2) NOT NULL,
    status_kendaraan VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- SCD Tipe 2: dim_driver
CREATE TABLE IF NOT EXISTS dw.dim_driver (
    driver_sk BIGINT PRIMARY KEY,
    driver_id_nk VARCHAR NOT NULL,
    kode_driver VARCHAR NOT NULL,
    nama_driver VARCHAR NOT NULL,
    no_sim VARCHAR NOT NULL,
    telepon VARCHAR,
    status_driver VARCHAR NOT NULL,
    effective_from TIMESTAMPTZ NOT NULL,
    effective_to TIMESTAMPTZ NOT NULL,
    is_current BOOLEAN NOT NULL,
    version INTEGER NOT NULL,
    record_hash VARCHAR NOT NULL
);

-- =============================================================================
-- BAGIAN B: 5 FACT TABLES (Grain: 1 Baris per Detail Item Transaksi)
-- =============================================================================

CREATE TABLE IF NOT EXISTS dw.fact_inbound (
    source_detail_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    location_sk BIGINT NOT NULL,
    product_sk BIGINT NOT NULL,
    supplier_sk BIGINT NOT NULL,
    employee_sk BIGINT NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    no_surat_jalan VARCHAR,
    no_plat_pengirim VARCHAR,
    status_dokumen VARCHAR NOT NULL,
    kondisi_barang VARCHAR NOT NULL,
    satuan VARCHAR NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    qty_diterima DECIMAL(15,2) NOT NULL,
    berat_total_kg DECIMAL(15,3) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.fact_stock_opname (
    source_detail_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    location_sk BIGINT NOT NULL,
    product_sk BIGINT NOT NULL,
    employee_sk BIGINT NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    status_opname VARCHAR NOT NULL,
    satuan VARCHAR NOT NULL,
    keterangan_selisih VARCHAR,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    qty_sistem DECIMAL(15,2) NOT NULL,
    qty_fisik DECIMAL(15,2) NOT NULL,
    qty_selisih DECIMAL(15,2) NOT NULL,
    berat_selisih_kg DECIMAL(15,3) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.fact_booking (
    source_detail_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    expired_date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    location_sk BIGINT NOT NULL,
    product_sk BIGINT NOT NULL,
    customer_sk BIGINT NOT NULL,
    employee_sk BIGINT NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    status_booking VARCHAR NOT NULL,
    prioritas VARCHAR NOT NULL,
    satuan VARCHAR NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    qty_booking DECIMAL(15,2) NOT NULL,
    berat_booking_kg DECIMAL(15,3) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.fact_sorting (
    source_detail_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    location_sk BIGINT NOT NULL,
    product_sk BIGINT NOT NULL,
    employee_sk BIGINT NOT NULL,
    vehicle_sk BIGINT NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    no_booking_ref VARCHAR,
    no_koli VARCHAR,
    zona_staging VARCHAR NOT NULL,
    status_sorting VARCHAR NOT NULL,
    hasil_qc VARCHAR NOT NULL,
    satuan VARCHAR NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    qty_sorted DECIMAL(15,2) NOT NULL,
    berat_total_kg DECIMAL(12,3) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.fact_shipment (
    source_detail_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    estimasi_date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    location_sk BIGINT NOT NULL,
    product_sk BIGINT NOT NULL,
    customer_sk BIGINT NOT NULL,
    vehicle_sk BIGINT NOT NULL,
    driver_sk BIGINT NOT NULL,
    employee_sk BIGINT NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    status_shipment VARCHAR NOT NULL,
    satuan VARCHAR NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    qty_kirim DECIMAL(15,2) NOT NULL,
    berat_kg DECIMAL(12,3) NOT NULL,
    ongkos_kirim_alokasi DECIMAL(15,2) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

-- 2 FACT OPERASIONAL TAMBAHAN (Kontrak Penyimpanan & Pemeriksaan Barang)
CREATE TABLE IF NOT EXISTS dw.fact_contract (
    source_contract_pk VARCHAR PRIMARY KEY,
    start_date_sk INTEGER NOT NULL,
    end_date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    customer_sk BIGINT NOT NULL,
    no_kontrak VARCHAR NOT NULL,
    status_kontrak VARCHAR NOT NULL,
    catatan VARCHAR,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kapasitas_unit INTEGER NOT NULL,
    durasi_bulan INTEGER NOT NULL,
    tarif_bulanan DECIMAL(16,2) NOT NULL,
    total_nilai_kontrak DECIMAL(18,2) NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS dw.fact_inspection (
    source_inspection_pk VARCHAR PRIMARY KEY,
    source_header_pk VARCHAR NOT NULL,
    date_sk INTEGER NOT NULL,
    warehouse_sk BIGINT NOT NULL,
    trx_type VARCHAR NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    hasil VARCHAR NOT NULL,
    hasil_otomatis VARCHAR NOT NULL,
    diperiksa_oleh VARCHAR NOT NULL,
    catatan VARCHAR,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    jumlah_item_diperiksa INTEGER NOT NULL,
    jumlah_item_tidak_sesuai INTEGER NOT NULL,
    is_sesuai INTEGER NOT NULL,
    _batch_id VARCHAR NOT NULL,
    _loaded_at TIMESTAMPTZ NOT NULL
);

-- Arsip historis baris Fact yang di-soft-delete di OLTP (menjamin 0 data hilang di DW)
CREATE TABLE IF NOT EXISTS dw.fact_deleted_history (
    archive_id VARCHAR PRIMARY KEY,
    fact_table VARCHAR NOT NULL,
    source_pk VARCHAR NOT NULL,
    no_dokumen VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    archived_at TIMESTAMPTZ NOT NULL,
    archived_batch_id VARCHAR NOT NULL,
    reason VARCHAR NOT NULL
);

-- =============================================================================
-- BAGIAN C: TABEL STAGING DW (Pola ETLT)
-- =============================================================================

CREATE TABLE IF NOT EXISTS stg.dim_warehouse_src (
    warehouse_id_nk VARCHAR,
    kode_warehouse VARCHAR,
    nama_warehouse VARCHAR,
    kota VARCHAR,
    alamat VARCHAR,
    kapasitas_total INTEGER,
    status_aktif VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_location_src (
    location_id_nk VARCHAR,
    kode_lokasi VARCHAR,
    kode_warehouse VARCHAR,
    nama_warehouse VARCHAR,
    zona VARCHAR,
    lorong VARCHAR,
    rak VARCHAR,
    bin VARCHAR,
    kapasitas_unit INTEGER,
    status_aktif VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_product_src (
    product_id_nk VARCHAR,
    sku VARCHAR,
    nama_produk VARCHAR,
    satuan_standar VARCHAR,
    berat_kg DECIMAL(10,3),
    kode_kategori VARCHAR,
    nama_kategori VARCHAR,
    status_aktif VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_supplier_src (
    supplier_id_nk VARCHAR,
    kode_supplier VARCHAR,
    nama_supplier VARCHAR,
    alamat VARCHAR,
    kota VARCHAR,
    telepon VARCHAR,
    email VARCHAR,
    kategori_pemasok VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_customer_src (
    customer_id_nk VARCHAR,
    kode_customer VARCHAR,
    nama_customer VARCHAR,
    tier_customer VARCHAR,
    alamat VARCHAR,
    kota VARCHAR,
    telepon VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_employee_src (
    employee_id_nk VARCHAR,
    kode_karyawan VARCHAR,
    nama_karyawan VARCHAR,
    jabatan VARCHAR,
    departemen VARCHAR,
    kode_warehouse VARCHAR,
    status_aktif VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_vehicle_src (
    vehicle_id_nk VARCHAR,
    kode_kendaraan VARCHAR,
    no_plat VARCHAR,
    jenis_truk VARCHAR,
    kapasitas_kg DECIMAL(10,2),
    status_kendaraan VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.dim_driver_src (
    driver_id_nk VARCHAR,
    kode_driver VARCHAR,
    nama_driver VARCHAR,
    no_sim VARCHAR,
    telepon VARCHAR,
    status_driver VARCHAR,
    source_updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN,
    record_hash VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_inbound_src (
    source_detail_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_lokasi VARCHAR,
    sku VARCHAR,
    kode_supplier VARCHAR,
    kode_karyawan VARCHAR,
    no_dokumen VARCHAR,
    line_no INTEGER,
    no_surat_jalan VARCHAR,
    no_plat_pengirim VARCHAR,
    status_dokumen VARCHAR,
    kondisi_barang VARCHAR,
    satuan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    qty_diterima DECIMAL(15,2),
    berat_total_kg DECIMAL(15,3),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_stock_opname_src (
    source_detail_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_lokasi VARCHAR,
    sku VARCHAR,
    kode_karyawan VARCHAR,
    no_dokumen VARCHAR,
    line_no INTEGER,
    status_opname VARCHAR,
    satuan VARCHAR,
    keterangan_selisih VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    qty_sistem DECIMAL(15,2),
    qty_fisik DECIMAL(15,2),
    qty_selisih DECIMAL(15,2),
    berat_selisih_kg DECIMAL(15,3),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_booking_src (
    source_detail_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    expired_date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_lokasi VARCHAR,
    sku VARCHAR,
    kode_customer VARCHAR,
    kode_karyawan VARCHAR,
    no_dokumen VARCHAR,
    line_no INTEGER,
    status_booking VARCHAR,
    prioritas VARCHAR,
    satuan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    qty_booking DECIMAL(15,2),
    berat_booking_kg DECIMAL(15,3),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_sorting_src (
    source_detail_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_lokasi VARCHAR,
    sku VARCHAR,
    kode_karyawan VARCHAR,
    kode_kendaraan VARCHAR,
    no_dokumen VARCHAR,
    line_no INTEGER,
    no_booking_ref VARCHAR,
    no_koli VARCHAR,
    zona_staging VARCHAR,
    status_sorting VARCHAR,
    hasil_qc VARCHAR,
    satuan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    qty_sorted DECIMAL(15,2),
    berat_total_kg DECIMAL(12,3),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_shipment_src (
    source_detail_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    estimasi_date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_lokasi VARCHAR,
    sku VARCHAR,
    kode_customer VARCHAR,
    kode_kendaraan VARCHAR,
    kode_driver VARCHAR,
    kode_karyawan VARCHAR,
    no_dokumen VARCHAR,
    line_no INTEGER,
    status_shipment VARCHAR,
    satuan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    qty_kirim DECIMAL(15,2),
    berat_kg DECIMAL(12,3),
    ongkos_kirim_alokasi DECIMAL(15,2),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_contract_src (
    source_contract_pk VARCHAR,
    start_date_sk INTEGER,
    end_date_sk INTEGER,
    kode_warehouse VARCHAR,
    kode_customer VARCHAR,
    no_kontrak VARCHAR,
    status_kontrak VARCHAR,
    catatan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    kapasitas_unit INTEGER,
    durasi_bulan INTEGER,
    tarif_bulanan DECIMAL(16,2),
    total_nilai_kontrak DECIMAL(18,2),
    _batch_id VARCHAR
);

CREATE TABLE IF NOT EXISTS stg.fact_inspection_src (
    source_inspection_pk VARCHAR,
    source_header_pk VARCHAR,
    date_sk INTEGER,
    kode_warehouse VARCHAR,
    trx_type VARCHAR,
    no_dokumen VARCHAR,
    hasil VARCHAR,
    hasil_otomatis VARCHAR,
    diperiksa_oleh VARCHAR,
    catatan VARCHAR,
    trx_timestamp TIMESTAMPTZ,
    jumlah_item_diperiksa INTEGER,
    jumlah_item_tidak_sesuai INTEGER,
    is_sesuai INTEGER,
    _batch_id VARCHAR
);
