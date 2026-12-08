# Pemenuhan Seluruh Kriteria Proyek DD & DW — Implementation Plan

> **Execution:** Follow this plan task-by-task within the user-authorized scope.

**Goal:** Melengkapi proyek Warehouse Data Warehouse agar memenuhi 100% kriteria DD (Cluster 3 node secure tanpa `--insecure`, optimasi `STORING` + Composite PK + UUID, RBAC Role per jenis user, ≥ 1.000.000 data, multi-user konkuren) dan DW (Data Swamp incremental + 5% kotor, Transform dengan histori audit, Star Schema + SCD tanpa data hilang, 5 Laporan BI).

**Architecture:** CockroachDB 3-node secure cluster (TLS `verify-full`, multi-host failover via libpq DSN) dengan skema OLTP teroptimasi (Composite PK pada tabel detail/operasional, UUID, index `STORING`) serta 4 role database (`role_admin_gudang`, `role_operator_gudang`, `role_petugas_checker`, `role_etl_analyst`) yang diterapkan di level CockroachDB maupun FastAPI/React. Seeder berbasis `COPY FROM STDIN` dan pipeline ETL incremental-batch pada DuckDB Lake + DW menjamin performa cepat pada volume ≥ 1.000.000 baris sambil menyimpan histori audit DQ lintas-batch dan arsip soft-delete di DW.

**Tech Stack:** CockroachDB v26 (3-node secure TLS cluster), Python 3 / psycopg3 / FastAPI, DuckDB (Lake & Star Schema DW), React + Vite, pytest.

---

### Task 1: Cluster 3 Node Secure (DD #1 & Bonus #5)
- **Files:** `scripts/cluster_manage.py`, `.gitignore`, `.env.example`, `etl/config.py`, `etl/db_init.py`
- Buat CLI pengelola cluster 3 node secure (`setup`, `start`, `stop`, `status`, `write-env`) dengan CA + node cert + client certs (`root` + 4 user role) tanpa `--insecure`.
- Tambahkan dukungan multi-host failover (`COCKROACH_HOSTS`) dan parameter TLS (`COCKROACH_SSLROOTCERT`, `COCKROACH_SSLCERT`, `COCKROACH_SSLKEY`) di `etl/config.py`.

### Task 2: Optimasi Skema OLTP & RBAC Role CockroachDB (DD #2 & #3)
- **Files:** `db/oltp/01_schema_oltp.sql`, `db/oltp/02_schema_operasional.sql`, `db/oltp/03_roles_and_grants.sql`
- Terapkan **Composite PK** `(header_id, id)` pada seluruh tabel `trx_*_detail`, `(kode_warehouse, id)` pada `kontrak_penyimpanan`, dan `(trx_type, header_id, id)` pada `trx_pemeriksaan`, dengan tetap mempertahankan `UUID` (`gen_random_uuid()`).
- Tambahkan covering index **`STORING (...)`** pada query stok, listing/paginasi transaksi, kontrak, pemeriksaan, dan master produk.
- Buat DDL RBAC `03_roles_and_grants.sql` dengan 4 role + 4 user (`user_admin`, `user_operator`, `user_checker`, `user_analyst`) beserta `GRANT`/`REVOKE` granular.

### Task 3: Backend RBAC, Cluster Health, Multi-User LAN, & Optimasi SQL 1M Baris (DD #1, #2, #3, #6, #7)
- **Files:** `backend/auth_service.py`, `backend/main.py`, `backend/oltp_service.py`, `backend/warehouse_service.py`, `frontend/vite.config.js`
- Tambah middleware/dependency RBAC berbasis token & `X-User-Role`, login endpoint (`/api/auth/login`, `/api/auth/roles`, `/api/auth/me`), serta koneksi CockroachDB menggunakan user role aktif bila tersedia.
- Tambah endpoint `GET /api/cluster/status` untuk memantau 3 node aktif, status TLS secure, dan bukti index `STORING`/Composite PK.
- Optimasi `list_transactions` (paginasi header dulu + subquery Composite PK) dan `warehouse_service.py` (agregasi stok langsung di SQL) agar responsif pada ≥ 1.000.000 baris.
- Aktifkan `host: true` di `frontend/vite.config.js` untuk akses multi-user LAN.

### Task 4: Seeder 1.000.000+ Baris Cepat & ETL Incremental + Histori Audit (DD #6, DW #1, #2, #3)
- **Files:** `scripts/dirty_generator.py`, `scripts/seed_oltp.py`, `etl/extract_oltp.py`, `etl/clean_lake.py`, `etl/load_dw_etlt.py`, `db/dw/01_schema_dw.sql`, `etl/run_pipeline.py`
- Upgrade `seed_oltp.py` dengan streaming batch `COPY FROM STDIN` (`--count 120000` menghasilkan > 1.080.000 baris OLTP dengan 5% data kotor dan stok realistis).
- Upgrade `extract_oltp.py` dengan keyset pagination (chunk 50.000 baris) + `INSERT OR REPLACE`.
- Upgrade `clean_lake.py` agar: (a) mendukung pembersihan incremental per batch (dan SQL/chunk cepat saat load 1M baris), (b) **tidak menghapus histori** `meta.dq_dirty_events` & `meta.dq_rejects` antar batch (menandai `is_resolved = TRUE` bila data lama diperbaiki).
- Tambah tabel arsip `dw.fact_deleted_history` di DW agar baris fact yang di-soft-delete di OLTP tetap tersimpan historisnya (0 data hilang).

### Task 5: Frontend UI Cluster 3 Node & Role/Login Switcher (DD #1, #3, #5)
- **Files:** `frontend/src/api.js`, `frontend/src/App.jsx`, `frontend/src/pages/ClusterRolePage.jsx`
- Tambah status TLS & 3-node cluster, Role/Login switcher di sidebar (mendukung login & perpindahan role `Admin`, `Operator`, `Checker`, `Analyst`), serta halaman **Cluster & Hak Akses** untuk demo langsung ke dosen.

### Task 6: Eksekusi & Verifikasi End-to-End (Verification Before Completion)
- Nyalakan 3 node secure cluster, seed ≥ 1.000.000 baris (5% kotor), jalankan ETL #1 (full), ETL #2 (idempoten = 0), simulasi perubahan + ETL #3 (SCD2/SCD6 + histori DQ lintas-batch).
- Uji failover: matikan Node 3 (tersisa 2 node aktif) -> pastikan query & API tetap sukses! Lalu nyalakan kembali Node 3.
- Uji RBAC real di CockroachDB (`permission denied` untuk role terbatas) & di FastAPI (`403 Forbidden`).
- Uji `EXPLAIN` di CockroachDB untuk membuktikan pemakaian index `STORING` & Composite PK.
- Jalankan `pytest -v` (termasuk tes baru untuk RBAC, Composite PK, STORING, histori DQ, multi-host TLS config) & `npm run build`.
