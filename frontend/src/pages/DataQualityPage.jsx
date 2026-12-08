import React, { useEffect, useState } from 'react'
import { RefreshCw, ShieldCheck, ShieldAlert, Wrench, AlertTriangle } from 'lucide-react'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid,
} from 'recharts'
import { api } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Kpi, EmptyRow } from '../ui'

export default function DataQualityPage() {
  const [data, setData] = useState(null)
  const [tab, setTab] = useState('rejects')
  const [filterTable, setFilterTable] = useState('')
  const [filterRule, setFilterRule] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const loadData = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await api.getDqSummary({
        source_table: filterTable || undefined,
        rule_code: filterRule || undefined,
        limit: 150,
      })
      setData(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [filterTable, filterRule])

  const summary = data?.summary || {}

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Data Quality &amp; Audit Lake (Clean / Reject / Log)</h2>
          <p>Ringkasan data kotor yang ditemukan, berhasil diperbaiki ke layer clean, dan ditolak ke dq_rejects</p>
        </div>
        <div className="topbar-actions">
          <button className="btn" onClick={loadData} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>

      <div className="card-grid">
        <Kpi
          icon={AlertTriangle}
          label="Total Baris Kotor Ditemukan"
          value={formatNumber(summary.total_dirty_found || 0)}
          sub="Gabungan baris diperbaiki + ditolak"
        />
        <Kpi
          icon={Wrench}
          label="Baris Diperbaiki (Masuk Clean)"
          value={formatNumber(summary.total_fixed_rows || 0)}
          tone="ok"
          sub={`${formatNumber(summary.total_fixed_attributes || 0)} atribut dinormalisasi`}
        />
        <Kpi
          icon={ShieldAlert}
          label="Baris Ditolak (dq_rejects)"
          value={formatNumber(summary.total_rejected_rows || 0)}
          tone="err"
          sub={`Histori tersimpan: ${formatNumber(summary.total_historical_rejects || summary.total_rejected_rows || 0)} (${formatNumber(summary.total_resolved_rejects || 0)} terselesaikan)`}
        />
        <Kpi
          icon={ShieldCheck}
          label="Aturan Mapping Typo Aktif"
          value={formatNumber((data?.typo_mappings || []).length)}
          sub="Dari meta.dq_typo_mapping"
        />
      </div>

      <div className="chart-grid">
        <div className="panel">
          <div className="panel-header"><h3>Distribusi Penolakan (dq_rejects) per Rule</h3></div>
          <div className="chart-box" style={{ height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={data?.by_rule_rejects || []} layout="vertical" margin={{ left: 20, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="rule_code" width={155} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => formatNumber(v)} />
                <Bar isAnimationActive={false} dataKey="total" name="Baris Ditolak" fill="#dc2626" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel">
          <div className="panel-header"><h3>Distribusi Perbaikan (Clean Layer) per Rule</h3></div>
          <div className="chart-box" style={{ height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={data?.by_rule_fixed || []} layout="vertical" margin={{ left: 20, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="rule_code" width={155} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => formatNumber(v)} />
                <Bar isAnimationActive={false} dataKey="total" name="Atribut Diperbaiki" fill="#059669" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="tabs">
          <button className={`tab ${tab === 'rejects' ? 'active' : ''}`} onClick={() => setTab('rejects')}>
            Baris Ditolak (dq_rejects)
          </button>
          <button className={`tab ${tab === 'fixed' ? 'active' : ''}`} onClick={() => setTab('fixed')}>
            Log Perbaikan Atribut (dq_dirty_events)
          </button>
          <button className={`tab ${tab === 'dq_log' ? 'active' : ''}`} onClick={() => setTab('dq_log')}>
            Audit Aturan DQ (dq_log)
          </button>
          <button className={`tab ${tab === 'mapping' ? 'active' : ''}`} onClick={() => setTab('mapping')}>
            Tabel Mapping Typo (dq_typo_mapping)
          </button>
        </div>

        {tab === 'rejects' && (
          <>
            <div className="filters-row">
              <div className="field">
                <label>Filter Tabel Sumber</label>
                <select value={filterTable} onChange={(e) => setFilterTable(e.target.value)}>
                  <option value="">Semua Tabel</option>
                  {(data?.by_table_rejects || []).map((t) => (
                    <option key={t.source_table} value={t.source_table}>
                      {t.source_table} ({t.rejected_count})
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Filter Rule Penolakan</label>
                <select value={filterRule} onChange={(e) => setFilterRule(e.target.value)}>
                  <option value="">Semua Rule</option>
                  {(data?.by_rule_rejects || []).map((r) => (
                    <option key={r.rule_code} value={r.rule_code}>
                      {r.rule_code} ({r.total})
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Tabel Sumber</th>
                    <th>Level</th>
                    <th>No. Dokumen</th>
                    <th>Rule</th>
                    <th>Alasan Penolakan</th>
                    <th>Raw Payload</th>
                  </tr>
                </thead>
                <tbody>
                  {(data?.rejects || []).length === 0 ? (
                    <EmptyRow colSpan={6} loading={loading} text="Tidak ada baris ditolak." />
                  ) : (
                    data.rejects.map((r) => (
                      <tr key={r.reject_id}>
                        <td><strong>{r.source_table}</strong></td>
                        <td><span className="badge">{r.record_level}</span></td>
                        <td>{r.no_dokumen || <em>(kosong)</em>}</td>
                        <td><span className="badge err">{r.rule_code}</span></td>
                        <td>{r.reject_reason}</td>
                        <td><code className="json-box" title={r.raw_payload}>{r.raw_payload}</code></td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'fixed' && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Tabel</th>
                  <th>Kolom</th>
                  <th>Aturan</th>
                  <th>Nilai Kotor (Raw)</th>
                  <th>Nilai Bersih (Clean)</th>
                </tr>
              </thead>
              <tbody>
                {(data?.dirty_events || []).length === 0 ? (
                  <EmptyRow colSpan={5} loading={loading} text="Belum ada log perbaikan atribut." />
                ) : (
                  data.dirty_events.map((e) => (
                    <tr key={e.event_id}>
                      <td><strong>{e.source_table}</strong></td>
                      <td>{e.column_name}</td>
                      <td><span className="badge ok">{e.rule_code}</span></td>
                      <td><code style={{ color: 'var(--danger)' }}>{e.dirty_value}</code></td>
                      <td><code style={{ color: 'var(--success)' }}>{e.clean_value}</code></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'dq_log' && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Batch ID</th>
                  <th>Tabel</th>
                  <th>Rule Code</th>
                  <th>Kategori</th>
                  <th>Deskripsi Aturan</th>
                  <th className="num">Jumlah Terdampak</th>
                </tr>
              </thead>
              <tbody>
                {(data?.dq_logs || []).length === 0 ? (
                  <EmptyRow colSpan={6} loading={loading} text="Belum ada log aturan DQ." />
                ) : (
                  data.dq_logs.map((l) => (
                    <tr key={l.log_id}>
                      <td><code>{l.batch_id}</code></td>
                      <td>{l.table_name}</td>
                      <td><strong>{l.rule_code}</strong></td>
                      <td><span className={`badge ${l.rule_category === 'CLEANED' ? 'ok' : 'err'}`}>{l.rule_category}</span></td>
                      <td>{l.rule_description}</td>
                      <td className="num">{formatNumber(l.affected_rows)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'mapping' && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Domain</th>
                  <th>Nilai Kotor / Typo</th>
                  <th>Nilai Standar (Clean)</th>
                </tr>
              </thead>
              <tbody>
                {(data?.typo_mappings || []).length === 0 ? (
                  <EmptyRow colSpan={4} loading={loading} text="Belum ada aturan mapping typo." />
                ) : (
                  data.typo_mappings.map((m) => (
                    <tr key={m.mapping_id}>
                      <td>{m.mapping_id}</td>
                      <td><span className="badge">{m.domain}</span></td>
                      <td><code>{m.dirty_value}</code></td>
                      <td><strong>{m.clean_value}</strong></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
