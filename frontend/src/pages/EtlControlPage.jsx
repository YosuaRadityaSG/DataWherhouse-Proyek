import React, { useEffect, useState } from 'react'
import { Play, RefreshCw, Database, CheckCircle2, XCircle, RotateCcw } from 'lucide-react'
import { api } from '../api'

export default function EtlControlPage() {
  const [statusData, setStatusData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [running, setRunning] = useState(false)
  const [lastRun, setLastRun] = useState(null)
  const [error, setError] = useState('')

  const loadStatus = async () => {
    setLoading(true)
    try {
      const data = await api.getEtlStatus()
      setStatusData(data)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadStatus()
  }, [])

  const handleRunEtl = async (force = false) => {
    setRunning(true)
    setError('')
    try {
      const res = await api.runEtl(force)
      setLastRun(res)
      await loadStatus()
    } catch (e) {
      setError(e.message)
    } finally {
      setRunning(false)
    }
  }

  const handleInitOltp = async () => {
    setError('')
    try {
      await api.initOltp()
      await loadStatus()
    } catch (e) {
      setError(e.message)
    }
  }

  const rec = statusData?.reconciliation?.totals
  const oltp = statusData?.oltp_health

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Kontrol Pipeline ETL &amp; Watermark</h2>
          <p>Incremental Extract (CockroachDB) &rarr; Data Lake (Raw/Clean/Reject) &rarr; Data Warehouse (ETLT SCD 2/6)</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" onClick={loadStatus} disabled={loading}>
            <RefreshCw size={15} /> Refresh
          </button>
          <button className="btn" onClick={() => handleRunEtl(true)} disabled={running}>
            <RotateCcw size={15} /> Re-Process Lake &rarr; DW
          </button>
          <button className="btn btn-primary" onClick={() => handleRunEtl(false)} disabled={running}>
            <Play size={15} /> {running ? 'Menjalankan ETL...' : 'Jalankan ETL Incremental'}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert err">
          <span>{error}</span>
          <button className="btn btn-sm" onClick={() => setError('')}>Tutup</button>
        </div>
      )}

      {oltp && !oltp.connected && (
        <div className="alert warn">
          <div>
            <strong>Status CockroachDB OLTP:</strong> {oltp.message || 'Belum terhubung'}.
            Pastikan CockroachDB berjalan dan file <code>.env</code> sudah diisi.
          </div>
          <button className="btn btn-sm" onClick={handleInitOltp}>
            <Database size={14} /> Uji &amp; Init Skema OLTP
          </button>
        </div>
      )}

      {lastRun && (
        <div className="alert ok">
          <div>
            <strong>Batch {lastRun.batch_id} selesai ({lastRun.status}):</strong>{' '}
            Ditarik = <strong>{lastRun.rows_extracted}</strong> |{' '}
            Clean Detail = <strong>{lastRun.rows_cleaned}</strong> |{' '}
            Reject = <strong>{lastRun.rows_rejected}</strong> |{' '}
            Fact DW = <strong>{lastRun.rows_loaded_dw}</strong>
          </div>
        </div>
      )}

      {rec && (
        <div className="card-grid">
          <div className="kpi-card">
            <div className="kpi-label">Raw Detail Aktif (Lake)</div>
            <div className="kpi-value">{rec.raw_details_active.toLocaleString('id-ID')}</div>
            <div className="kpi-sub">Baris detail aktif non-deleted</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Clean Detail (Lake)</div>
            <div className="kpi-value">{rec.clean_details.toLocaleString('id-ID')}</div>
            <div className="kpi-sub">Lolos validasi &amp; normalisasi</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">DQ Rejects (Detail / Total)</div>
            <div className="kpi-value">{rec.rejected_details} / {rec.total_dq_rejects_all_levels}</div>
            <div className="kpi-sub">Masuk tabel meta.dq_rejects</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Total Fact di DW</div>
            <div className="kpi-value">{rec.dw_fact_rows.toLocaleString('id-ID')}</div>
            <div className="kpi-sub">
              {rec.fact_equals_clean && rec.detail_diff_equals_detail_rejects ? (
                <span style={{ color: 'var(--success)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <CheckCircle2 size={14} /> Rekonsiliasi Cocok 100%
                </span>
              ) : (
                <span style={{ color: 'var(--danger)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                  <XCircle size={14} /> Selisih Terdeteksi
                </span>
              )}
            </div>
          </div>
        </div>
      )}

      <div className="panel">
        <div className="panel-header">
          <h3>Hitungan Baris Raw / Clean / Reject per Tabel</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tabel Sumber</th>
                <th>Raw Total</th>
                <th>Raw Aktif</th>
                <th>Clean</th>
                <th>Reject</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.table_counts || []).map((t) => (
                <tr key={t.table_name}>
                  <td><strong>{t.table_name}</strong></td>
                  <td>{t.raw_total}</td>
                  <td>{t.raw_active}</td>
                  <td>{t.clean_rows}</td>
                  <td>
                    {t.reject_rows > 0 ? <span className="badge err">{t.reject_rows}</span> : <span className="badge ok">0</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3>Watermark Incremental (meta.etl_watermark)</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tabel Sumber</th>
                <th>Last Updated At</th>
                <th>Batch Terakhir</th>
                <th>Ditarik Terakhir</th>
                <th>Total Ditarik</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.watermarks || []).length === 0 ? (
                <tr><td colSpan={5} style={{ textAlign: 'center', color: 'var(--text-muted)' }}>Belum ada watermark (ETL belum pernah menarik data).</td></tr>
              ) : (
                statusData.watermarks.map((w) => (
                  <tr key={w.source_table}>
                    <td><strong>{w.source_table}</strong></td>
                    <td>{w.last_updated_at ? new Date(w.last_updated_at).toLocaleString('id-ID') : '-'}</td>
                    <td><code>{w.last_batch_id}</code></td>
                    <td>{w.rows_extracted_last}</td>
                    <td>{w.total_rows_extracted}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3>Riwayat Eksekusi ETL (meta.etl_log)</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Batch ID</th>
                <th>Tipe</th>
                <th>Status</th>
                <th>Mulai</th>
                <th>Extracted</th>
                <th>Cleaned</th>
                <th>Rejected</th>
                <th>Fact DW</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.logs || []).length === 0 ? (
                <tr><td colSpan={8} style={{ textAlign: 'center', color: 'var(--text-muted)' }}>Belum ada riwayat eksekusi ETL.</td></tr>
              ) : (
                statusData.logs.map((l) => (
                  <tr key={l.batch_id}>
                    <td><code>{l.batch_id}</code></td>
                    <td>{l.run_type}</td>
                    <td><span className={`badge ${l.status === 'SUCCESS' ? 'ok' : l.status === 'FAILED' ? 'err' : 'warn'}`}>{l.status}</span></td>
                    <td>{new Date(l.started_at).toLocaleString('id-ID')}</td>
                    <td>{l.rows_extracted}</td>
                    <td>{l.rows_cleaned}</td>
                    <td>{l.rows_rejected}</td>
                    <td>{l.rows_loaded_dw}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
