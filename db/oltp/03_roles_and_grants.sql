-- =============================================================================
-- RBAC (Role-Based Access Control) CockroachDB - 4 Jenis Role & Hak Aksesnya
-- =============================================================================
-- 1. role_admin_gudang    (user_admin)    : Akses penuh SELECT/INSERT/UPDATE/DELETE seluruh tabel OLTP
-- 2. role_operator_gudang (user_operator) : SELECT master/kontrak/cek, SELECT/INSERT/UPDATE transaksi (tanpa DELETE fisik, tanpa ubah master/kontrak)
-- 3. role_petugas_checker (user_checker)  : SELECT master & transaksi, SELECT/INSERT/UPDATE hanya pada trx_pemeriksaan
-- 4. role_etl_analyst     (user_analyst)  : Read-only (SELECT saja) pada seluruh tabel OLTP untuk ETL & BI Reporting
-- =============================================================================

CREATE ROLE IF NOT EXISTS role_admin_gudang;
CREATE ROLE IF NOT EXISTS role_operator_gudang;
CREATE ROLE IF NOT EXISTS role_petugas_checker;
CREATE ROLE IF NOT EXISTS role_etl_analyst;

CREATE USER IF NOT EXISTS user_admin WITH PASSWORD 'AdminGudang#2026';
CREATE USER IF NOT EXISTS user_operator WITH PASSWORD 'OperatorGudang#2026';
CREATE USER IF NOT EXISTS user_checker WITH PASSWORD 'CheckerGudang#2026';
CREATE USER IF NOT EXISTS user_analyst WITH PASSWORD 'AnalystDW#2026';

GRANT role_admin_gudang TO user_admin;
GRANT role_operator_gudang TO user_operator;
GRANT role_petugas_checker TO user_checker;
GRANT role_etl_analyst TO user_analyst;

-- Hak akses database & schema
GRANT CONNECT ON DATABASE __DB_NAME__ TO role_admin_gudang, role_operator_gudang, role_petugas_checker, role_etl_analyst;
GRANT USAGE ON SCHEMA public TO role_admin_gudang, role_operator_gudang, role_petugas_checker, role_etl_analyst;

-- 1. Admin Gudang: Full CRUD di seluruh tabel OLTP
GRANT CREATE ON SCHEMA public TO role_admin_gudang;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO role_admin_gudang;

-- 2. Operator Gudang: baca master & operasional, tulis transaksi (INSERT/UPDATE saja, tanpa DELETE)
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM role_operator_gudang;
GRANT SELECT ON
    master_warehouse, master_lokasi, master_kategori_produk, master_produk,
    master_supplier, master_customer, master_karyawan, master_kendaraan, master_driver,
    kontrak_penyimpanan, trx_pemeriksaan
TO role_operator_gudang;
GRANT SELECT, INSERT, UPDATE ON
    trx_inbound_header, trx_inbound_detail,
    trx_booking_header, trx_booking_detail,
    trx_shipment_header, trx_shipment_detail,
    trx_stock_opname_header, trx_stock_opname_detail,
    trx_sorting_header, trx_sorting_detail
TO role_operator_gudang;

-- 3. Petugas Checker / QC: baca master & transaksi, tulis hanya trx_pemeriksaan
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM role_petugas_checker;
GRANT SELECT ON
    master_warehouse, master_lokasi, master_kategori_produk, master_produk,
    master_supplier, master_customer, master_karyawan, master_kendaraan, master_driver,
    kontrak_penyimpanan,
    trx_inbound_header, trx_inbound_detail,
    trx_booking_header, trx_booking_detail,
    trx_shipment_header, trx_shipment_detail,
    trx_stock_opname_header, trx_stock_opname_detail,
    trx_sorting_header, trx_sorting_detail
TO role_petugas_checker;
GRANT SELECT, INSERT, UPDATE ON trx_pemeriksaan TO role_petugas_checker;

-- 4. ETL & BI Analyst: Read-Only pada seluruh tabel OLTP
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM role_etl_analyst;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO role_etl_analyst;
