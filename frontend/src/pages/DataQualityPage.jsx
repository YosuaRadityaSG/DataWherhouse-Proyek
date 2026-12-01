import React, { useEffect, useState } from 'react'
import { RefreshCw, ShieldCheck, ShieldAlert, Wrench } from 'lucide-react'
import {
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid,
} from 'recharts'
import { api } from '../api'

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
        <button className="btn" onClick={loadStatusOrReload => loadData()} disabled={loading}>
          <RefreshCw size={15} /> Refresh
        </button>
      </div>

      {error && (
        <div className="alert err">
          <span>{error}</span>
          <button className="btn btn-sm" onClick={() => setError('')}>Tutup</button>
        </div>
      )}

      <div className="card-grid">
        <div className="kpi-card">
          <div className="kpi-label">Total Baris Kotor Ditemukan</div>
          <div className="kpi-value">{(summary.total_dirty_found || 0).toLocaleString('id-ID')}</div>
          <div className="kpi-sub">Gabungan baris diperbaiki + ditolak</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Baris Diperbaiki (Masuk Clean)</div>
          <div className="kpi-value" style={{ color: 'var(--success)' }}>
            {(summary.total_fixed_rows || 0).toLocaleString('id-ID')}
          </div>
          <div className="kpi-sub">
            <Wrench size={13} style={{ verticalAlign: 'text-bottom' }} /> {summary.total_fixed_attributes || 0} atribut dinormalisasi
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Baris Ditolak (dq_rejects)</div>
          <div className="kpi-value" style={{ color: 'var(--danger)' }}>
            {(summary.total_rejected_rows || 0).toLocaleString('id-ID')}
          </div>
          <div className="kpi-sub">
            <ShieldAlert size={13} style={{ verticalAlign: 'text-bottom' }} /> Gagal validasi / duplikat / referensi fiktif
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Aturan Mapping Typo Aktif</div>
          <div className="kpi-value">{(data?.typo_mappings || []).length}</div>
          <div className="kpi-sub">
            <ShieldCheck size={13} style={{ verticalAlign: 'text-bottom' }} /> Dari meta.dq_typo_mapping
          </div>
        </div>
      </div>

      <div className="chart-grid">
        <div className="panel">
          <div className="panel-header"><h3>Distribusi Penolakan (dq_rejects) per Rule</h3></div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={data?.by_rule_rejects || []} layout="vertical" margin={{ left: 30, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis type="number" />
                <YAxis type="category" dataKey="rule_code" width={155} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="total" name="Baris Ditolak" fill="#dc2626" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="panel">
          <div className="panel-header"><h3>Distribusi Perbaikan (Clean Layer) per Rule</h3></div>
          <div style={{ width: '100%', height: 240 }}>
            <ResponsiveContainer>
              <BarChart data={data?.by_rule_fixed || []} layout="vertical" margin={{ left: 30, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis type="number" />
                <YAxis type="category" dataKey="rule_code" width={155} tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="total" name="Atribut Diperbaiki" fill="#059669" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button className={`btn btn-sm ${tab === 'rejects' ? 'btn-primary' : ''}`} onClick={() => setTab('rejects')}>
              Baris Ditolak (dq_rejects)
            </button>
            <button className={`btn btn-sm ${tab === 'fixed' ? 'btn-primary' : ''}`} onClick={() => setTab('fixed')}>
              Log Perbaikan Atribut (dq_dirty_events)
            </button>
            <button className={`btn btn-sm ${tab === 'dq_log' ? 'btn-primary' : ''}`} onClick={() => setTab('dq_log')}>
              Audit Aturan DQ (dq_log)
            </button>
            <button className={`btn btn-sm ${tab === 'mapping' ? 'btn-primary' : ''}`} onClick={() => setTab('mapping')}>
              Tabel Mapping Typo (dq_typo_mapping)
            </button>
          </div>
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
                    <tr><td colSpan={6} style={{ textAlign: 'center', color: 'var(--text-muted)' }}>Tidak ada baris ditolak.</td></tr>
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
                {(data?.dirty_events || []).map((e) => (
                  <tr key={e.event_id}>
                    <td><strong>{e.source_table}</strong></td>
                    <td>{e.column_name}</td>
                    <td><span className="badge ok">{e.rule_code}</span></td>
                    <td><code style={{ color: 'var(--danger)' }}>{e.dirty_value}</code></td>
                    <td><code style={{ color: 'var(--success)' }}>{e.clean_value}</code></td>
                  </tr>
                ))}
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
                  <th>Jumlah Terdampak</th>
                </tr>
              </thead>
              <tbody>
                {(data?.dq_logs || []).map((l) => (
                  <tr key={l.log_id}>
                    <td><code>{l.batch_id}</code></td>
                    <td>{l.table_name}</td>
                    <td><strong>{l.rule_code}</strong></td>
                    <td><span className={`badge ${l.rule_category === 'CLEANED' ? 'ok' : 'err'}`}>{l.rule_category}</span></td>
                    <td>{l.rule_description}</td>
                    <td>{l.affected_rows}</td>
                  </tr>
                ))}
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
                {(data?.typo_mappings || []).map((m) => (
                  <tr key={m.mapping_id}>
                    <td>{m.mapping_id}</td>
                    <td><span className="badge">{m.domain}</span></td>
                    <td><code>{m.dirty_value}</code></td>
                    <td><strong>{m.clean_value}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
