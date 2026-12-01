# Panduan Penggunaan Frontend — Warehouse DW Studio

Panduan langkah demi langkah untuk menjalankan aplikasi antarmuka **React + Vite** (`frontend/`) dan mengoperasikan seluruh fitur yang tersedia secara end-to-end.

---

## 1. Persiapan & Menjalankan Frontend

Pastikan **CockroachDB**, **Backend FastAPI**, dan **Node.js/npm** sudah siap sebelum membuka antarmuka web.

### Langkah 1 — Pastikan Backend FastAPI Berjalan (Port `8000`)
Frontend meneruskan seluruh request `/api/*` ke backend di `http://localhost:8000` (dikonfigurasi pada [vite.config.js](vite.config.js)). Dari root proyek:

```bash
# Linux / macOS
source .venv/bin/activate
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

```powershell
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### Langkah 2 — Install & Jalankan Frontend (Port `5173`)
Buka terminal baru:

```bash
cd frontend   # dari folder root proyek
npm install
npm run dev
```

Buka browser dan akses: **`http://localhost:5173`** *(halaman awal default: **Kapasitas Gudang**).*

### Langkah 3 — Cek Status Koneksi di Sidebar
Di bagian kiri atas sidebar terdapat badge status:
- **`CockroachDB terhubung`** (hijau): koneksi ke CockroachDB via `.env` aktif. Seluruh halaman **Operasional Gudang**, **Transaksi OLTP**, **Spam Generator**, **Simulasi Perubahan Master**, dan **Ekstraksi ETL** siap digunakan.
- **`CockroachDB offline`** (kuning): CockroachDB belum aktif atau `.env` belum terisi. Halaman **Report DW**, **Overview DW & SCD**, dan **Data Quality (Lake)** tetap dapat membaca DuckDB yang sudah terisi, tetapi fitur operasional & tulis OLTP akan menampilkan banner kendala koneksi.

---

## 2. Alur Demo End-to-End yang Disarankan

Jika Anda ingin mendemokan seluruh alur **OLTP -> Uji Konkurensi 2 User Booking Stok Terbatas -> Data Lake (Raw/Clean/Reject) -> Data Warehouse (SCD 2 & 6) -> Report**:
1. Pastikan seeder awal sudah masuk (`python scripts/seed_oltp.py --reset` dari terminal) atau gunakan **CRUD / Spam** di frontend.
2. **Demo 2 User Submit Booking Bersamaan Saat Stok Terbatas**: Ikuti panduan pada **Sub-bagian 2.1** di bawah menggunakan 2 tab/jendela browser berdampingan (atau jalankan `python scripts/demo_concurrent_booking.py`).
3. Jalankan **ETL Incremental** di menu **`Kontrol ETL & Watermark`** lalu klik sekali lagi untuk membuktikan idempotensi (`Extracted = 0`).
4. Buka menu **`Spam & Orang Rese`**, suntikkan data kotor dan jalankan simulasi perubahan master.
5. Kembali ke **`Kontrol ETL & Watermark`**, klik **`Jalankan ETL Incremental`**.
6. Buka **`Data Quality (Lake)`** untuk melihat data kotor yang ditemukan, diperbaiki, dan ditolak.
7. Buka **`Overview DW & SCD`** untuk melihat versi SCD Tipe 2 dan Tipe 6 bertambah.
8. Buka kelima menu **`Report ...`** untuk memfilter data, melihat grafik berat/volume penitipan, dan menekan **`Export CSV`**.

---

### 2.1. Skenario Demo Khusus: 2 User Input Detail Booking yang Sama Saat Stok Terbatas (Submit di Waktu Bersamaan)

Skenario ini menguji bahwa ketika **stok barang titipan di suatu lokasi rak terbatas**, dan **2 user berbeda menginput detail `(sku, kode_lokasi)` yang sama lalu menekan tombol Submit bersamaan**, sistem **hanya meloloskan salah satu user (HTTP 201)** dan **menolak user kedua (HTTP 409 Conflict)** — tidak pernah meloloskan kedua-duanya (*no overbooking*).

#### Penjelasan Mekanisme di Balik Layar
Saat tombol **`Simpan ke CockroachDB`** ditekan pada menu **`Booking Barang`**:
1. Backend ([backend/oltp_service.py](../backend/oltp_service.py)) membuka transaksi atomik ke CockroachDB dan mengunci lokasi rak (`SELECT kode_lokasi FROM master_lokasi WHERE kode_lokasi = ... FOR UPDATE`).
2. Sistem menghitung **Stok Tersedia** secara *real-time* di dalam transaksi yang terkunci:
   $$\text{Stok Tersedia} = \sum \text{Qty Inbound Aktif pada (SKU, Lokasi)} - \sum \text{Qty Booking Aktif pada (SKU, Lokasi)}$$
3. Jika **User 1** dan **User 2** sama-sama meminta `8 PCS` dari stok `10 PCS` di waktu bersamaan:
   - Request yang lebih dulu memegang kunci transaksi (**User 1**) melihat `Stok Tersedia = 10 PCS` ($8 \le 10$), menyimpan booking, lalu melakukan `COMMIT`. Sisa stok kini menjadi **`2 PCS`**.
   - Request yang berjalan beriringan (**User 2**) tertahan oleh kunci `FOR UPDATE` (atau terkena *Serialization Conflict* CockroachDB). Saat mengecek ulang, ia mendapati `Stok Tersedia = 2 PCS` ($8 > 2$), sehingga transaksi langsung di-`ROLLBACK` dan ditolak dengan pesan error **HTTP 409 Conflict**.

#### Langkah demi Langkah Demo di Antarmuka Frontend (2 Jendela Browser)
1. **Langkah 1 — Buat Stok Terbatas (`10 PCS`) di Menu `Barang Masuk (Inbound)`**:
   - Buka menu **`Barang Masuk (Inbound)`** di sidebar $\rightarrow$ klik **`+ Tambah Transaksi`**.
   - Isi **Data Header**:
     - `No. Dokumen`: `INB-STOK-10`
     - `Tanggal Inbound`: `2026-11-24`
     - `Kode Warehouse`: `WH-MDN-01 — Gudang Hub Medan`
     - `Kode Supplier / Penitip`: `SUP-001`
     - `Status Dokumen`: `DITERIMA`
   - Isi **Detail Item**:
     - `SKU`: `SKU-0040 — Pallet Plastik Heavy Duty`
     - `Kode Lokasi / Rak`: `LOC-MDN-D08 (WH-MDN-01 / ZONA-COLD)` *(gunakan kombinasi SKU & lokasi yang belum dipakai)*
     - `Qty`: **`10`**
     - `Satuan`: `PCS`
     - `Kondisi`: `BAIK`
   - Klik **`Simpan ke CockroachDB`**. Kini rak `LOC-MDN-D08` memiliki stok `SKU-0040` sebanyak **10 PCS**.

2. **Langkah 2 — Siapkan 2 Jendela Browser Berdampingan (User 1 vs User 2)**:
   - Buka `http://localhost:5173` di **Jendela Kiri (User 1)** dan **Jendela Kanan (User 2)**.
   - Di kedua jendela, masuk ke menu **`Booking Barang`** lalu klik **`+ Tambah Transaksi`**.
   - Isi form dengan detail barang & lokasi yang **sama persis**:

     | Field | Jendela Kiri (User 1) | Jendela Kanan (User 2) |
     | :--- | :--- | :--- |
     | **No. Dokumen** | `BKG-USER-01` | `BKG-USER-02` |
     | **Tanggal Booking** | `2026-11-24` | `2026-11-24` |
     | **Kode Warehouse** | `WH-MDN-01` | `WH-MDN-01` |
     | **Kode Customer** | `CUST-001` | `CUST-002` |
     | **Status Booking** | `CONFIRMED` | `CONFIRMED` |
     | **Detail: SKU** | `SKU-0040` | `SKU-0040` |
     | **Detail: Kode Lokasi** | `LOC-MDN-D08` | `LOC-MDN-D08` |
     | **Detail: Qty Booking** | **`8`** | **`8`** |
     | **Detail: Satuan** | `PCS` | `PCS` |

3. **Langkah 3 — Klik `Simpan ke CockroachDB` Secara Bersamaan**:
   - Tekan tombol **`Simpan ke CockroachDB`** pada kedua jendela.
   - **Hasil pada Jendela User 1 (Lolos)**:
     Modal tertutup dan muncul notifikasi hijau:
     > `Transaksi BKG-USER-01 berhasil disimpan ke CockroachDB.`
   - **Hasil pada Jendela User 2 (Ditolak)**:
     Transaksi ditolak oleh backend (`HTTP 409`) dan muncul alert merah di atas halaman:
     > `Kendala Koneksi / Request OLTP: Stok tidak mencukupi untuk SKU SKU-0040 di lokasi LOC-MDN-D08! Stok Tersedia: 2.00 (Total Inbound: 10.00, Sudah Dibooking: 8.00), Permintaan Booking: 8.00.`
   - **Langkah Lanjutan (Opsional)**: Pada Jendela User 2 yang masih terbuka, ubah `Qty Booking` dari `8` menjadi **`2`** (sesuai sisa stok tersedia `2.00`), lalu klik **`Simpan ke CockroachDB`**. Kali ini booking User 2 berhasil tersimpan dan sisa stok menjadi `0`.

4. **Alternatif Demo Milidetik yang Sama via Terminal**:
   Jika penguji ingin melihat bukti 2 thread menembak API pada milidetik yang sama persis (`threading.Barrier(2)`), jalankan dari terminal:
   ```powershell
   python scripts\demo_concurrent_booking.py --cleanup
   ```

---

## 3. Langkah-Langkah Menggunakan Tiap Fitur di Frontend

### Fitur 0 — 5 Halaman Operasional Gudang (Real-Time CockroachDB)
Menu di sidebar bagian **Operasional Gudang**:

1. **`Kapasitas Gudang`** *(halaman awal aplikasi)*:
   - Memantau KPI kapasitas total, terpakai (stok di rak), persentase utilisasi keseluruhan, dan jumlah rak penuh (`≥ 90%`).
   - Filter berdasarkan gudang tertentu, tinjau kartu per gudang (termasuk kapasitas dikontrak & pendapatan sewa bulanan), grafik perbandingan kapasitas vs terpakai vs dikontrak, dan tabel utilisasi seluruh rak dengan badge status (`AMAN`, `HAMPIR PENUH`, `PENUH`, `MELEBIHI KAPASITAS`).
   - Klik **`Export CSV`** di pojok kanan atas untuk mengunduh laporan kapasitas rak (`kapasitas_gudang.csv`).
2. **`Master Produk`**:
   - Ketik di kotak pencarian untuk menyaring SKU, nama produk, atau kategori secara langsung (*debounced search*) dan filter dropdown kategori.
   - Klik **`+ Tambah Produk`** untuk menambah barang titipan baru (SKU dibuat otomatis `SKU-xxxx` bila dikosongkan; **tanpa kolom harga** — fokus pada kategori, satuan standar, dan berat satuan `Kg`).
   - Klik **`Edit`** untuk memperbarui nama, kategori, satuan, berat, atau status; klik jumlah lokasi/stok untuk langsung melompat ke detail posisi stok item tersebut.
3. **`Stok per Item & Lokasi`**:
   - Melihat total masuk, total keluar, stok di rak, total dibooking, berat stok (`Kg`), serta daftar gudang tempat tiap SKU tersimpan.
   - Klik **`Export CSV`** untuk mengunduh laporan stok per item (`stok_per_item.csv`).
   - Klik salah satu baris SKU untuk membuka halaman **Detail Posisi Item**: tabel & grafik stok per gudang, rincian rak (`Zona / Lorong / Rak / Bin`), serta 30 riwayat pergerakan terakhir.
4. **`Kontrak & Biaya Sewa`**:
   - Mengelola kontrak sewa jasa penyimpanan per customer & gudang dengan tarif standar **Rp 30.000.000/bulan** (dapat disesuaikan per kontrak).
   - Klik **`+ Kontrak Baru`**, tentukan tanggal mulai dan akhir kontrak (berdasarkan **durasi bulan** atau **tanggal selesai**), alokasi ruang (`unit`), dan lihat pratinjau total biaya + tanggal berlaku sebelum menyimpan.
   - Klik ikon mata (**Detail**) untuk melihat jadwal tagihan bulanan lengkap (`SUDAH JATUH TEMPO` / `AKAN DATANG`). Klik **`Export CSV`** untuk mengunduh `kontrak_penyimpanan.csv`.
5. **`Pengecekan Barang`**:
   - Menampilkan ringkasan progres pengecekan (total dokumen, sudah dicek, belum dicek, `SESUAI` / `TIDAK SESUAI`) untuk kelima jenis transaksi beserta riwayat pemeriksaan terakhir.
   - Klik tombol **`Cek`** pada baris transaksi mana pun di halaman **Transaksi** untuk menjalankan validasi otomatis + mencatat verifikasi fisik petugas.

---

### Fitur A — Form & Daftar CRUD 5 Transaksi OLTP (CockroachDB)
Menu di sidebar bagian **Transaksi (CockroachDB)**:
- **`Barang Masuk`**
- **`Stock Opname`**
- **`Booking Barang`**
- **`Sorting Truk`**
- **`Pengangkutan`**

**Langkah penggunaan:**
1. **Melihat & Mencari Transaksi**:
   - Pilih salah satu dari 5 menu transaksi di sidebar.
   - Ketik nomor dokumen atau catatan pada kotak **`Cari No. Dokumen / Catatan`**, pilih filter **`Gudang`** bila perlu, lalu klik **`Cari`** (atau **`Refresh`** untuk memuat ulang).
   - Kolom **`Cek Barang`** menampilkan status hasil pemeriksaan fisik terakhir (`SESUAI`, `TIDAK SESUAI`, atau `Belum dicek`).
   - Gunakan tombol **`Sebelumnya`** / **`Berikutnya`** di bawah tabel untuk berpindah halaman.
2. **Menambah Transaksi Baru**:
   - Klik tombol **`+ Tambah Transaksi`** di pojok kanan atas.
   - Isi form **Data Dokumen** (tanggal terisi otomatis hari ini; pilihan lokasi rak otomatis disaring mengikuti gudang yang dipilih; satuan & nama produk terisi otomatis saat SKU dipilih).
   - Isi tabel **Detail Barang**; klik **`+ Tambah Baris`** untuk menambah item atau ikon tempat sampah untuk menghapus baris.
   - Klik **`Cek Barang`** sebelum menyimpan untuk melihat validasi otomatis (duplikat nomor dokumen, format tanggal, referensi master, stok, kapasitas rak, dan berat).
   - *(Opsional untuk uji Data Quality)*: Centang **`Mode input teks bebas (uji data kotor / typo)`** di kanan atas modal agar dropdown berubah menjadi kotak teks bebas, lalu coba masukkan tanggal berformat `24/11/2026`, status typo `teriam`, qty `-5` atau `10 pcs`, atau kode fiktif `SKU-9999`.
   - Klik **`Simpan ke CockroachDB`**.
3. **Mengecek Fisik Barang (`Cek`)**:
   - Klik tombol hijau **`Cek`** pada baris transaksi untuk membuka modal pengecekan otomatis + form verifikasi fisik petugas (`Qty Dihitung`, centang `Sesuai?`, nama petugas, dan catatan), lalu klik **`Tandai SESUAI`** atau **`Tandai TIDAK SESUAI`**.
4. **Mengubah (Update) Transaksi**:
   - Pada baris yang diinginkan di tabel daftar, klik **`Edit`**. Form terbuka dengan dropdown terstruktur (opsi nilai tidak terdaftar tetap terjaga bila mengedit data kotor, dan mode teks bebas tetap bisa diaktifkan).
   - Ubah nilai header atau detail item, lalu klik **`Simpan ke CockroachDB`**. Nilai `updated_at` di CockroachDB akan diperbarui agar ikut tertarik pada proses ETL incremental berikutnya.
5. **Menghapus (Soft Delete) Transaksi**:
   - Klik tombol merah ikon tempat sampah pada baris transaksi lalu konfirmasi dialog.
   - Baris ditandai `is_deleted = true` di CockroachDB sehingga akan otomatis dihapus dari layer `clean` dan tabel `fact_*` DW saat ETL dijalankan kembali.

---

### Fitur B — Halaman "Spam & Orang Rese" & Simulasi Perubahan Master
Menu: **`Spam & Orang Rese`**

**1. Menyuntikkan Data Kotor ("Orang Rese"):**
1. Pada panel kiri (**Generator "Orang Rese"**), pilih **`Target Transaksi`** (`Semua 5 Transaksi` atau pilih salah satu transaksi).
2. Isi **`Jumlah Header / Jenis`** (misalnya `20`).
3. Geser slider **`Rasio Data Kotor (%)`** (misalnya `50%` atau `75%`).
4. Klik tombol **`Jalankan Spam & Orang Rese`**.
5. Tunggu notifikasi hijau muncul; di bawah tombol akan tampil ringkasan JSON jumlah header/detail yang masuk ke CockroachDB beserta rincian 8 jenis data kotor (`FORMAT_TANGGAL_BERAGAM`, `QTY_TIDAK_VALID`, `SPASI_CASING_ACAK`, `TYPO_NAMA_STATUS`, `KOLOM_WAJIB_KOSONG`, `DUPLICATE_DOCUMENT`, `SATUAN_TIDAK_KONSISTEN`, `KODE_MASTER_TIDAK_ADA`).

**2. Mensimulasikan Perubahan Master Data & Transaksi Baru (Demo SCD):**
1. Pada panel kanan (**Simulasi Perubahan Master & Transaksi Baru**), klik tombol **`Simulasikan Perubahan Master + Transaksi Baru`**.
2. Proses ini mengubah berat satuan/kategori beberapa produk (`master_produk` -> SCD Tipe 6), alamat supplier, tier customer, mutasi karyawan, kapasitas lokasi (`SCD Tipe 2`), melakukan soft-delete 1 transaksi inbound, dan menambah 5 transaksi baru per jenis ke CockroachDB.
3. Setelah berhasil, lanjutkan ke menu **`Kontrol ETL & Watermark`** dan klik **`Jalankan ETL Incremental`**.

---

### Fitur C — Halaman Kontrol Pipeline ETL & Watermark
Menu: **`Kontrol ETL & Watermark`**

**Langkah penggunaan:**
1. **Menjalankan ETL Incremental**:
   - Klik **`Jalankan ETL Incremental`** di kanan atas.
   - Panel notifikasi hijau akan menampilkan `batch_id`, jumlah baris **`Extracted`**, **`Clean Detail`**, **`Reject`**, dan **`Fact DW`**.
2. **Menguji Idempotensi (Jalankan 2x Berturut-turut)**:
   - Tanpa mengubah data di OLTP, klik **`Jalankan ETL Incremental`** sekali lagi.
   - Pastikan hasil pada batch terbaru menunjukkan `Extracted = 0`, `Cleaned = 0`, `Rejected = 0`, `Fact DW = 0` dan total baris tidak bertambah (tidak ada duplikat).
3. **Memproses Ulang Lake -> DW (Opsional)**:
   - Klik **`Re-Process Lake -> DW`** jika Anda ingin memaksa pembersihan ulang dari `raw` ke `clean` dan muat ulang ke DW walaupun tidak ada baris baru ditarik dari OLTP.
4. **Memantau Rekonsiliasi, Watermark, dan Log**:
   - Periksa 4 kartu KPI di atas: **`Raw Detail Aktif (Lake)`**, **`Clean Detail (Lake)`**, **`DQ Rejects`**, dan **`Total Fact di DW`** beserta indikator **`Rekonsiliasi Cocok 100%`** (`Total Fact DW == Clean Lake` dan `Raw Aktif - Fact DW == DQ Rejects`).
   - Gulir ke tabel **`Hitungan Baris Raw / Clean / Reject per Tabel`** untuk melihat perbandingan per tabel master & transaksi.
   - Gulir ke **`Watermark Incremental (meta.etl_watermark)`** untuk melihat `Last Updated At` dan batch terakhir setiap tabel sumber.
   - Gulir ke **`Riwayat Eksekusi ETL (meta.etl_log)`** untuk memantau status (`SUCCESS` / `FAILED`) seluruh eksekusi batch.

---

### Fitur D — Halaman Data Quality (Lake)
Menu: **`Data Quality (Lake)`**

**Langkah penggunaan:**
1. Buka menu **`Data Quality (Lake)`** (klik **`Refresh`** bila baru selesai menjalankan ETL).
2. Amati 4 kartu KPI teratas:
   - **`Total Baris Kotor Ditemukan`** (gabungan baris yang berhasil diperbaiki + baris yang ditolak)
   - **`Baris Diperbaiki (Masuk Clean)`** beserta jumlah atribut yang dinormalisasi
   - **`Baris Ditolak (dq_rejects)`**
   - **`Aturan Mapping Typo Aktif`**
3. Amati 2 grafik batang:
   - **`Distribusi Penolakan (dq_rejects) per Rule`**
   - **`Distribusi Perbaikan (Clean Layer) per Rule`**
4. Telusuri rincian melalui 4 tab tabel di bagian bawah:
   - **`Baris Ditolak (dq_rejects)`**: gunakan dropdown **`Filter Tabel Sumber`** dan **`Filter Rule Penolakan`** untuk memeriksa nomor dokumen, alasan penolakan, dan `Raw Payload` JSON baris yang gagal masuk DW.
   - **`Log Perbaikan Atribut (dq_dirty_events)`**: melihat contoh konkret nilai kotor vs nilai bersih (misal `"24/11/2026"` -> `"2026-11-24"`, `"teriam"` -> `"DITERIMA"`, `"buah"` -> `"PCS"`).
   - **`Audit Aturan DQ (dq_log)`**: melihat daftar seluruh aturan DQ yang dieksekusi per batch beserta jumlah baris terdampak.
   - **`Tabel Mapping Typo (dq_typo_mapping)`**: melihat kamus mapping typo status, satuan, kondisi barang, QC, dan prioritas.

---

### Fitur E — Halaman Overview Data Warehouse & Riwayat SCD
Menu: **`Overview DW & SCD`**

**Langkah penggunaan:**
1. Lihat **7 kartu** jumlah baris **`Fact Inbound`**, **`Fact Stock Opname`**, **`Fact Booking`**, **`Fact Sorting`**, **`Fact Shipment`**, **`Fact Kontrak Sewa`**, dan **`Fact Pemeriksaan`**. Klik salah satu kartu untuk langsung melompat ke halaman Report DW tersebut.
2. Pada tabel **`Riwayat SCD Tipe 6 — dim_product (Hybrid Type 1 + 2 + 3)`**, periksa barang titipan yang memiliki lebih dari 1 versi setelah simulasi perubahan berat satuan/kategori:
   - Kolom **`Current Berat Kg (T1)`** menampilkan berat satuan terbaru pada **semua** versi SKU tersebut.
   - Kolom **`Historical Berat Kg (T2)`** menyimpan berat satuan yang berlaku pada rentang `Effective From` s.d. `Effective To`.
   - Kolom **`Previous Berat Kg (T3)`** menyimpan berat satuan tepat sebelum perubahan terjadi.
   - Badge **`AKTIF`** vs **`HISTORIS`** menunjukkan status `is_current`.
3. Pada panel **`Entitas Multi-Versi SCD Tipe 2`**, periksa daftar kode `dim_supplier`, `dim_customer`, `dim_location`, dan `dim_employee` yang sudah memiliki >1 versi historis.

---

### Fitur F — 7 Halaman Report Data Warehouse & Export CSV
Menu di sidebar bagian **Report Data Warehouse**:
- **`Report Inbound`**
- **`Report Stock Opname`**
- **`Report Booking`**
- **`Report Sorting`**
- **`Report Shipment`**
- **`Report Kontrak Sewa`** *(dari `dw.fact_contract`)*
- **`Report Pengecekan`** *(dari `dw.fact_inspection`)*

*(Seluruh data di halaman ini dibaca **hanya dari DuckDB Data Warehouse Star Schema**).*

**Langkah penggunaan:**
1. Pilih salah satu dari 7 halaman report di sidebar.
2. Atur filter sesuai kebutuhan pada panel filter:
   - **`Tanggal Mulai`** dan **`Tanggal Selesai`**
   - **`Warehouse`**
   - **`Produk (SKU)`** *(tampil pada 5 report transaksi barang)*
   - **`Pencarian`** *(No. Dokumen / Produk / Customer / Petugas sesuai jenis report)*
3. Klik **`Terapkan`** untuk memperbarui KPI, grafik, dan tabel (atau klik **`Reset`** untuk menghapus semua filter).
4. Analisis hasil laporan melalui:
   - **4 Kartu KPI**: Total Dokumen, Total Baris Fact, Total Qty/Ruang/Item, dan Total Berat/Nilai Kontrak/Pemeriksaan Sesuai.
   - **3 Grafik**: **`Tren Bulanan`**, **`Distribusi per Warehouse`**, dan **`Top 8 Produk / Customer / Jenis Transaksi`**.
   - **Tabel Detail Star Schema DW**: menelusuri detail transaksi hasil as-of join dimensi (termasuk kolom historis vs terkini pada produk SCD6). Gunakan **`Sebelumnya`** / **`Berikutnya`** untuk navigasi halaman (maks. 25 baris/halaman).
5. Klik tombol **`Export CSV`** di pojok kanan atas untuk mengunduh seluruh hasil report sesuai filter aktif ke file `report_<jenis_report>.csv`.

---

## 4. Troubleshooting Singkat di Frontend

| Gejala di Frontend | Penyebab Umum | Solusi |
| :--- | :--- | :--- |
| Badge sidebar **`CockroachDB offline`** atau alert koneksi `503` | CockroachDB belum aktif atau `.env` belum terisi | Pastikan node CockroachDB berjalan, isi `.env` dari `.env.example`, lalu restart `uvicorn`. |
| Halaman Report DW menampilkan `0` baris | ETL belum pernah dijalankan ke DW | Buka **`Kontrol ETL & Watermark`** dan klik **`Jalankan ETL Incremental`**. |
| Error koneksi API / halaman kosong | Backend FastAPI belum berjalan di port `8000` | Jalankan `uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload`. |
| Daftar dropdown master kosong saat klik **`+ Tambah Transaksi`** | Tabel OLTP belum diinisialisasi atau belum di-seed | Jalankan `python scripts/seed_oltp.py --reset` atau klik **`Uji & Init Skema OLTP`** di **`Kontrol ETL & Watermark`**. |
