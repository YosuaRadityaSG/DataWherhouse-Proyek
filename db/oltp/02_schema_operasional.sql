-- =============================================================================
-- DDL OLTP TAMBAHAN (CockroachDB) - Fitur Operasional Gudang
-- =============================================================================
-- 1. kontrak_penyimpanan : kontrak sewa jasa penyimpanan per customer & gudang
--                          (tarif bulanan, masa berlaku mulai - selesai).
-- 2. trx_pemeriksaan     : hasil pengecekan barang untuk setiap transaksi
--                          (otomatis + verifikasi petugas).
-- Kedua tabel ini ikut ditarik secara incremental (updated_at, is_deleted) ke
-- DuckDB Data Lake (raw/clean) dan dimuat ke Data Warehouse (dw.fact_contract &
-- dw.fact_inspection) bersama 19 tabel OLTP utama (total 21 tabel sumber).
-- =============================================================================

CREATE TABLE IF NOT EXISTS kontrak_penyimpanan (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    no_kontrak STRING NOT NULL,
    kode_customer STRING NOT NULL,
    kode_warehouse STRING NOT NULL,
    tanggal_mulai DATE NOT NULL,
    tanggal_selesai DATE NOT NULL,
    tarif_bulanan DECIMAL(16,2) NOT NULL DEFAULT 30000000,
    kapasitas_unit INT NOT NULL DEFAULT 0,
    status_kontrak STRING NOT NULL DEFAULT 'AKTIF',
    catatan STRING,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_kontrak_penyimpanan_inc ON kontrak_penyimpanan (updated_at, id);

CREATE TABLE IF NOT EXISTS trx_pemeriksaan (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    trx_type STRING NOT NULL,
    header_id STRING NOT NULL,
    no_dokumen STRING,
    hasil STRING NOT NULL,
    hasil_otomatis STRING NOT NULL,
    diperiksa_oleh STRING NOT NULL,
    catatan STRING,
    detail_json STRING,
    diperiksa_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    is_deleted BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS idx_trx_pemeriksaan_hdr ON trx_pemeriksaan (trx_type, header_id);
CREATE INDEX IF NOT EXISTS idx_trx_pemeriksaan_inc ON trx_pemeriksaan (updated_at, id);
