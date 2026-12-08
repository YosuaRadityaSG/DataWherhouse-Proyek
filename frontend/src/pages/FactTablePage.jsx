import React, { useEffect, useState } from 'react'
import {
  Download, Search, RotateCcw, RefreshCw, Table2, KeyRound,
  BarChart3, ChevronDown, ChevronUp, Layers,
} from 'lucide-react'
import { api } from '../api'
import { formatCurrency, formatNumber } from '../trxConfig'
import { Alert, EmptyRow } from '../ui'

const VALID_FACTS = new Set([
  'fact_inbound',
  'fact_booking',
  'fact_shipment',
  'fact_contract',
  'fact_inspection',
])

const ROLE_BADGE = {
  PK: 'warn',
  'FK Surrogate Key': 'info',
  Measure: 'ok',
  'Audit ETL': 'muted',
  'Degenerate Dim': '',
}

export default function FactTablePage({ initialFact, onNavigate }) {
  const defaultFact = VALID_FACTS.has(initialFact) ? initialFact : 'fact_inbound'
  const [selectedFact, setSelectedFact] = useState(defaultFact)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [showSchema, setShowSchema] = useState(true)

  const limit = 25

  const loadFact = async (factName = selectedFact, pageIdx = page, customSearch) => {
    setLoading(true)
    setError('')
    try {
      const q = customSearch !== undefined ? customSearch : search
      const res = await api.getFactTable(factName, {
        search: q,
        limit,
        offset: pageIdx * limit,
      })
      setData(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (initialFact && VALID_FACTS.has(initialFact) && initialFact !== selectedFact) {
      setSelectedFact(initialFact)
      setSearch('')
      setPage(0)
    }
  }, [initialFact])

  useEffect(() => {
    loadFact(selectedFact, 0, '')
  }, [selectedFact])

  const handleSelectFact = (factName) => {
    setSelectedFact(factName)
    setSearch('')
    setPage(0)
  }

  const handleSearchSubmit = (e) => {
    e.preventDefault()
    setPage(0)
    loadFact(selectedFact, 0)
  }

  const handleReset = () => {
    setSearch('')
    setPage(0)
    loadFact(selectedFact, 0, '')
  }

  const csvUrl = api.exportFactTableCsvUrl(selectedFact, { search })
  const tables = data?.tables || []
  const schema = data?.schema || []
  const roleByCol = Object.fromEntries(schema.map((s) => [s.name, s]))
  const cols = data?.columns || []
  const rows = data?.rows || []

  const formatCell = (col, val) => {
    if (val === null || val === undefined || val === '') return <span className="muted">-</span>
    const info = roleByCol[col]
    if (info?.role === 'FK Surrogate Key') {
      return <code style={{ color: '#1e40af', background: '#dbeafe' }}>{String(val)}</code>
    }
    if (info?.role === 'PK' || col === 'source_header_pk' || col === '_batch_id') {
      return <code>{String(val)}</code>
    }
    if (info?.role === 'Measure') {
      if (col.includes('ongkos') || col.includes('tarif') || col.includes('nilai')) {
        return formatCurrency(val)
      }
      return formatNumber(val)
    }
    if (col === 'trx_timestamp' || col === '_loaded_at') {
      const d = new Date(val)
      return Number.isNaN(d.getTime()) ? String(val) : d.toLocaleString('id-ID')
    }
    return String(val)
  }

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Fact Table Data Warehouse (Star Schema)</h2>
          <p>
            Lihat isi tabel fakta mentah di <strong>DuckDB DW</strong> lengkap dengan{' '}
            <code>Surrogate Key (*_sk)</code>, <code>Measure</code>, dan metadata audit ETL
          </p>
        </div>
        <div className="topbar-actions">
          {data?.report_key && onNavigate && (
            <button
              className="btn"
              onClick={() => onNavigate(`report_${data.report_key}`)}
            >
              <BarChart3 size={15} /> Buka Report Analitik
            </button>
          )}
          <button
            className="btn"
            onClick={() => loadFact(selectedFact, page)}
            disabled={loading}
          >
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
          <a className="btn btn-primary" href={csvUrl} download={`${selectedFact}.csv`}>
            <Download size={16} /> Export CSV
          </a>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>

      <div className="card-grid">
        {tables.map((t) => {
          const isActive = t.fact_name === selectedFact
          return (
            <div
              key={t.fact_name}
              className="kpi-card clickable"
              onClick={() => handleSelectFact(t.fact_name)}
              style={
                isActive
                  ? { borderColor: 'var(--primary)', background: 'var(--primary-soft)' }
                  : undefined
              }
            >
              <div className="kpi-label">
                <Table2 size={14} />
                <code>{t.table}</code>
              </div>
              <div className="kpi-value">{formatNumber(t.row_count)}</div>
              <div className="kpi-sub">
                {t.surrogate_key_count} FK Dimensi · {t.measure_count} Measure
              </div>
            </div>
          )
        })}
      </div>

      {data && (
        <div className="panel">
          <div className="panel-header" style={{ marginBottom: showSchema ? 12 : 0 }}>
            <div>
              <h3>
                <Layers size={16} /> {data.label} (<code>{data.table}</code>)
              </h3>
              <span className="muted">Grain: {data.grain}</span>
            </div>
            <button
              className="btn btn-sm"
              onClick={() => setShowSchema((v) => !v)}
            >
              {showSchema ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
              {showSchema ? 'Sembunyikan Skema' : 'Tampilkan Skema'}
            </button>
          </div>

          {showSchema && (
            <>
              <div className="chips" style={{ marginBottom: 12, gap: 6 }}>
                <span className="badge warn">PK: {data.pk}</span>
                {Object.entries(data.surrogate_keys || {}).map(([sk, dim]) => (
                  <span key={sk} className="badge info">
                    <KeyRound size={11} /> {sk} &rarr; {dim}
                  </span>
                ))}
                {(data.measures || []).map((m) => (
                  <span key={m} className="badge ok">
                    Measure: {m}
                  </span>
                ))}
              </div>

              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Kolom</th>
                      <th>Tipe Data (DuckDB)</th>
                      <th>Peran Star Schema</th>
                      <th>Referensi Dimensi</th>
                    </tr>
                  </thead>
                  <tbody>
                    {schema.map((col) => (
                      <tr key={col.name}>
                        <td><code>{col.name}</code></td>
                        <td><span className="muted">{col.type}</span></td>
                        <td>
                          <span className={`badge ${ROLE_BADGE[col.role] || ''}`}>
                            {col.role}
                          </span>
                        </td>
                        <td>{col.ref ? <code>{col.ref}</code> : <span className="muted">-</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      <div className="panel">
        <div className="panel-header">
          <h3>
            <Table2 size={16} /> Data Mentah <code>{data?.table || `dw.${selectedFact}`}</code>
          </h3>
          <span className="muted">
            Menampilkan {formatNumber(data?.total_rows || 0)} dari {formatNumber(data?.total_all_rows || 0)} baris
          </span>
        </div>

        <form className="filters-row" onSubmit={handleSearchSubmit}>
          <div className="field grow">
            <label>Cari di Fact Table</label>
            <input
              type="text"
              value={search}
              placeholder="Cari No. Dokumen, Source PK, Status, atau Batch ID..."
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={loading}>
            <Search size={15} /> Cari
          </button>
          <button type="button" className="btn" onClick={handleReset} disabled={loading}>
            <RotateCcw size={15} /> Reset
          </button>
        </form>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {cols.map((c) => {
                  const info = roleByCol[c]
                  const isMeasure = info?.role === 'Measure'
                  return (
                    <th key={c} className={isMeasure ? 'num' : undefined}>
                      <div>{c}</div>
                      {info && (
                        <div style={{ fontSize: 10, fontWeight: 500, opacity: 0.8, textTransform: 'none' }}>
                          {info.ref ? `→ ${info.ref.replace('dw.', '')}` : info.role}
                        </div>
                      )}
                    </th>
                  )
                })}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <EmptyRow
                  colSpan={Math.max(1, cols.length)}
                  loading={loading}
                  text="Belum ada baris di Fact Table ini (jalankan ETL terlebih dahulu)."
                />
              ) : (
                rows.map((r, idx) => (
                  <tr key={r[data?.pk] || idx}>
                    {cols.map((c) => {
                      const isMeasure = roleByCol[c]?.role === 'Measure'
                      return (
                        <td key={c} className={isMeasure ? 'num' : undefined}>
                          {formatCell(c, r[c])}
                        </td>
                      )
                    })}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="pagination">
          <span>Halaman {page + 1} (maks {limit} baris/halaman)</span>
          <div className="btn-group">
            <button
              className="btn btn-sm"
              disabled={page === 0 || loading}
              onClick={() => {
                const p = page - 1
                setPage(p)
                loadFact(selectedFact, p)
              }}
            >
              Sebelumnya
            </button>
            <button
              className="btn btn-sm"
              disabled={(page + 1) * limit >= (data?.total_rows || 0) || loading}
              onClick={() => {
                const p = page + 1
                setPage(p)
                loadFact(selectedFact, p)
              }}
            >
              Berikutnya
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
