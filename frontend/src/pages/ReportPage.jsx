import React, { useEffect, useState } from 'react'
import { Download, Search, RotateCcw, Table2 } from 'lucide-react'
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid,
} from 'recharts'
import { api } from '../api'
import { REPORT_META, TRX_META, formatCurrency, formatNumber } from '../trxConfig'
import { Alert, Kpi, EmptyRow } from '../ui'

const HIDDEN_COLS = new Set(['source_detail_pk', 'source_contract_pk', 'source_inspection_pk'])

export default function ReportPage({ trxType, onNavigate }) {
  const meta = REPORT_META[trxType] || TRX_META[trxType]
  const hasProduct = meta?.hasProduct !== false
  const [filtersMeta, setFiltersMeta] = useState({ warehouses: [], products: [] })
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [kodeWarehouse, setKodeWarehouse] = useState('')
  const [sku, setSku] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const limit = 25

  const loadFilters = async () => {
    try {
      const f = await api.getReportFilters()
      setFiltersMeta(f)
    } catch {
      // Abaikan jika DW belum terisi
    }
  }

  const loadReport = async (pageIdx = page, custom = {}) => {
    setLoading(true)
    setError('')
    try {
      const params = {
        start_date: custom.startDate !== undefined ? custom.startDate : startDate,
        end_date: custom.endDate !== undefined ? custom.endDate : endDate,
        kode_warehouse: custom.kodeWarehouse !== undefined ? custom.kodeWarehouse : kodeWarehouse,
        sku: hasProduct ? (custom.sku !== undefined ? custom.sku : sku) : '',
        search: custom.search !== undefined ? custom.search : search,
        limit,
        offset: pageIdx * limit,
      }
      const res = await api.getReport(trxType, params)
      setReport(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadFilters()
  }, [])

  useEffect(() => {
    setPage(0)
    if (!hasProduct) setSku('')
    loadReport(0, !hasProduct ? { sku: '' } : {})
  }, [trxType])

  const handleReset = () => {
    setStartDate('')
    setEndDate('')
    setKodeWarehouse('')
    setSku('')
    setSearch('')
    setPage(0)
    loadReport(0, { startDate: '', endDate: '', kodeWarehouse: '', sku: '', search: '' })
  }

  const csvUrl = api.exportReportCsvUrl(trxType, {
    start_date: startDate,
    end_date: endDate,
    kode_warehouse: kodeWarehouse,
    sku: hasProduct ? sku : '',
    search,
  })

  const kpi = report?.kpi || { total_dokumen: 0, total_item: 0, total_qty: 0, total_nilai: 0 }
  const cols = (report?.columns || []).filter((c) => !HIDDEN_COLS.has(c))
  const fullTrend = report?.trend_series || []
  const trendLimited = !startDate && !endDate && fullTrend.length > 24
  const trend = trendLimited ? fullTrend.slice(-24) : fullTrend

  const isContract = trxType === 'contract'
  const chartKey = isContract ? 'total_nilai' : 'total_qty'
  const chartLabel = isContract ? 'Nilai Kontrak' : (meta.qtyLabel || 'Total Qty')
  const fmtChartVal = (v) => (isContract ? formatCurrency(v) : formatNumber(v))
  const metricUnit = meta.metricUnit ?? 'Kg'

  const formatCell = (col, val) => {
    if (col.includes('ongkos') || col.includes('tarif') || col.includes('nilai')) return formatCurrency(val)
    if (
      col.includes('qty') ||
      col.includes('berat') ||
      col.includes('kapasitas') ||
      col.includes('durasi') ||
      col.includes('jumlah_item')
    ) {
      return formatNumber(val)
    }
    return String(val ?? '-')
  }

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Report DW: {meta.label}</h2>
          <p>Sumber data: <strong>DuckDB Data Warehouse (Star Schema)</strong> — tidak menyentuh OLTP</p>
        </div>
        <div className="topbar-actions">
          {onNavigate && (
            <button
              className="btn"
              onClick={() => onNavigate(`fact_tables/fact_${trxType}`)}
            >
              <Table2 size={15} /> Lihat Fact Table
            </button>
          )}
          <a className="btn btn-primary" href={csvUrl} download={`report_${trxType}.csv`}>
            <Download size={16} /> Export CSV
          </a>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>

      <div className="panel">
        <div className="filters-row">
          <div className="field">
            <label>Tanggal Mulai</label>
            <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} />
          </div>
          <div className="field">
            <label>Tanggal Selesai</label>
            <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} />
          </div>
          <div className="field">
            <label>Warehouse</label>
            <select value={kodeWarehouse} onChange={(e) => setKodeWarehouse(e.target.value)}>
              <option value="">Semua Warehouse</option>
              {filtersMeta.warehouses.map((w) => (
                <option key={w.kode_warehouse} value={w.kode_warehouse}>
                  {w.kode_warehouse} — {w.kota}
                </option>
              ))}
            </select>
          </div>
          {hasProduct && (
            <div className="field" style={{ minWidth: 210 }}>
              <label>Produk (SKU)</label>
              <select value={sku} onChange={(e) => setSku(e.target.value)}>
                <option value="">Semua Produk</option>
                {filtersMeta.products.map((p) => (
                  <option key={p.sku} value={p.sku}>
                    {p.sku} — {p.nama_produk}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="field grow">
            <label>Pencarian</label>
            <input
              type="text"
              value={search}
              placeholder={meta.searchPlaceholder || 'Cari No. Dokumen / Produk...'}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <button className="btn btn-primary" onClick={() => { setPage(0); loadReport(0) }} disabled={loading}>
            <Search size={15} /> Terapkan
          </button>
          <button className="btn" onClick={handleReset} disabled={loading}>
            <RotateCcw size={15} /> Reset
          </button>
        </div>
      </div>

      <div className="card-grid">
        <Kpi label="Total Dokumen" value={formatNumber(kpi.total_dokumen)} />
        <Kpi label="Total Baris Fact" value={formatNumber(kpi.total_item)} />
        <Kpi label={meta.qtyLabel || 'Total Qty'} value={formatNumber(kpi.total_qty)} />
        <Kpi
          label={meta.metricLabel}
          value={meta.isCurrency ? formatCurrency(kpi.total_nilai) : `${formatNumber(kpi.total_nilai)} ${metricUnit}`}
          small={meta.isCurrency}
        />
      </div>

      <div className="chart-grid">
        <div className="panel">
          <div className="panel-header">
            <h3>Tren Bulanan ({meta.shortLabel})</h3>
            {trendLimited && <span className="muted">24 bulan terakhir · isi filter tanggal untuk periode lain</span>}
          </div>
          <div className="chart-box">
            <ResponsiveContainer>
              <AreaChart data={trend} margin={{ right: 10 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="periode" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatNumber(v)} width={76} />
                <Tooltip formatter={fmtChartVal} />
                <Area isAnimationActive={false} type="monotone" dataKey={chartKey} name={chartLabel} stroke="#1d4ed8" fill="#bfdbfe" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel">
          <div className="panel-header"><h3>Distribusi per Warehouse</h3></div>
          <div className="chart-box">
            <ResponsiveContainer>
              <BarChart data={report?.by_warehouse || []}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="kode_warehouse" tick={{ fontSize: 11 }} interval={0} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatNumber(v)} width={76} />
                <Tooltip formatter={fmtChartVal} />
                <Bar isAnimationActive={false} dataKey={chartKey} name={chartLabel} fill="#0f766e" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3>{meta.topChartTitle || 'Top 8 Produk Berdasarkan Berat / Volume Titipan'}</h3>
        </div>
        <div className="chart-box" style={{ height: 280 }}>
          <ResponsiveContainer>
            <BarChart data={report?.top_products || []} layout="vertical" margin={{ left: 30, right: 20 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => formatNumber(v)} />
              <YAxis type="category" dataKey="sku" width={100} tick={{ fontSize: 11 }} />
              <Tooltip formatter={fmtChartVal} />
              <Bar isAnimationActive={false} dataKey={chartKey} name={chartLabel} fill="#2563eb" radius={[0, 4, 4, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3>Tabel Detail Star Schema DW</h3>
          <span className="muted" style={{ fontSize: 12 }}>
            Total baris sesuai filter: {formatNumber(report?.total_rows || 0)}
          </span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {cols.map((c) => (
                  <th key={c}>{c.replaceAll('_', ' ')}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(report?.rows || []).length === 0 ? (
                <EmptyRow
                  colSpan={Math.max(1, cols.length)}
                  loading={loading}
                  text="Belum ada data di DW (jalankan ETL terlebih dahulu)."
                />
              ) : (
                report.rows.map((r, idx) => (
                  <tr key={r.source_detail_pk || r.source_contract_pk || r.source_inspection_pk || idx}>
                    {cols.map((c) => (
                      <td key={c}>{formatCell(c, r[c])}</td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="pagination">
          <span>Halaman {page + 1} (maks {limit} baris/halaman)</span>
          <div className="btn-group">
            <button className="btn btn-sm" disabled={page === 0} onClick={() => { const p = page - 1; setPage(p); loadReport(p) }}>
              Sebelumnya
            </button>
            <button className="btn btn-sm" disabled={(page + 1) * limit >= (report?.total_rows || 0)} onClick={() => { const p = page + 1; setPage(p); loadReport(p) }}>
              Berikutnya
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
