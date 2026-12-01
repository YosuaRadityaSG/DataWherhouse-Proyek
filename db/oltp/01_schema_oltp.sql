-- =============================================================================
-- DDL OLTP (CockroachDB) - Sistem Transaksi Gudang (Warehouse)
-- =============================================================================
-- Catatan Desain:
-- 1. Seluruh tabel memiliki created_at, updated_at, dan is_deleted untuk
--    mendukung penarikan data incremental dan soft delete ke Data Lake.
-- 2. Pada tabel TRANSAKSI (header & detail), kolom yang rawan input manusia
--    (tanggal input, kode/SKU, status, nama, no. plat, satuan, qty) sengaja
--    dirancang bertipe STRING/TEXT tanpa CHECK ketat dan tanpa FOREIGN KEY /
--    UNIQUE keras pada no_dokumen agar simulasi data kotor ("orang rese" ~5%)
--    dapat benar-benar masuk ke OLTP, lalu ditangani oleh Data Quality di Lake.
-- =============================================================================

CREATE DATABASE IF NOT EXISTS warehouse_oltp;
SET database = warehouse_oltp;

-- =============================================================================
-- BAGIAN A: TABEL MASTER (9 Tabel)
-- =============================================================================

CREATE TABLE IF NOT EXISTS master_warehouse (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_warehouse STRING NOT NULL UNIQUE,
    nama_warehouse STRING NOT NULL,
    kota STRING NOT NULL,
    alamat STRING NOT NULL,
    kapasitas_total INT NOT NULL DEFAULT 10000,
    status_aktif STRING NOT NULL DEFAULT 'AKTIF',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_warehouse_inc ON master_warehouse (updated_at, id);

CREATE TABLE IF NOT EXISTS master_lokasi (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_lokasi STRING NOT NULL UNIQUE,
    kode_warehouse STRING NOT NULL,
    zona STRING NOT NULL,
    lorong STRING NOT NULL,
    rak STRING NOT NULL,
    bin STRING NOT NULL,
    kapasitas_unit INT NOT NULL DEFAULT 500,
    status_aktif STRING NOT NULL DEFAULT 'AKTIF',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_lokasi_inc ON master_lokasi (updated_at, id);

CREATE TABLE IF NOT EXISTS master_kategori_produk (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_kategori STRING NOT NULL UNIQUE,
    nama_kategori STRING NOT NULL,
    deskripsi STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_kategori_inc ON master_kategori_produk (updated_at, id);

CREATE TABLE IF NOT EXISTS master_produk (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sku STRING NOT NULL UNIQUE,
    nama_produk STRING NOT NULL,
    kode_kategori STRING NOT NULL,
    satuan_standar STRING NOT NULL DEFAULT 'PCS',
    berat_kg DECIMAL(10,3) NOT NULL DEFAULT 1.000,
    status_aktif STRING NOT NULL DEFAULT 'AKTIF',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_produk_inc ON master_produk (updated_at, id);

CREATE TABLE IF NOT EXISTS master_supplier (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_supplier STRING NOT NULL UNIQUE,
    nama_supplier STRING NOT NULL,
    alamat STRING NOT NULL,
    kota STRING NOT NULL,
    telepon STRING,
    email STRING,
    kategori_pemasok STRING NOT NULL DEFAULT 'DISTRIBUTOR',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_supplier_inc ON master_supplier (updated_at, id);

CREATE TABLE IF NOT EXISTS master_customer (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_customer STRING NOT NULL UNIQUE,
    nama_customer STRING NOT NULL,
    tier_customer STRING NOT NULL DEFAULT 'REGULER',
    alamat STRING NOT NULL,
    kota STRING NOT NULL,
    telepon STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_customer_inc ON master_customer (updated_at, id);

CREATE TABLE IF NOT EXISTS master_karyawan (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_karyawan STRING NOT NULL UNIQUE,
    nama_karyawan STRING NOT NULL,
    jabatan STRING NOT NULL,
    departemen STRING NOT NULL,
    kode_warehouse STRING NOT NULL,
    status_aktif STRING NOT NULL DEFAULT 'AKTIF',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_karyawan_inc ON master_karyawan (updated_at, id);

CREATE TABLE IF NOT EXISTS master_kendaraan (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_kendaraan STRING NOT NULL UNIQUE,
    no_plat STRING NOT NULL,
    jenis_truk STRING NOT NULL,
    kapasitas_kg DECIMAL(10,2) NOT NULL DEFAULT 5000.00,
    status_kendaraan STRING NOT NULL DEFAULT 'TERSEDIA',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_kendaraan_inc ON master_kendaraan (updated_at, id);

CREATE TABLE IF NOT EXISTS master_driver (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kode_driver STRING NOT NULL UNIQUE,
    nama_driver STRING NOT NULL,
    no_sim STRING NOT NULL,
    telepon STRING,
    status_driver STRING NOT NULL DEFAULT 'AKTIF',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_master_driver_inc ON master_driver (updated_at, id);

-- =============================================================================
-- BAGIAN B: 5 TRANSAKSI WAREHOUSE (HEADER + DETAIL ITEM)
-- Kolom input manusia sengaja longgar (STRING) agar data kotor dapat masuk.
-- =============================================================================

-- 1. BARANG MASUK (INBOUND / RECEIVING)
CREATE TABLE IF NOT EXISTS trx_inbound_header (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_dokumen STRING,
    tanggal_inbound STRING,
    kode_warehouse STRING,
    kode_supplier STRING,
    nama_supplier_input STRING,
    kode_karyawan_penerima STRING,
    no_surat_jalan STRING,
    no_plat_pengirim STRING,
    status_dokumen STRING,
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_inbound_h_inc ON trx_inbound_header (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_inbound_detail (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    header_id UUID NOT NULL,
    line_no INT NOT NULL DEFAULT 1,
    sku STRING,
    nama_produk_input STRING,
    kode_lokasi STRING,
    qty STRING,
    satuan STRING,
    kondisi_barang STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_inbound_d_inc ON trx_inbound_detail (updated_at, id);
CREATE INDEX IF NOT EXISTS idx_trx_inbound_d_hdr ON trx_inbound_detail (header_id);

-- 2. STOCK OPNAME
CREATE TABLE IF NOT EXISTS trx_stock_opname_header (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_dokumen STRING,
    tanggal_opname STRING,
    kode_warehouse STRING,
    kode_karyawan_petugas STRING,
    nama_petugas_input STRING,
    status_opname STRING,
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_so_h_inc ON trx_stock_opname_header (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_stock_opname_detail (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    header_id UUID NOT NULL,
    line_no INT NOT NULL DEFAULT 1,
    sku STRING,
    kode_lokasi STRING,
    qty_sistem STRING,
    qty_fisik STRING,
    satuan STRING,
    keterangan_selisih STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_so_d_inc ON trx_stock_opname_detail (updated_at, id);
CREATE INDEX IF NOT EXISTS idx_trx_so_d_hdr ON trx_stock_opname_detail (header_id);

-- 3. BOOKING BARANG DI WAREHOUSE
CREATE TABLE IF NOT EXISTS trx_booking_header (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_dokumen STRING,
    tanggal_booking STRING,
    tanggal_expired_booking STRING,
    kode_warehouse STRING,
    kode_customer STRING,
    nama_customer_input STRING,
    kode_karyawan_admin STRING,
    status_booking STRING,
    prioritas STRING,
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_booking_h_inc ON trx_booking_header (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_booking_detail (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    header_id UUID NOT NULL,
    line_no INT NOT NULL DEFAULT 1,
    sku STRING,
    kode_lokasi STRING,
    qty_booking STRING,
    satuan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_booking_d_inc ON trx_booking_detail (updated_at, id);
CREATE INDEX IF NOT EXISTS idx_trx_booking_d_hdr ON trx_booking_detail (header_id);

-- 4. SORTING BARANG SEBELUM MASUK TRUK
CREATE TABLE IF NOT EXISTS trx_sorting_header (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_dokumen STRING,
    tanggal_sorting STRING,
    kode_warehouse STRING,
    no_booking_ref STRING,
    kode_karyawan_sorter STRING,
    kode_kendaraan_target STRING,
    no_plat_target STRING,
    zona_staging STRING,
    status_sorting STRING,
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_sorting_h_inc ON trx_sorting_header (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_sorting_detail (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    header_id UUID NOT NULL,
    line_no INT NOT NULL DEFAULT 1,
    sku STRING,
    kode_lokasi_asal STRING,
    qty_sorted STRING,
    satuan STRING,
    no_koli STRING,
    berat_total_kg STRING,
    hasil_qc STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_sorting_d_inc ON trx_sorting_detail (updated_at, id);
CREATE INDEX IF NOT EXISTS idx_trx_sorting_d_hdr ON trx_sorting_detail (header_id);

-- 5. PENGANGKUTAN (SHIPMENT / TRANSPORT)
CREATE TABLE IF NOT EXISTS trx_shipment_header (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_dokumen STRING,
    tanggal_berangkat STRING,
    tanggal_tiba_estimasi STRING,
    kode_warehouse_asal STRING,
    kode_customer STRING,
    nama_customer_input STRING,
    kode_kendaraan STRING,
    no_plat_input STRING,
    kode_driver STRING,
    nama_driver_input STRING,
    kode_karyawan_dispatcher STRING,
    status_shipment STRING,
    ongkos_kirim STRING,
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_shipment_h_inc ON trx_shipment_header (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_shipment_detail (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    header_id UUID NOT NULL,
    line_no INT NOT NULL DEFAULT 1,
    sku STRING,
    kode_lokasi_asal STRING,
    qty_kirim STRING,
    satuan STRING,
    berat_kg STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_shipment_d_inc ON trx_shipment_detail (updated_at, id);
CREATE INDEX IF NOT EXISTS idx_trx_shipment_d_hdr ON trx_shipment_detail (header_id);
