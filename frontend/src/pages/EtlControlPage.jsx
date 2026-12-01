import React, { useEffect, useState } from 'react'
import { Play, RefreshCw, Database, CheckCircle2, XCircle, RotateCcw, Layers, ShieldAlert, Workflow } from 'lucide-react'
import { api } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Kpi, EmptyRow } from '../ui'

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
          <p>Incremental Extract (21 Tabel CockroachDB) &rarr; Data Lake (Raw/Clean/Reject) &rarr; Data Warehouse (ETLT SCD 2/6 &amp; 7 Fact)</p>
        </div>
        <div className="topbar-actions">
          <button className="btn" onClick={loadStatus} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
          <button className="btn" onClick={() => handleRunEtl(true)} disabled={running}>
            <RotateCcw size={15} /> Re-Process Lake &rarr; DW
          </button>
          <button className="btn btn-primary" onClick={() => handleRunEtl(false)} disabled={running}>
            <Play size={15} /> {running ? 'Menjalankan ETL...' : 'Jalankan ETL Incremental'}
          </button>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>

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
        <Alert kind="ok" onClose={() => setLastRun(null)} title={`Batch ${lastRun.batch_id} selesai (${lastRun.status}):`}>
          Ditarik = <strong>{formatNumber(lastRun.rows_extracted)}</strong> | Clean = <strong>{formatNumber(lastRun.rows_cleaned)}</strong> | Reject = <strong>{formatNumber(lastRun.rows_rejected)}</strong> | Fact DW = <strong>{formatNumber(lastRun.rows_loaded_dw)}</strong>
        </Alert>
      )}

      {rec && (
        <div className="card-grid">
          <Kpi
            icon={Database}
            label="Raw Detail Aktif (Lake)"
            value={formatNumber(rec.raw_details_active)}
            sub="Baris detail transaksi aktif non-deleted"
          />
          <Kpi
            icon={Workflow}
            label="Clean Detail (Lake)"
            value={formatNumber(rec.clean_details)}
            tone="ok"
            sub="Lolos validasi & normalisasi"
          />
          <Kpi
            icon={ShieldAlert}
            label="DQ Rejects (Detail / Total)"
            value={`${formatNumber(rec.rejected_details)} / ${formatNumber(rec.total_dq_rejects_all_levels)}`}
            tone={rec.total_dq_rejects_all_levels > 0 ? 'warn' : 'ok'}
            sub="Masuk tabel meta.dq_rejects"
          />
          <Kpi
            icon={Layers}
            label="Total Fact di DW"
            value={formatNumber(rec.dw_fact_rows)}
            sub={
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                {rec.fact_equals_clean && rec.detail_diff_equals_detail_rejects ? (
                  <span style={{ color: 'var(--success)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <CheckCircle2 size={14} /> Rekonsiliasi Cocok 100%
                  </span>
                ) : (
                  <span style={{ color: 'var(--danger)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <XCircle size={14} /> Selisih Terdeteksi
                  </span>
                )}
                {typeof rec.dw_operational_fact_rows === 'number' && (
                  <span>· +{formatNumber(rec.dw_operational_fact_rows)} operasional</span>
                )}
              </span>
            }
          />
        </div>
      )}

      <div className="panel">
        <div className="panel-header">
          <h3>Hitungan Baris Raw / Clean / Reject per Tabel (21 Tabel Sumber)</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tabel Sumber</th>
                <th className="num">Raw Total</th>
                <th className="num">Raw Aktif</th>
                <th className="num">Clean</th>
                <th className="num">Reject</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.table_counts || []).length === 0 ? (
                <EmptyRow colSpan={5} loading={loading} text="Belum ada statistik tabel." />
              ) : (
                statusData.table_counts.map((t) => (
                  <tr key={t.table_name}>
                    <td><strong>{t.table_name}</strong></td>
                    <td className="num">{formatNumber(t.raw_total)}</td>
                    <td className="num">{formatNumber(t.raw_active)}</td>
                    <td className="num">{formatNumber(t.clean_rows)}</td>
                    <td className="num">
                      {t.reject_rows > 0 ? <span className="badge err">{formatNumber(t.reject_rows)}</span> : <span className="badge ok">0</span>}
                    </td>
                  </tr>
                ))
              )}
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
                <th className="num">Ditarik Terakhir</th>
                <th className="num">Total Ditarik</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.watermarks || []).length === 0 ? (
                <EmptyRow colSpan={5} loading={loading} text="Belum ada watermark (ETL belum pernah menarik data)." />
              ) : (
                statusData.watermarks.map((w) => (
                  <tr key={w.source_table}>
                    <td><strong>{w.source_table}</strong></td>
                    <td>{w.last_updated_at ? new Date(w.last_updated_at).toLocaleString('id-ID') : '-'}</td>
                    <td><code>{w.last_batch_id}</code></td>
                    <td className="num">{formatNumber(w.rows_extracted_last)}</td>
                    <td className="num">{formatNumber(w.total_rows_extracted)}</td>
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
                <th className="num">Extracted</th>
                <th className="num">Cleaned</th>
                <th className="num">Rejected</th>
                <th className="num">Fact DW</th>
              </tr>
            </thead>
            <tbody>
              {(statusData?.logs || []).length === 0 ? (
                <EmptyRow colSpan={8} loading={loading} text="Belum ada riwayat eksekusi ETL." />
              ) : (
                statusData.logs.map((l) => (
                  <tr key={l.batch_id}>
                    <td><code>{l.batch_id}</code></td>
                    <td>{l.run_type}</td>
                    <td><span className={`badge ${l.status === 'SUCCESS' ? 'ok' : l.status === 'FAILED' ? 'err' : 'warn'}`}>{l.status}</span></td>
                    <td>{new Date(l.started_at).toLocaleString('id-ID')}</td>
                    <td className="num">{formatNumber(l.rows_extracted)}</td>
                    <td className="num">{formatNumber(l.rows_cleaned)}</td>
                    <td className="num">{formatNumber(l.rows_rejected)}</td>
                    <td className="num">{formatNumber(l.rows_loaded_dw)}</td>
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
