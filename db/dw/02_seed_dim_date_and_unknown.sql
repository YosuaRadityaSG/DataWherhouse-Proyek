-- =============================================================================
-- SEED DIM_DATE (2015-01-01 s.d. 2030-12-31) DAN UNKNOWN MEMBER (-1)
-- =============================================================================

-- Unknown Date (-1)
INSERT OR IGNORE INTO dw.dim_date VALUES (
    -1, DATE '1900-01-01', 1, 'Tidak Diketahui', 1, 1, 1, 1, 'Tidak Diketahui', 1, 1900, FALSE
);

-- Generate kalender 2015-01-01 sampai 2030-12-31
INSERT OR IGNORE INTO dw.dim_date
SELECT
    CAST(strftime(d, '%Y%m%d') AS INTEGER) AS date_sk,
    CAST(d AS DATE) AS full_date,
    EXTRACT(ISODOW FROM d)::INTEGER AS day_of_week,
    CASE EXTRACT(ISODOW FROM d)::INTEGER
        WHEN 1 THEN 'Senin'
        WHEN 2 THEN 'Selasa'
        WHEN 3 THEN 'Rabu'
        WHEN 4 THEN 'Kamis'
        WHEN 5 THEN 'Jumat'
        WHEN 6 THEN 'Sabtu'
        WHEN 7 THEN 'Minggu'
    END AS day_name_id,
    EXTRACT(DAY FROM d)::INTEGER AS day_of_month,
    EXTRACT(DOY FROM d)::INTEGER AS day_of_year,
    EXTRACT(WEEK FROM d)::INTEGER AS week_of_year,
    EXTRACT(MONTH FROM d)::INTEGER AS month_num,
    CASE EXTRACT(MONTH FROM d)::INTEGER
        WHEN 1 THEN 'Januari'
        WHEN 2 THEN 'Februari'
        WHEN 3 THEN 'Maret'
        WHEN 4 THEN 'April'
        WHEN 5 THEN 'Mei'
        WHEN 6 THEN 'Juni'
        WHEN 7 THEN 'Juli'
        WHEN 8 THEN 'Agustus'
        WHEN 9 THEN 'September'
        WHEN 10 THEN 'Oktober'
        WHEN 11 THEN 'November'
        WHEN 12 THEN 'Desember'
    END AS month_name_id,
    EXTRACT(QUARTER FROM d)::INTEGER AS quarter,
    EXTRACT(YEAR FROM d)::INTEGER AS year,
    (EXTRACT(ISODOW FROM d)::INTEGER IN (6, 7)) AS is_weekend
FROM generate_series(DATE '2015-01-01', DATE '2030-12-31', INTERVAL '1 day') AS t(d);

-- Unknown Member (-1) pada seluruh tabel dimensi
INSERT OR IGNORE INTO dw.dim_warehouse VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Gudang Tidak Diketahui', 'Tidak Diketahui', '-', 0, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_location VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'UNKNOWN', 'Gudang Tidak Diketahui', 'UNK', '-', '-', '-', 0, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_product VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Produk Tidak Diketahui', 'PCS', 0.000,
    'UNKNOWN', 'Tidak Diketahui', 0.000,
    'UNKNOWN', 'Tidak Diketahui', 0.000,
    NULL, NULL, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_supplier VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Supplier Tidak Diketahui', '-', 'Tidak Diketahui', NULL, NULL, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_customer VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Customer Tidak Diketahui', 'UNKNOWN', '-', 'Tidak Diketahui', NULL,
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_employee VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Karyawan Tidak Diketahui', 'Tidak Diketahui', 'Tidak Diketahui', 'UNKNOWN', 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_vehicle VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'UNKNOWN', 'Tidak Diketahui', 0.00, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);

INSERT OR IGNORE INTO dw.dim_driver VALUES (
    -1, 'UNKNOWN', 'UNKNOWN', 'Driver Tidak Diketahui', '-', NULL, 'UNKNOWN',
    TIMESTAMPTZ '1900-01-01 00:00:00+00', TIMESTAMPTZ '9999-12-30 23:59:59+00', TRUE, 1, 'UNKNOWN'
);
