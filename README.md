# Proyek Data Warehouse Transaksi Jasa Penitipan Gudang (End-to-End)

## 1. Ringkasan Sistem & Alur Arsitektur Data

Proyek ini membangun aplikasi dan pipeline **Data Warehouse End-to-End** untuk layanan **Jasa Penitipan & Pengelolaan Barang di Gudang (Warehouse Storage & Fulfillment Service)** — berfokus pada kuantitas unit dan berat/volume fisik penitipan (`Kg`) tanpa fitur jual-beli barang:

```text
CockroachDB 3-Node Secure Cluster (TLS verify-full, tanpa --insecure — 17 Tabel Aktif)
   │  ├── 3 Node Terhubung (port 26257, 26258, 26259 — failover otomatis min. 2 node aktif)
   │  ├── Optimasi DD: UUID (gen_random_uuid()), Composite PK, & Covering Index STORING (...)
   │  ├── RBAC 4 Role DB: role_admin_gudang, role_operator_gudang, role_petugas_checker, role_etl_analyst
   │  ├── Skala >= 1.000.000 baris OLTP (~5% data kotor) + Proteksi Konkurensi Booking (FOR UPDATE)
   │  └── [Incremental Extract via updated_at & is_deleted]
   ▼
DuckDB Data Lake (data/warehouse_lake.duckdb)
   ├── layer raw   : data mentah + _batch_id, _ingested_at, _source_pk (idempotent upsert)
   ├── layer clean : normalisasi tanggal, trim/casing, mapping typo, validasi qty/referensi, dedup
   └── layer meta  : etl_watermark (17 tabel), etl_log, dq_typo_mapping, dq_log, dq_rejects & dq_dirty_events (histori append-only lintas batch)
   │  [ETLT: Extract -> Transform ringan -> Load ke stg -> Transform akhir SCD & Fact]
   ▼
DuckDB Data Warehouse (data/warehouse_dw.duckdb)
   ├── schema stg  : tabel staging hasil extract & transformasi ringan (kalkulasi berat & hash MD5)
   └── schema dw   : Star Schema (dim_date, unknown member -1, SCD Tipe 2, SCD Tipe 6,
                     5 Fact Aktif: fact_inbound, fact_booking, fact_shipment, fact_contract, fact_inspection
                     + arsip dw.fact_deleted_history agar 0 data hilang)
   │  [5 Laporan BI DW membaca HANYA dari DW]
   ▼
Backend FastAPI (port 8000, RBAC Middleware) & Frontend React + Vite (port 5173, LAN-ready)
```

### Ruang Lingkup Transaksi, Master, & Role RBAC
- **3 Jenis Transaksi Utama (Header + Detail) + 2 Tabel Operasional**:
  1. **Barang Masuk / Titipan Masuk (`inbound`)**: Pencatatan barang titipan masuk dari supplier/penitip ke lokasi rak gudang.
  2. **Booking Barang (`booking`)**: Reservasi pengeluaran/alokasi stok barang titipan oleh pemilik/customer (dilengkapi **Proteksi Stok Terbatas & Anti Double-Booking Konkuren**).
  3. **Pengangkutan / Shipment (`shipment`)**: Pengiriman barang titipan menggunakan armada truk dan driver menuju lokasi tujuan.
  4. **Kontrak Penyimpanan (`kontrak_penyimpanan`)** & **Pemeriksaan Barang (`trx_pemeriksaan`)**.
- **9 Tabel Master**: `master_warehouse`, `master_lokasi`, `master_kategori_produk`, `master_produk`, `master_supplier`, `master_customer`, `master_karyawan`, `master_kendaraan`, `master_driver`.
- **4 Role RBAC CockroachDB (`db/oltp/03_roles_and_grants.sql`)**:
  | Role DB | User DB | Password Demo | Hak Akses |
  |---|---|---|---|
  | `role_admin_gudang` | `user_admin` | `AdminGudang#2026` | Full CRUD seluruh tabel OLTP, ETL, Spam, & Report |
  | `role_operator_gudang` | `user_operator` | `OperatorGudang#2026` | Baca master/stok/kapasitas; INSERT/UPDATE transaksi (tanpa DELETE, tanpa ubah master/kontrak) |
  | `role_petugas_checker` | `user_checker` | `CheckerGudang#2026` | Baca master & transaksi; INSERT/UPDATE hanya `trx_pemeriksaan` |
  | `role_etl_analyst` | `user_analyst` | `AnalystDW#2026` | Read-Only (`SELECT`) seluruh tabel OLTP untuk ETL & 5 Laporan BI |
- **Simulasi Data Kotor ("Orang Rese" ~5%)**: Format tanggal beragam, qty negatif/nol/teks, spasi & huruf besar-kecil acak, typo nama/status, kolom wajib kosong, duplikat dokumen, satuan tidak konsisten, dan kode referensi master fiktif.

---

## 2. Konfigurasi Lingkungan & Koneksi (`.env`)

Salin `.env.example` menjadi `.env` dan sesuaikan dengan instance **CockroachDB** Anda:

```env
COCKROACH_HOST=127.0.0.1
COCKROACH_PORT=26257
COCKROACH_USER=root
COCKROACH_PASSWORD=
COCKROACH_DATABASE=defaultdb
COCKROACH_SSLMODE=disable

DUCKDB_LAKE_PATH=./data/warehouse_lake.duckdb
DUCKDB_DW_PATH=./data/warehouse_dw.duckdb

BACKEND_HOST=0.0.0.0
BACKEND_PORT=8000
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
VITE_API_BASE_URL=http://localhost:8000/api
```

---

## 3. Cara Menjalankan Sistem (Linux Fedora 44 & Windows)

### A. Langkah di Linux (Fedora 44) & macOS — Cluster 3-Node Secure (Tanpa `--insecure`)
Jalankan dari root proyek:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm install && cd ..

# Terminal 1 — Nyalakan Cluster 3-Node Secure TLS (otomatis buat CA, cert node/client, init, & tulis .env)
python scripts/cluster_manage.py serve

# Terminal 2 — Seed >= 1.000.000 baris OLTP (5% kotor) & jalankan ETL
python scripts/seed_oltp.py --reset               # default 120.000 header/trx (~1.080.000 baris OLTP)
python -m etl.run_pipeline                        # ETL #1: OLTP -> Data Lake -> DW
python -m etl.run_pipeline                        # ETL #2: Bukti idempotensi (0 baris ditarik)
python scripts/simulate_changes.py                # Simulasi perubahan master SCD2/SCD6 + soft-delete
python -m etl.run_pipeline                        # ETL #3: Versi SCD baru + histori DQ lintas batch

# Uji Failover (1 node dimatikan -> 2 node tetap aktif, aplikasi tetap jalan!)
python scripts/cluster_manage.py stop --nodes 3
python scripts/cluster_manage.py status
python scripts/cluster_manage.py start --nodes 3

# Jalankan Backend (Terminal 2) & Frontend LAN-ready (Terminal 3)
uvicorn backend.main:app --host 0.0.0.0 --port 8000
cd frontend && npm run dev
```

### B. Langkah di Windows

> Prasyarat: **Python 3.11+** (centang *Add to PATH* saat instalasi), **Node.js 18+**, dan **CockroachDB** yang sedang berjalan
> (mis. `cockroach.exe start-single-node --insecure --listen-addr=127.0.0.1:26257` dari folder instalasi CockroachDB).

### Cara Cepat (skrip `.bat`)
Dari Command Prompt / PowerShell di folder proyek:

```bat
setup_windows.bat            :: buat .venv, pip install, npm install, salin .env
:: edit file .env -> isi koneksi CockroachDB Anda

run_windows.bat seed         :: 1. Seed master + 5 x 1000 transaksi (~5% kotor) ke CockroachDB
run_windows.bat etl          :: 2. ETL pertama (CockroachDB -> Lake -> DW)
run_windows.bat etl          :: 3. ETL kedua (bukti idempotensi: 0 baris ditarik)
run_windows.bat simulate     :: 4. Simulasi perubahan master (SCD 2 & 6) + transaksi baru + soft-delete
run_windows.bat etl          :: 5. ETL ketiga (versi baru dimensi SCD & As-Of Join Fact)

run_windows.bat all          :: buka Backend (8000) + Frontend (5173) di 2 jendela
```

Perintah lain: `run_windows.bat backend`, `run_windows.bat frontend`, `run_windows.bat demo`, `run_windows.bat test`.

### Cara Manual (PowerShell)
```powershell
Copy-Item .env.example .env
# Sesuaikan isi .env dengan host/port/database CockroachDB Anda

py -m venv .venv
.\.venv\Scripts\Activate.ps1      # Command Prompt: .venv\Scripts\activate.bat
pip install -r requirements.txt

cd frontend; npm install; cd ..

python scripts\seed_oltp.py --reset
python -m etl.run_pipeline
python -m etl.run_pipeline
python scripts\simulate_changes.py
python -m etl.run_pipeline
```

> Jika `Activate.ps1` ditolak (*running scripts is disabled*), jalankan sekali:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Menjalankan Backend FastAPI (Port `8000`) & Frontend React (Port `5173`)
Buka 2 terminal terpisah:
- **Terminal 1 (Backend FastAPI)**:
  ```powershell
  .\.venv\Scripts\Activate.ps1
  uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
  ```
  *(Swagger API Docs dapat diakses di `http://localhost:8000/docs`)*
- **Terminal 2 (Frontend Vite)**:
  ```powershell
  cd frontend
  npm run dev
  ```
  *(Buka browser ke `http://localhost:5173` — panduan lengkap layar UI tersedia di [frontend/README.md](frontend/README.md))*

---

## 4. Panduan Demo & Penjelasan Detail: Uji Konkurensi 2 User Booking Saat Stok Terbatas (Race Condition)

Salah satu skenario kritis pada sistem pergudangan adalah ketika **2 user (operator/customer) berbeda menekan tombol Submit Booking di waktu yang sama persis** untuk **barang (`sku`) dan lokasi rak (`kode_lokasi`) yang sama**, padahal sisa stok yang tersedia di rak tersebut terbatas (tidak cukup untuk memenuhi kedua permintaan sekaligus).

### A. Mengapa Masalah Ini Terjadi Tanpa Penguncian Transaksi? (Fenomena *Race Condition*)
Tanpa penguncian tingkat transaksi database (*transactional locking*):
1. **User 1** dan **User 2** sama-sama melihat sisa stok `SKU-0040` di rak `LOC-MDN-D08` adalah **10 PCS**.
2. Pada milidetik yang sama (`t = 0 ms`), **User 1** men-submit booking **8 PCS** dan **User 2** men-submit booking **8 PCS**.
3. Jika aplikasi hanya melakukan `SELECT` biasa tanpa mengunci baris:
   - Proses User 1 membaca `Stok Tersedia = 10` ($8 \le 10 \rightarrow$ Lolos).
   - Sebelum User 1 sempat melakukan `COMMIT`, proses User 2 juga membaca `Stok Tersedia = 10` ($8 \le 10 \rightarrow$ Lolos).
   - Akibatnya, **kedua transaksi lolos** dengan total booking $8 + 8 = 16\text{ PCS}$ dari stok $10\text{ PCS}$ (**Overbooking / Stok Minus -6 PCS**).

### B. Bagaimana Sistem Ini Mencegah *Double-Booking*? ([backend/oltp_service.py](backend/oltp_service.py))
Pada fungsi `_check_booking_stock_availability()` di [backend/oltp_service.py](backend/oltp_service.py), setiap request `POST /api/transactions/booking` dan `PUT /api/transactions/booking/{id}` dieksekusi di dalam **1 transaksi atomik CockroachDB (`SERIALIZABLE` isolation)** dengan tahapan berikut:

1. **Agregasi Permintaan per `(sku, kode_lokasi)`**:
   Menjumlahkan seluruh `qty_booking` yang diminta dalam 1 dokumen untuk kombinasi `(sku, kode_lokasi)` yang sama.
2. **Penguncian Baris Rak/Lokasi (`SELECT ... FOR UPDATE`)**:
   ```sql
   SELECT kode_lokasi FROM master_lokasi WHERE UPPER(TRIM(kode_lokasi)) = %s FOR UPDATE;
   ```
   Perintah `FOR UPDATE` memaksa transaksi kedua yang mengakses lokasi rak yang sama untuk **menunggu (antre)** atau terkena **Serialization Conflict** sampai transaksi pertama selesai melakukan `COMMIT`.
3. **Perhitungan Stok Tersedia (*Available Stock*) Secara Real-Time**:
   - **Total Inbound Aktif**: Menjumlahkan seluruh `qty` dari `trx_inbound_detail` + `trx_inbound_header` yang aktif (`is_deleted = false` dan status bukan `BATAL`/`CANCELLED`) pada `(sku, kode_lokasi)` tersebut.
   - **Total Booking Aktif (`FOR UPDATE`)**: Menjumlahkan seluruh `qty_booking` dari `trx_booking_detail` + `trx_booking_header` yang aktif (`is_deleted = false` dan status bukan `CANCELLED`/`BATAL`) pada `(sku, kode_lokasi)` tersebut sambil mengunci baris pembacaannya.
   - **Rumus Validasi**:
     $$\text{Stok Tersedia} = \text{Total Inbound Aktif} - \text{Total Booking Aktif}$$
4. **Keputusan Atomik (Hanya 1 User Lolos, User ke-2 Ditolak HTTP `409 Conflict`)**:
   - **Transaksi User Pertama** yang memperoleh kunci melihat $\text{Stok Tersedia} = 10\text{ PCS}$, memvalidasi $8 \le 10$, menyisipkan data booking, dan melakukan `COMMIT`. Sisa stok kini menjadi $10 - 8 = 2\text{ PCS}$.
   - **Transaksi User Kedua** yang berjalan bersamaan:
     - Bila menunggu kunci selesai, ia kini membaca $\text{Stok Tersedia} = 2\text{ PCS}$. Karena permintaan $8 > 2$, transaksi langsung dibatalkan (`ROLLBACK`) dan API mengembalikan **HTTP 409 Conflict**:
       > `"Stok tidak mencukupi untuk SKU SKU-0040 di lokasi LOC-MDN-D08! Stok Tersedia: 2 (Total Inbound: 10, Sudah Dibooking: 8), Permintaan Booking: 8."`
     - Bila CockroachDB mendeteksi tabrakan *read-write* paralel pada level `SERIALIZABLE` (`pg_errors.SerializationFailure` / `SQLSTATE 40001`), transaksi kedua langsung di-*abort* oleh database dan API mengembalikan **HTTP 409 Conflict**:
       > `"Konflik transaksi konkuren (SerializationFailure): stok sedang diproses oleh user lain pada waktu bersamaan. Silakan coba lagi."`

```mermaid
sequenceDiagram
    participant U1 as User 1 (Browser / Thread 1)
    participant U2 as User 2 (Browser / Thread 2)
    participant API as FastAPI Backend (oltp_service.py)
    participant DB as CockroachDB OLTP (SERIALIZABLE)

    Note over DB: Stok Awal (SKU-0040 @ LOC-MDN-D08) = 10 PCS
    par Submit di Waktu yang Sama
        U1->>API: POST /api/transactions/booking (Minta 8 PCS)
        U2->>API: POST /api/transactions/booking (Minta 8 PCS)
    end
    API->>DB: [Tx 1] BEGIN & SELECT master_lokasi FOR UPDATE
    API->>DB: [Tx 2] BEGIN & SELECT master_lokasi FOR UPDATE (Menunggu / Serialization Check)
    DB-->>API: [Tx 1] Inbound=10, Booked=0 -> Tersedia=10 PCS (8 <= 10 OK)
    API->>DB: [Tx 1] INSERT trx_booking_header & detail + COMMIT
    DB-->>U1: HTTP 201 Created (Booking User 1 Berhasil!)
    DB-->>API: [Tx 2] Inbound=10, Booked=8 -> Tersedia=2 PCS (8 > 2 GAGAL!)
    API->>DB: [Tx 2] ROLLBACK
    DB-->>U2: HTTP 409 Conflict ("Stok tidak mencukupi! Tersedia: 2, Permintaan: 8")
```

---

### C. Langkah-Langkah Demo Uji 2 User Submit Booking Bersamaan

Anda dapat mendemokan skenario ini dengan **2 Cara**: menggunakan **2 Jendela Browser secara berdampingan** di Frontend UI, atau menggunakan **Script Simulasi Paralel Otomatis** di Terminal.

#### Cara 1 — Demo Visual Menggunakan 2 Jendela Browser (Side-by-Side) di Frontend
1. Buka aplikasi frontend di **`http://localhost:5173`**.
2. **Siapkan Stok Terbatas (10 PCS) via Menu `Barang Masuk (Inbound)`**:
   - Klik menu **`Barang Masuk (Inbound)`** di sidebar kiri, lalu klik **`+ Tambah Transaksi`**.
   - Isi **Data Header**:
     - `No. Dokumen`: `INB-DEMO-LIMIT-01`
     - `Tanggal Inbound`: `2026-11-24`
     - `Kode Warehouse`: pilih `WH-MDN-01 — Gudang Hub Medan`
     - `Kode Supplier / Penitip`: pilih `SUP-001`
     - `Status Dokumen`: `DITERIMA`
   - Isi **Detail Item**:
     - `SKU`: pilih `SKU-0040 — Pallet Plastik Heavy Duty`
     - `Kode Lokasi / Rak`: pilih `LOC-MDN-D08 (WH-MDN-01 / ZONA-COLD)` *(atau lokasi yang belum memiliki stok SKU-0040)*
     - `Qty`: `10`
     - `Satuan`: `PCS`
     - `Kondisi`: `BAIK`
   - Klik **`Simpan ke CockroachDB`**. Sekarang lokasi `LOC-MDN-D08` memiliki stok `SKU-0040` sebesar **10 PCS**.
3. **Buka 2 Jendela Browser Berdampingan (Jendela A = User 1, Jendela B = User 2)**:
   - Pada kedua jendela, buka menu **`Booking Barang`** lalu klik **`+ Tambah Transaksi`**.
   - **Di Jendela A (User 1)**, isi:
     - `No. Dokumen`: `BKG-USER-1`
     - `Kode Warehouse`: `WH-MDN-01`
     - `Kode Customer`: `CUST-001`
     - `Status Booking`: `CONFIRMED`
     - **Detail Item**: `SKU` = `SKU-0040`, `Kode Lokasi` = `LOC-MDN-D08`, `Qty Booking` = **`8`**, `Satuan` = `PCS`.
   - **Di Jendela B (User 2)**, isi detail barang & lokasi yang **sama persis**:
     - `No. Dokumen`: `BKG-USER-2`
     - `Kode Warehouse`: `WH-MDN-01`
     - `Kode Customer`: `CUST-002`
     - `Status Booking`: `CONFIRMED`
     - **Detail Item**: `SKU` = `SKU-0040`, `Kode Lokasi` = `LOC-MDN-D08`, `Qty Booking` = **`8`**, `Satuan` = `PCS`.
4. **Submit Bersamaan**:
   - Klik tombol **`Simpan ke CockroachDB`** pada Jendela A dan Jendela B.
5. **Hasil yang Tampil di Layar**:
   - **Jendela User 1 (Lolos)**: Modal tertutup dan muncul banner hijau:
     `Transaksi BKG-USER-1 berhasil disimpan ke CockroachDB.`
   - **Jendela User 2 (Ditolak)**: Muncul banner merah **Kendala Koneksi / Request OLTP**:
     `Stok tidak mencukupi untuk SKU SKU-0040 di lokasi LOC-MDN-D08! Stok Tersedia: 2.00 (Total Inbound: 10.00, Sudah Dibooking: 8.00), Permintaan Booking: 8.00.`
   - Jika **User 2** mengubah `Qty Booking` dari `8` menjadi **`2`** (sesuai sisa stok tersedia) lalu klik **`Simpan ke CockroachDB`**, barulah transaksi User 2 berhasil disimpan!

#### Cara 2 — Demo Simultan Otomatis di Milidetik yang Sama via Script CLI ([scripts/demo_concurrent_booking.py](scripts/demo_concurrent_booking.py))
Untuk membuktikan bahwa dua request HTTP yang ditembakkan pada **milidetik yang sama persis** (`threading.Barrier(2)`) tetap hanya meloloskan tepat 1 user:

```powershell
.\.venv\Scripts\Activate.ps1
python scripts\demo_concurrent_booking.py --cleanup
# atau: run_windows.bat demo
```

Contoh output yang dihasilkan:
```text
=== [LANGKAH 1] Menyiapkan Skenario Stok Terbatas di WH-JKT-01 (LOC-JKT-A01, SKU-0001) ===
  -> Inbound INB-DEMO-STOCK-12345 (+10 PCS) berhasil dibuat
  -> Total Stok Tersedia saat ini untuk (SKU-0001, LOC-JKT-A01): 10.0 PCS

=== [LANGKAH 2] 2 User Men-submit Booking Secara Bersamaan (Simultan) ===
  -> Stok Tersedia : 10.0 PCS
  -> User 1 meminta: 6 PCS (No. Dokumen: BKG-USER1-12345)
  -> User 2 meminta: 6 PCS (No. Dokumen: BKG-USER2-12345)
  -> Total diminta : 12 PCS (Melebihi stok 10.0 PCS!)

=== [LANGKAH 3] Hasil Eksekusi Konkuren ===
  [LOLOS - HTTP 201] User 1 (BKG-USER1-12345) berhasil menyimpan booking 6 PCS
  [DITOLAK - HTTP 409] User 2 (BKG-USER2-12345) gagal menyimpan booking -> Alasan: Stok tidak mencukupi untuk SKU SKU-0001 di lokasi LOC-JKT-A01! Stok Tersedia: 4 (Total Inbound: 10, Sudah Dibooking: 6), Permintaan Booking: 6.

[VERIFIKASI BERHASIL] Tepat 1 User lolos (HTTP 201) dan 1 User ditolak (HTTP 409 Conflict)!
```

---

## 5. Penjelasan Detail Skema OLTP, Data Lake, dan Data Warehouse

### A. OLTP CockroachDB (`db/oltp/01_schema_oltp.sql` & `02_schema_operasional.sql`, [ERD OLTP](docs/erd_oltp.md))
- **9 Tabel Master**: `master_warehouse`, `master_lokasi`, `master_kategori_produk`, `master_produk` (menyimpan `satuan_standar` dan `berat_kg` tanpa harga jual), `master_supplier`, `master_customer`, `master_karyawan`, `master_kendaraan`, `master_driver`.
- **10 Tabel Transaksi (5 Header + 5 Detail)** + **2 Tabel Operasional** (`kontrak_penyimpanan`, `trx_pemeriksaan`) — total **21 tabel sumber**:
  - Kolom rawan input manusia (`tanggal_*`, `sku`, `qty*`, `satuan`, `status_*`, `no_plat*`, `kode_*`) dirancang bertipe `STRING` longgar agar simulasi data kotor ("orang rese" ~5%) dapat masuk ke OLTP dan diuji pembersihannya oleh Data Quality Engine di Data Lake.
  - Seluruh 21 tabel memiliki `created_at`, `updated_at`, dan `is_deleted` untuk mendukung **Incremental Extraction** dan **Soft Delete**.

### B. Data Lake DuckDB (`db/lake/01_schema_lake.sql`, `db/lake/02_seed_dq_mapping.sql`)
- **`raw.*`**: Salinan persis dari 21 tabel OLTP + `_batch_id`, `_ingested_at`, `_source_pk` (di-*upsert* secara idempoten berdasarkan `_source_pk`).
- **`clean.*`**: Data bersih bertipe kuat (`DATE`, `DECIMAL`, `INTEGER`, `VARCHAR` terstandarisasi) setelah melalui:
  - Normalisasi multi-format tanggal (`DD/MM/YYYY`, `YYYY.MM.DD`, `DD Mon YYYY` $\rightarrow$ `YYYY-MM-DD`).
  - Pembersihan spasi berlebih, kapitalisasi kode, format nomor plat kendaraan, dan nama perusahaan (`PT`, `CV`, `UD`, `Tbk`).
  - Pemetaan typo status, satuan, kondisi barang, hasil QC, dan prioritas menggunakan kamus `meta.dq_typo_mapping`.
  - Ekstraksi angka dari kuantitas yang bercampur teks satuan (mis. `"25 pcs"` $\rightarrow$ `25.00`).
  - Validasi kontrak penyimpanan (`durasi_bulan`, `total_nilai_kontrak`, referensi customer & gudang) dan hasil pemeriksaan barang (`trx_pemeriksaan`).
- **`meta.*`**:
  - `meta.etl_watermark`: Menyimpan `(last_updated_at, last_source_pk)` untuk setiap tabel sumber (**21 tabel**).
  - `meta.dq_rejects`: Menyimpan baris yang ditolak beserta `rule_code` (`MISSING_REQUIRED_FIELD`, `DUPLICATE_DOCUMENT`, `INVALID_DATE`, `INVALID_MASTER_REF`, `INVALID_QTY`, `INVALID_STATUS`, `PARENT_HEADER_REJECTED`) dan `raw_payload` JSON.
  - `meta.dq_dirty_events` & `meta.dq_log`: Mencatat audit setiap atribut kotor yang berhasil diperbaiki (*Auto-Fix*).

### C. Data Warehouse DuckDB (`db/dw/01_schema_dw.sql`, [Star Schema DW](docs/star_schema_dw.md))
- **`stg.*`**: Tabel staging untuk pola **ETLT** (`clean.*` $\rightarrow$ kalkulasi berat penitipan, nilai kontrak, & hash MD5 $\rightarrow$ `stg.*` $\rightarrow$ transformasi akhir SCD & Fact di DW).
- **`dw.*`**:
  - `dim_date` (kalender 2015–2030 + Unknown `-1`) dan **Unknown Member `-1`** di seluruh dimensi.
  - **SCD Tipe 2**: `dim_supplier`, `dim_customer`, `dim_location`, `dim_employee` (serta `dim_warehouse`, `dim_vehicle`, `dim_driver`) lengkap dengan `effective_from`, `effective_to`, `is_current`, dan `version`.
  - **SCD Tipe 6 (Hybrid Type 1 + 2 + 3)**: `dim_product` melacak perubahan **kategori** dan **berat satuan (`berat_kg`)** barang titipan melalui kolom `current_nama_kategori`, `current_berat_kg` (Type 1 — diperbarui di seluruh versi SKU), `historical_nama_kategori`, `historical_berat_kg` (Type 2 — nilai saat transaksi terjadi), serta `previous_nama_kategori`, `previous_berat_kg` (Type 3 — nilai tepat satu versi sebelumnya).
  - **7 Fact Tables**: 5 fact transaksi utama (`fact_inbound`, `fact_stock_opname`, `fact_booking`, `fact_sorting`, `fact_shipment`) + 2 fact operasional (`fact_contract` dan `fact_inspection`), seluruhnya menggunakan **As-Of Join** (`trx_timestamp >= dim.effective_from AND trx_timestamp < dim.effective_to`).

---

## 6. Pengujian Otomatis (`pytest`)

Untuk menjalankan seluruh rangkaian pengujian otomatis (mencakup CRUD 5 transaksi, validasi negatif API, simulasi *race condition* 2 user booking stok terbatas, Data Quality Auto-Fix & Rejects, idempotensi ETL, SCD Tipe 2 & Tipe 6, serta Report & Export CSV):

```powershell
.\.venv\Scripts\Activate.ps1
pytest -v
# atau: run_windows.bat test
```

---

## 7. Fitur Operasional Gudang

Menu **Operasional Gudang** di frontend (halaman awal aplikasi). Seluruh data dibaca *real-time* dari OLTP CockroachDB (bukan dari DW), sehingga langsung berubah setelah transaksi disimpan.

| Menu | Fungsi | Endpoint |
|---|---|---|
| **Kapasitas Gudang** | Utilisasi tiap gudang (kapasitas, terpakai, sisa, %), status AMAN / HAMPIR PENUH / PENUH, kapasitas per lokasi rak, ruang yang sudah dikontrak, pendapatan sewa per gudang, serta **Export CSV** | `GET /api/capacity`, `GET /api/capacity/export.csv` |
| **Master Produk** | Pencarian produk langsung saat mengetik (SKU / nama / kategori), tambah produk (SKU otomatis `SKU-xxxx`), edit produk (tanpa harga jual). Perubahan berat/kategori tercatat sebagai versi SCD Tipe 6 setelah ETL | `GET/POST /api/products`, `PUT /api/products/{sku}` |
| **Stok per Item & Lokasi** | Report stok setiap barang: total masuk, keluar, stok, dibooking, **di gudang & rak mana saja** barang disimpan, riwayat pergerakan, serta **Export CSV** | `GET /api/stock/items`, `GET /api/stock/items/export.csv`, `GET /api/stock/items/{sku}` |
| **Kontrak & Biaya Sewa** | Kontrak jasa penyimpanan per customer & gudang. Tarif standar **Rp 30.000.000/bulan** (bisa diubah), masa berlaku (tanggal mulai – selesai atau durasi bulan), sisa hari, status (AKTIF / SEGERA BERAKHIR ≤ 30 hari / BERAKHIR / BELUM MULAI), total nilai kontrak, tagihan jatuh tempo, jadwal tagihan bulanan, proteksi over-capacity, serta **Export CSV** | `GET/POST /api/contracts`, `GET /api/contracts/export.csv`, `GET/PUT/DELETE /api/contracts/{id}` |
| **Pengecekan Barang** | Setiap baris transaksi punya tombol **Cek**: validasi otomatis (no. dokumen unik, tanggal, gudang, mitra, SKU, lokasi sesuai gudang, qty, satuan, ketersediaan stok, kapasitas rak termasuk dokumen tersimpan, berat) + verifikasi fisik petugas (qty dihitung, sesuai/tidak, catatan) yang tersimpan sebagai riwayat. Di form tambah/edit transaksi ada tombol **Cek Barang** untuk memvalidasi sebelum menyimpan | `GET/POST /api/transactions/{jenis}/{id}/check`, `POST /api/checks/preview/{jenis}`, `GET /api/checks` |

**Rumus stok:** `Stok di rak = Total Barang Masuk (Inbound) − Total Barang Keluar (Shipment)` per (SKU, lokasi), dokumen BATAL/CANCELLED dan data terhapus diabaikan. `Dibooking` = total booking aktif.

**Integrasi ETL & Data Warehouse:** Tabel `kontrak_penyimpanan` dan `trx_pemeriksaan` (`db/oltp/02_schema_operasional.sql`) ikut ditarik secara incremental ke DuckDB Data Lake (`raw.*` & `clean.*`) dan dimuat ke Data Warehouse (`dw.fact_contract` & `dw.fact_inspection`) serta memiliki halaman report DW tersendiri (**Report Kontrak Sewa** & **Report Pengecekan**). Perintah `seed_oltp.py --reset` otomatis mengisi 6 contoh kontrak dan 5 contoh pemeriksaan, dengan kapasitas rak per gudang yang proporsional (`jumlah kapasitas rak = kapasitas_total gudang`) serta penempatan SKU per rak (*fixed-bin slotting*) agar utilisasi gudang dan cek stok pengiriman realistis.
