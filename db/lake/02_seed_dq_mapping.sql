-- =============================================================================
-- SEED TABEL MAPPING TYPO & STANDARDISASI DATA QUALITY (meta.dq_typo_mapping)
-- =============================================================================

INSERT OR REPLACE INTO meta.dq_typo_mapping (mapping_id, domain, dirty_value, clean_value, is_active) VALUES
-- Satuan tidak konsisten -> standar (PCS, BOX, KG, LITER, PALLET, GRAM)
(1,  'SATUAN', 'pcs', 'PCS', TRUE),
(2,  'SATUAN', 'pc', 'PCS', TRUE),
(3,  'SATUAN', 'buah', 'PCS', TRUE),
(4,  'SATUAN', 'bh', 'PCS', TRUE),
(5,  'SATUAN', 'biji', 'PCS', TRUE),
(6,  'SATUAN', 'unit', 'PCS', TRUE),
(7,  'SATUAN', 'unt', 'PCS', TRUE),
(8,  'SATUAN', 'dus', 'BOX', TRUE),
(9,  'SATUAN', 'karton', 'BOX', TRUE),
(10, 'SATUAN', 'ktn', 'BOX', TRUE),
(11, 'SATUAN', 'box', 'BOX', TRUE),
(12, 'SATUAN', 'kotak', 'BOX', TRUE),
(13, 'SATUAN', 'kilogram', 'KG', TRUE),
(14, 'SATUAN', 'kilo', 'KG', TRUE),
(15, 'SATUAN', 'kg', 'KG', TRUE),
(16, 'SATUAN', 'gram', 'GRAM', TRUE),
(17, 'SATUAN', 'gr', 'GRAM', TRUE),
(18, 'SATUAN', 'grm', 'GRAM', TRUE),
(19, 'SATUAN', 'liter', 'LITER', TRUE),
(20, 'SATUAN', 'ltr', 'LITER', TRUE),
(21, 'SATUAN', 'pallet', 'PALLET', TRUE),
(22, 'SATUAN', 'palet', 'PALLET', TRUE),
(23, 'SATUAN', 'plt', 'PALLET', TRUE),

-- Status Inbound (DITERIMA, SELESAI, DRAFT, BATAL)
(30, 'STATUS_INBOUND', 'terima', 'DITERIMA', TRUE),
(31, 'STATUS_INBOUND', 'teriam', 'DITERIMA', TRUE),
(32, 'STATUS_INBOUND', 'diteriam', 'DITERIMA', TRUE),
(33, 'STATUS_INBOUND', 'ditrima', 'DITERIMA', TRUE),
(34, 'STATUS_INBOUND', 'selesia', 'SELESAI', TRUE),
(35, 'STATUS_INBOUND', 'slsai', 'SELESAI', TRUE),
(36, 'STATUS_INBOUND', 'selsai', 'SELESAI', TRUE),
(37, 'STATUS_INBOUND', 'complet', 'SELESAI', TRUE),
(38, 'STATUS_INBOUND', 'drft', 'DRAFT', TRUE),
(39, 'STATUS_INBOUND', 'btal', 'BATAL', TRUE),

-- Status Stock Opname (TERVERIFIKASI, SELESAI, PROSES)
(50, 'STATUS_OPNAME', 'terverfikasi', 'TERVERIFIKASI', TRUE),
(51, 'STATUS_OPNAME', 'verifikasi', 'TERVERIFIKASI', TRUE),
(52, 'STATUS_OPNAME', 'verif', 'TERVERIFIKASI', TRUE),
(53, 'STATUS_OPNAME', 'selesia', 'SELESAI', TRUE),
(54, 'STATUS_OPNAME', 'slsai', 'SELESAI', TRUE),
(55, 'STATUS_OPNAME', 'prosess', 'PROSES', TRUE),
(56, 'STATUS_OPNAME', 'proes', 'PROSES', TRUE),

-- Status Booking (CONFIRMED, PENDING, RELEASED, CANCELLED)
(70, 'STATUS_BOOKING', 'konfirm', 'CONFIRMED', TRUE),
(71, 'STATUS_BOOKING', 'confrmed', 'CONFIRMED', TRUE),
(72, 'STATUS_BOOKING', 'comfirmed', 'CONFIRMED', TRUE),
(73, 'STATUS_BOOKING', 'pnding', 'PENDING', TRUE),
(74, 'STATUS_BOOKING', 'pendng', 'PENDING', TRUE),
(75, 'STATUS_BOOKING', 'relesed', 'RELEASED', TRUE),
(76, 'STATUS_BOOKING', 'releas', 'RELEASED', TRUE),
(77, 'STATUS_BOOKING', 'cancled', 'CANCELLED', TRUE),
(78, 'STATUS_BOOKING', 'batal', 'CANCELLED', TRUE),

-- Status Sorting (SIAP_MUAT, PROSES_SORTING, SELESAI)
(90, 'STATUS_SORTING', 'siap muat', 'SIAP_MUAT', TRUE),
(91, 'STATUS_SORTING', 'siap_mut', 'SIAP_MUAT', TRUE),
(92, 'STATUS_SORTING', 'sap_muat', 'SIAP_MUAT', TRUE),
(93, 'STATUS_SORTING', 'proses sorting', 'PROSES_SORTING', TRUE),
(94, 'STATUS_SORTING', 'pross_sorting', 'PROSES_SORTING', TRUE),
(95, 'STATUS_SORTING', 'selesia', 'SELESAI', TRUE),
(96, 'STATUS_SORTING', 'slsai', 'SELESAI', TRUE),

-- Status Shipment (DIKIRIM, DALAM_PERJALANAN, TERKIRIM, BATAL)
(110, 'STATUS_SHIPMENT', 'dikirm', 'DIKIRIM', TRUE),
(111, 'STATUS_SHIPMENT', 'dikriim', 'DIKIRIM', TRUE),
(112, 'STATUS_SHIPMENT', 'dalam perjalanan', 'DALAM_PERJALANAN', TRUE),
(113, 'STATUS_SHIPMENT', 'dlm_perjalanan', 'DALAM_PERJALANAN', TRUE),
(114, 'STATUS_SHIPMENT', 'terkirm', 'TERKIRIM', TRUE),
(115, 'STATUS_SHIPMENT', 'terkiirm', 'TERKIRIM', TRUE),
(116, 'STATUS_SHIPMENT', 'sampai', 'TERKIRIM', TRUE),
(117, 'STATUS_SHIPMENT', 'btal', 'BATAL', TRUE),

-- Kondisi barang / QC / Prioritas
(130, 'KONDISI', 'baik', 'BAIK', TRUE),
(131, 'KONDISI', 'bagus', 'BAIK', TRUE),
(132, 'KONDISI', 'bk', 'BAIK', TRUE),
(133, 'KONDISI', 'rusak ringan', 'RUSAK_RINGAN', TRUE),
(134, 'KONDISI', 'rsk_ringan', 'RUSAK_RINGAN', TRUE),
(140, 'QC', 'lols', 'LOLOS', TRUE),
(141, 'QC', 'pass', 'LOLOS', TRUE),
(142, 'QC', 'hld', 'HOLD', TRUE),
(143, 'PRIORITAS', 'urgen', 'URGENT', TRUE),
(144, 'PRIORITAS', 'norml', 'NORMAL', TRUE),

-- Angka teks sederhana -> numerik (jika masih dapat dipulihkan, atau untuk mapping)
(160, 'ANGKA_TEKS', 'satu', '1', TRUE),
(161, 'ANGKA_TEKS', 'dua', '2', TRUE),
(162, 'ANGKA_TEKS', 'tiga', '3', TRUE),
(163, 'ANGKA_TEKS', 'empat', '4', TRUE),
(164, 'ANGKA_TEKS', 'enam', '6', TRUE),
(165, 'ANGKA_TEKS', 'tujuh', '7', TRUE),
(166, 'ANGKA_TEKS', 'delapan', '8', TRUE),
(167, 'ANGKA_TEKS', 'sembilan', '9', TRUE),
(168, 'ANGKA_TEKS', 'sepuluh', '10', TRUE);
