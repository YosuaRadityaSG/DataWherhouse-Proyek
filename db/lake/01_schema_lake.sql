-- =============================================================================
-- DDL DATA LAKE (DuckDB) - Layer Meta, Raw, dan Clean
-- =============================================================================
-- File DuckDB terpisah dari Data Warehouse (DUCKDB_LAKE_PATH).
-- - meta : watermark incremental, log ETL, mapping typo, log aturan DQ, rejects
-- - raw  : salinan persis OLTP + _batch_id, _ingested_at, _source_pk
-- - clean: hasil pembersihan & validasi (tipe data kuat, dedup, normalisasi)
-- =============================================================================

CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS clean;

-- =============================================================================
-- BAGIAN A: METADATA, WATERMARK, DAN DATA QUALITY
-- =============================================================================

CREATE TABLE IF NOT EXISTS meta.etl_watermark (
    source_table VARCHAR PRIMARY KEY,
    last_updated_at TIMESTAMPTZ,
    last_source_pk VARCHAR,
    last_batch_id VARCHAR,
    rows_extracted_last BIGINT DEFAULT 0,
    total_rows_extracted BIGINT DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS meta.etl_log (
    batch_id VARCHAR PRIMARY KEY,
    run_type VARCHAR NOT NULL, -- FULL_OR_INCREMENTAL, ETLT_DW, RETRY
    status VARCHAR NOT NULL,   -- RUNNING, SUCCESS, FAILED
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    rows_extracted BIGINT DEFAULT 0,
    rows_cleaned BIGINT DEFAULT 0,
    rows_rejected BIGINT DEFAULT 0,
    rows_loaded_dw BIGINT DEFAULT 0,
    details_json VARCHAR,
    error_message VARCHAR
);

CREATE TABLE IF NOT EXISTS meta.dq_typo_mapping (
    mapping_id INTEGER PRIMARY KEY,
    domain VARCHAR NOT NULL, -- STATUS_INBOUND, STATUS_OPNAME, STATUS_BOOKING, STATUS_SORTING, STATUS_SHIPMENT, SATUAN, KONDISI, QC, PRIORITAS
    dirty_value VARCHAR NOT NULL,
    clean_value VARCHAR NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS meta.dq_log (
    log_id VARCHAR PRIMARY KEY,
    batch_id VARCHAR NOT NULL,
    table_name VARCHAR NOT NULL,
    rule_code VARCHAR NOT NULL,
    rule_category VARCHAR NOT NULL, -- CLEANED, REJECTED, DEDUP
    rule_description VARCHAR NOT NULL,
    affected_rows BIGINT NOT NULL DEFAULT 0,
    executed_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS meta.dq_rejects (
    reject_id VARCHAR PRIMARY KEY,
    batch_id VARCHAR NOT NULL,
    source_table VARCHAR NOT NULL,
    record_level VARCHAR NOT NULL, -- MASTER, HEADER, DETAIL
    source_pk VARCHAR NOT NULL,
    parent_pk VARCHAR,
    no_dokumen VARCHAR,
    raw_payload VARCHAR NOT NULL,
    rule_code VARCHAR NOT NULL,
    reject_reason VARCHAR NOT NULL,
    rejected_at TIMESTAMPTZ NOT NULL,
    is_resolved BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS meta.dq_dirty_events (
    event_id VARCHAR PRIMARY KEY,
    batch_id VARCHAR NOT NULL,
    source_table VARCHAR NOT NULL,
    source_pk VARCHAR NOT NULL,
    column_name VARCHAR NOT NULL,
    rule_code VARCHAR NOT NULL,
    dirty_value VARCHAR,
    clean_value VARCHAR,
    cleaned_at TIMESTAMPTZ NOT NULL
);

-- =============================================================================
-- BAGIAN B: LAYER RAW (Apa adanya + _batch_id, _ingested_at, _source_pk)
-- =============================================================================

CREATE TABLE IF NOT EXISTS raw.master_warehouse (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_warehouse VARCHAR,
    nama_warehouse VARCHAR,
    kota VARCHAR,
    alamat VARCHAR,
    kapasitas_total VARCHAR,
    status_aktif VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_lokasi (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_lokasi VARCHAR,
    kode_warehouse VARCHAR,
    zona VARCHAR,
    lorong VARCHAR,
    rak VARCHAR,
    bin VARCHAR,
    kapasitas_unit VARCHAR,
    status_aktif VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_kategori_produk (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_kategori VARCHAR,
    nama_kategori VARCHAR,
    deskripsi VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_produk (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    sku VARCHAR,
    nama_produk VARCHAR,
    kode_kategori VARCHAR,
    satuan_standar VARCHAR,
    berat_kg VARCHAR,
    status_aktif VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_supplier (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_supplier VARCHAR,
    nama_supplier VARCHAR,
    alamat VARCHAR,
    kota VARCHAR,
    telepon VARCHAR,
    email VARCHAR,
    kategori_pemasok VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_customer (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_customer VARCHAR,
    nama_customer VARCHAR,
    tier_customer VARCHAR,
    alamat VARCHAR,
    kota VARCHAR,
    telepon VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_karyawan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_karyawan VARCHAR,
    nama_karyawan VARCHAR,
    jabatan VARCHAR,
    departemen VARCHAR,
    kode_warehouse VARCHAR,
    status_aktif VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_kendaraan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_kendaraan VARCHAR,
    no_plat VARCHAR,
    jenis_truk VARCHAR,
    kapasitas_kg VARCHAR,
    status_kendaraan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.master_driver (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    kode_driver VARCHAR,
    nama_driver VARCHAR,
    no_sim VARCHAR,
    telepon VARCHAR,
    status_driver VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

-- RAW TRANSAKSI (5 HEADER + 5 DETAIL)
CREATE TABLE IF NOT EXISTS raw.trx_inbound_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_dokumen VARCHAR,
    tanggal_inbound VARCHAR,
    kode_warehouse VARCHAR,
    kode_supplier VARCHAR,
    nama_supplier_input VARCHAR,
    kode_karyawan_penerima VARCHAR,
    no_surat_jalan VARCHAR,
    no_plat_pengirim VARCHAR,
    status_dokumen VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_inbound_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    header_id VARCHAR,
    line_no INTEGER,
    sku VARCHAR,
    nama_produk_input VARCHAR,
    kode_lokasi VARCHAR,
    qty VARCHAR,
    satuan VARCHAR,
    kondisi_barang VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_stock_opname_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_dokumen VARCHAR,
    tanggal_opname VARCHAR,
    kode_warehouse VARCHAR,
    kode_karyawan_petugas VARCHAR,
    nama_petugas_input VARCHAR,
    status_opname VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_stock_opname_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    header_id VARCHAR,
    line_no INTEGER,
    sku VARCHAR,
    kode_lokasi VARCHAR,
    qty_sistem VARCHAR,
    qty_fisik VARCHAR,
    satuan VARCHAR,
    keterangan_selisih VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_booking_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_dokumen VARCHAR,
    tanggal_booking VARCHAR,
    tanggal_expired_booking VARCHAR,
    kode_warehouse VARCHAR,
    kode_customer VARCHAR,
    nama_customer_input VARCHAR,
    kode_karyawan_admin VARCHAR,
    status_booking VARCHAR,
    prioritas VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_booking_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    header_id VARCHAR,
    line_no INTEGER,
    sku VARCHAR,
    kode_lokasi VARCHAR,
    qty_booking VARCHAR,
    satuan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_sorting_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_dokumen VARCHAR,
    tanggal_sorting VARCHAR,
    kode_warehouse VARCHAR,
    no_booking_ref VARCHAR,
    kode_karyawan_sorter VARCHAR,
    kode_kendaraan_target STRING,
    no_plat_target VARCHAR,
    zona_staging VARCHAR,
    status_sorting VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_sorting_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    header_id VARCHAR,
    line_no INTEGER,
    sku VARCHAR,
    kode_lokasi_asal VARCHAR,
    qty_sorted VARCHAR,
    satuan VARCHAR,
    no_koli VARCHAR,
    berat_total_kg VARCHAR,
    hasil_qc VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_shipment_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_dokumen VARCHAR,
    tanggal_berangkat VARCHAR,
    tanggal_tiba_estimasi VARCHAR,
    kode_warehouse_asal VARCHAR,
    kode_customer VARCHAR,
    nama_customer_input VARCHAR,
    kode_kendaraan VARCHAR,
    no_plat_input VARCHAR,
    kode_driver VARCHAR,
    nama_driver_input VARCHAR,
    kode_karyawan_dispatcher VARCHAR,
    status_shipment VARCHAR,
    ongkos_kirim VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_shipment_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    header_id VARCHAR,
    line_no INTEGER,
    sku VARCHAR,
    kode_lokasi_asal VARCHAR,
    qty_kirim VARCHAR,
    satuan VARCHAR,
    berat_kg VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

-- RAW OPERASIONAL (KONTRAK PENYIMPANAN & PEMERIKSAAN BARANG)
CREATE TABLE IF NOT EXISTS raw.kontrak_penyimpanan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    no_kontrak VARCHAR,
    kode_customer VARCHAR,
    kode_warehouse VARCHAR,
    tanggal_mulai VARCHAR,
    tanggal_selesai VARCHAR,
    tarif_bulanan VARCHAR,
    kapasitas_unit VARCHAR,
    status_kontrak VARCHAR,
    catatan VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

CREATE TABLE IF NOT EXISTS raw.trx_pemeriksaan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _ingested_at TIMESTAMPTZ NOT NULL,
    id VARCHAR,
    trx_type VARCHAR,
    header_id VARCHAR,
    no_dokumen VARCHAR,
    hasil VARCHAR,
    hasil_otomatis VARCHAR,
    diperiksa_oleh VARCHAR,
    catatan VARCHAR,
    detail_json VARCHAR,
    diperiksa_at VARCHAR,
    created_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ,
    is_deleted BOOLEAN
);

-- =============================================================================
-- BAGIAN C: LAYER CLEAN (Tipe data kuat, tervalidasi, bebas duplikat)
-- =============================================================================

CREATE TABLE IF NOT EXISTS clean.master_warehouse (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    nama_warehouse VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kapasitas_total INTEGER NOT NULL,
    status_aktif VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_lokasi (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_lokasi VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    zona VARCHAR NOT NULL,
    lorong VARCHAR NOT NULL,
    rak VARCHAR NOT NULL,
    bin VARCHAR NOT NULL,
    kapasitas_unit INTEGER NOT NULL,
    status_aktif VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_kategori_produk (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_kategori VARCHAR NOT NULL,
    nama_kategori VARCHAR NOT NULL,
    deskripsi VARCHAR,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_produk (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    sku VARCHAR NOT NULL,
    nama_produk VARCHAR NOT NULL,
    kode_kategori VARCHAR NOT NULL,
    satuan_standar VARCHAR NOT NULL,
    berat_kg DECIMAL(10,3) NOT NULL,
    status_aktif VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_supplier (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_supplier VARCHAR NOT NULL,
    nama_supplier VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    telepon VARCHAR,
    email VARCHAR,
    kategori_pemasok VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_customer (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_customer VARCHAR NOT NULL,
    nama_customer VARCHAR NOT NULL,
    tier_customer VARCHAR NOT NULL,
    alamat VARCHAR NOT NULL,
    kota VARCHAR NOT NULL,
    telepon VARCHAR,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_karyawan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_karyawan VARCHAR NOT NULL,
    nama_karyawan VARCHAR NOT NULL,
    jabatan VARCHAR NOT NULL,
    departemen VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    status_aktif VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_kendaraan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_kendaraan VARCHAR NOT NULL,
    no_plat VARCHAR NOT NULL,
    jenis_truk VARCHAR NOT NULL,
    kapasitas_kg DECIMAL(10,2) NOT NULL,
    status_kendaraan VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS clean.master_driver (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    kode_driver VARCHAR NOT NULL,
    nama_driver VARCHAR NOT NULL,
    no_sim VARCHAR NOT NULL,
    telepon VARCHAR,
    status_driver VARCHAR NOT NULL,
    source_created_at TIMESTAMPTZ,
    source_updated_at TIMESTAMPTZ NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT FALSE
);

-- CLEAN TRANSAKSI
CREATE TABLE IF NOT EXISTS clean.trx_inbound_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    tanggal_inbound DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    kode_supplier VARCHAR NOT NULL,
    nama_supplier_clean VARCHAR,
    kode_karyawan_penerima VARCHAR,
    no_surat_jalan VARCHAR,
    no_plat_pengirim VARCHAR,
    status_dokumen VARCHAR NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_inbound_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    header_id VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    sku VARCHAR NOT NULL,
    kode_lokasi VARCHAR NOT NULL,
    qty DECIMAL(15,2) NOT NULL,
    satuan VARCHAR NOT NULL,
    kondisi_barang VARCHAR NOT NULL,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_stock_opname_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    tanggal_opname DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    kode_karyawan_petugas VARCHAR,
    nama_petugas_clean VARCHAR,
    status_opname VARCHAR NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_stock_opname_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    header_id VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    sku VARCHAR NOT NULL,
    kode_lokasi VARCHAR NOT NULL,
    qty_sistem DECIMAL(15,2) NOT NULL,
    qty_fisik DECIMAL(15,2) NOT NULL,
    satuan VARCHAR NOT NULL,
    keterangan_selisih VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_booking_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    tanggal_booking DATE NOT NULL,
    tanggal_expired_booking DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    kode_customer VARCHAR NOT NULL,
    nama_customer_clean VARCHAR,
    kode_karyawan_admin VARCHAR,
    status_booking VARCHAR NOT NULL,
    prioritas VARCHAR NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_booking_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    header_id VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    sku VARCHAR NOT NULL,
    kode_lokasi VARCHAR NOT NULL,
    qty_booking DECIMAL(15,2) NOT NULL,
    satuan VARCHAR NOT NULL,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_sorting_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    tanggal_sorting DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    no_booking_ref VARCHAR,
    kode_karyawan_sorter VARCHAR,
    kode_kendaraan_target VARCHAR,
    no_plat_target VARCHAR,
    zona_staging VARCHAR NOT NULL,
    status_sorting VARCHAR NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_sorting_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    header_id VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    sku VARCHAR NOT NULL,
    kode_lokasi_asal VARCHAR NOT NULL,
    qty_sorted DECIMAL(15,2) NOT NULL,
    satuan VARCHAR NOT NULL,
    no_koli VARCHAR,
    berat_total_kg DECIMAL(12,3) NOT NULL,
    hasil_qc VARCHAR NOT NULL,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_shipment_header (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    tanggal_berangkat DATE NOT NULL,
    tanggal_tiba_estimasi DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    kode_warehouse_asal VARCHAR NOT NULL,
    kode_customer VARCHAR NOT NULL,
    nama_customer_clean VARCHAR,
    kode_kendaraan VARCHAR,
    no_plat_input VARCHAR,
    kode_driver VARCHAR,
    nama_driver_clean VARCHAR,
    kode_karyawan_dispatcher VARCHAR,
    status_shipment VARCHAR NOT NULL,
    ongkos_kirim DECIMAL(15,2) NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_shipment_detail (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    header_id VARCHAR NOT NULL,
    line_no INTEGER NOT NULL,
    sku VARCHAR NOT NULL,
    kode_lokasi_asal VARCHAR NOT NULL,
    qty_kirim DECIMAL(15,2) NOT NULL,
    satuan VARCHAR NOT NULL,
    berat_kg DECIMAL(12,3) NOT NULL,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

-- CLEAN OPERASIONAL (KONTRAK PENYIMPANAN & PEMERIKSAAN BARANG)
CREATE TABLE IF NOT EXISTS clean.kontrak_penyimpanan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    no_kontrak VARCHAR NOT NULL,
    kode_customer VARCHAR NOT NULL,
    kode_warehouse VARCHAR NOT NULL,
    tanggal_mulai DATE NOT NULL,
    tanggal_selesai DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    tarif_bulanan DECIMAL(16,2) NOT NULL,
    kapasitas_unit INTEGER NOT NULL,
    durasi_bulan INTEGER NOT NULL,
    total_nilai_kontrak DECIMAL(18,2) NOT NULL,
    status_kontrak VARCHAR NOT NULL,
    catatan VARCHAR,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS clean.trx_pemeriksaan (
    _source_pk VARCHAR PRIMARY KEY,
    _batch_id VARCHAR NOT NULL,
    _cleaned_at TIMESTAMPTZ NOT NULL,
    trx_type VARCHAR NOT NULL,
    header_id VARCHAR NOT NULL,
    no_dokumen VARCHAR NOT NULL,
    kode_warehouse VARCHAR,
    tanggal_periksa DATE NOT NULL,
    trx_timestamp TIMESTAMPTZ NOT NULL,
    hasil VARCHAR NOT NULL,
    hasil_otomatis VARCHAR NOT NULL,
    diperiksa_oleh VARCHAR NOT NULL,
    catatan VARCHAR,
    jumlah_item_diperiksa INTEGER NOT NULL,
    jumlah_item_tidak_sesuai INTEGER NOT NULL,
    is_dirty_fixed BOOLEAN NOT NULL DEFAULT FALSE,
    dirty_flags VARCHAR,
    source_updated_at TIMESTAMPTZ NOT NULL
);
