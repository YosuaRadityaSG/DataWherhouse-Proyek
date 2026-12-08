export const TRX_META = {
  inbound: {
    key: 'inbound',
    label: 'Barang Masuk (Inbound)',
    shortLabel: 'Inbound',
    dateCol: 'tanggal_inbound',
    whCol: 'kode_warehouse',
    statusCol: 'status_dokumen',
    qtyCol: 'qty',
    metricLabel: 'Total Berat Inbound (Kg)',
    isCurrency: false,
    headerFields: [
      { name: 'no_dokumen', label: 'No. Dokumen', placeholder: 'INB-202611-00001' },
      { name: 'tanggal_inbound', label: 'Tanggal Inbound', placeholder: '2026-11-24 atau 24/11/2026' },
      { name: 'kode_warehouse', label: 'Kode Warehouse', type: 'warehouse' },
      { name: 'kode_supplier', label: 'Kode Supplier / Penitip', type: 'supplier' },
      { name: 'nama_supplier_input', label: 'Nama Supplier (Input Operator)', placeholder: 'PT Sumber Makmur' },
      { name: 'kode_karyawan_penerima', label: 'Kode Karyawan Penerima', type: 'employee' },
      { name: 'no_surat_jalan', label: 'No. Surat Jalan', placeholder: 'SJ-261124-001' },
      { name: 'no_plat_pengirim', label: 'No. Plat Pengirim', placeholder: 'B 9102 UX' },
      { name: 'status_dokumen', label: 'Status Dokumen', placeholder: 'DITERIMA / SELESAI' },
      { name: 'catatan', label: 'Catatan', placeholder: 'Catatan penerimaan titipan' },
    ],
    detailFields: [
      { name: 'sku', label: 'SKU', type: 'product' },
      { name: 'nama_produk_input', label: 'Nama Produk (Input)', placeholder: 'Scanner Barcode' },
      { name: 'kode_lokasi', label: 'Kode Lokasi / Rak', type: 'location' },
      { name: 'qty', label: 'Qty', placeholder: '20' },
      { name: 'satuan', label: 'Satuan', placeholder: 'PCS / BOX / KG' },
      { name: 'kondisi_barang', label: 'Kondisi', placeholder: 'BAIK / RUSAK_RINGAN' },
    ],
  },
  booking: {
    key: 'booking',
    label: 'Booking Barang',
    shortLabel: 'Booking',
    dateCol: 'tanggal_booking',
    whCol: 'kode_warehouse',
    statusCol: 'status_booking',
    qtyCol: 'qty_booking',
    metricLabel: 'Total Berat Booking (Kg)',
    isCurrency: false,
    headerFields: [
      { name: 'no_dokumen', label: 'No. Dokumen', placeholder: 'BKG-202611-00001' },
      { name: 'tanggal_booking', label: 'Tanggal Booking', placeholder: '2026-11-24' },
      { name: 'tanggal_expired_booking', label: 'Tanggal Expired', placeholder: '2026-11-30' },
      { name: 'kode_warehouse', label: 'Kode Warehouse', type: 'warehouse' },
      { name: 'kode_customer', label: 'Kode Customer', type: 'customer' },
      { name: 'nama_customer_input', label: 'Nama Customer (Input)', placeholder: 'PT Maju Jaya' },
      { name: 'kode_karyawan_admin', label: 'Kode Admin', type: 'employee' },
      { name: 'status_booking', label: 'Status Booking', placeholder: 'CONFIRMED / PENDING' },
      { name: 'prioritas', label: 'Prioritas', placeholder: 'NORMAL / URGENT' },
      { name: 'catatan', label: 'Catatan', placeholder: 'Booking stok titipan' },
    ],
    detailFields: [
      { name: 'sku', label: 'SKU', type: 'product' },
      { name: 'kode_lokasi', label: 'Kode Lokasi', type: 'location' },
      { name: 'qty_booking', label: 'Qty Booking', placeholder: '15' },
      { name: 'satuan', label: 'Satuan', placeholder: 'PCS' },
    ],
  },
  shipment: {
    key: 'shipment',
    label: 'Pengangkutan (Shipment)',
    shortLabel: 'Shipment',
    dateCol: 'tanggal_berangkat',
    whCol: 'kode_warehouse_asal',
    statusCol: 'status_shipment',
    qtyCol: 'qty_kirim',
    metricLabel: 'Total Berat Dikirim (Kg)',
    isCurrency: false,
    headerFields: [
      { name: 'no_dokumen', label: 'No. Dokumen', placeholder: 'SHP-202611-00001' },
      { name: 'tanggal_berangkat', label: 'Tanggal Berangkat', placeholder: '2026-11-24' },
      { name: 'tanggal_tiba_estimasi', label: 'Estimasi Tiba', placeholder: '2026-11-26' },
      { name: 'kode_warehouse_asal', label: 'Warehouse Asal', type: 'warehouse' },
      { name: 'kode_customer', label: 'Kode Customer', type: 'customer' },
      { name: 'nama_customer_input', label: 'Nama Customer (Input)', placeholder: 'PT Pelanggan Utama' },
      { name: 'kode_kendaraan', label: 'Kode Truk', type: 'vehicle' },
      { name: 'no_plat_input', label: 'No. Plat Truk', placeholder: 'B 9102 UX' },
      { name: 'kode_driver', label: 'Kode Driver', type: 'driver' },
      { name: 'nama_driver_input', label: 'Nama Driver (Input)', placeholder: 'Agus Setiawan' },
      { name: 'kode_karyawan_dispatcher', label: 'Kode Dispatcher', type: 'employee' },
      { name: 'status_shipment', label: 'Status Shipment', placeholder: 'DIKIRIM / TERKIRIM' },
      { name: 'ongkos_kirim', label: 'Ongkos Kirim (Rp)', placeholder: '1250000' },
      { name: 'catatan', label: 'Catatan', placeholder: 'Pengiriman reguler' },
    ],
    detailFields: [
      { name: 'sku', label: 'SKU', type: 'product' },
      { name: 'kode_lokasi_asal', label: 'Lokasi Asal', type: 'location' },
      { name: 'qty_kirim', label: 'Qty Kirim', placeholder: '20' },
      { name: 'satuan', label: 'Satuan', placeholder: 'PCS' },
      { name: 'berat_kg', label: 'Berat (Kg)', placeholder: '32.5' },
    ],
  },
}

export const TRX_LIST = Object.values(TRX_META)

export const REPORT_META = {
  ...TRX_META,
  contract: {
    key: 'contract',
    label: 'Kontrak Jasa Penyimpanan',
    shortLabel: 'Kontrak Sewa',
    hasProduct: false,
    qtyLabel: 'Total Ruang Dikontrak (Unit)',
    metricLabel: 'Total Nilai Kontrak',
    isCurrency: true,
    topChartTitle: 'Top 8 Customer Berdasarkan Nilai Kontrak Sewa',
    searchPlaceholder: 'No. kontrak / nama customer...',
  },
  inspection: {
    key: 'inspection',
    label: 'Pemeriksaan Barang',
    shortLabel: 'Pengecekan',
    hasProduct: false,
    qtyLabel: 'Total Item Diperiksa',
    metricLabel: 'Pemeriksaan Sesuai',
    metricUnit: 'dok',
    isCurrency: false,
    topChartTitle: 'Ringkasan Pemeriksaan per Jenis Transaksi',
    searchPlaceholder: 'No. dokumen / petugas pemeriksa...',
  },
}

export function formatNumber(val) {
  if (val === null || val === undefined || val === '') return '-'
  const num = Number(val)
  if (Number.isNaN(num)) return String(val)
  return new Intl.NumberFormat('id-ID', { maximumFractionDigits: 2 }).format(num)
}

export function formatCurrency(val) {
  if (val === null || val === undefined || val === '') return '-'
  const num = Number(val)
  if (Number.isNaN(num)) return String(val)
  return new Intl.NumberFormat('id-ID', {
    style: 'currency',
    currency: 'IDR',
    maximumFractionDigits: 0,
  }).format(num)
}
