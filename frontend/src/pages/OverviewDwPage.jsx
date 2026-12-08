import React, { useEffect, useState } from 'react'
import { RefreshCw, Layers, Table2 } from 'lucide-react'
import { api } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Kpi, EmptyRow } from '../ui'

const FACT_CARDS = [
  ['inbound', 'Fact Inbound'],
  ['booking', 'Fact Booking'],
  ['shipment', 'Fact Shipment'],
  ['contract', 'Fact Kontrak Sewa'],
  ['inspection', 'Fact Pemeriksaan'],
]

export default function OverviewDwPage({ onNavigate }) {
  const [overview, setOverview] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const loadOverview = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await api.getDwOverview()
      setOverview(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadOverview()
  }, [])

  const facts = overview?.fact_totals || {}

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Ringkasan Data Warehouse (Star Schema &amp; SCD)</h2>
          <p>Pantau volume 5 Fact Tables serta pelacakan versi SCD Tipe 2 dan SCD Tipe 6 pada DuckDB DW</p>
        </div>
        <div className="topbar-actions">
          <button className="btn btn-primary" onClick={() => onNavigate('fact_tables')}>
            <Table2 size={15} /> Buka Fact Table (DW)
          </button>
          <button className="btn" onClick={loadOverview} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>

      <div className="card-grid">
        {FACT_CARDS.map(([k, label]) => (
          <Kpi
            key={k}
            label={label}
            value={formatNumber(facts[k] || 0)}
            sub="Klik untuk buka Report →"
            onClick={() => onNavigate(`report_${k}`)}
          />
        ))}
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3><Layers size={16} /> Riwayat SCD Tipe 6 — dim_product (Hybrid Type 1 + 2 + 3)</h3>
        </div>
        <p className="muted" style={{ marginTop: 0 }}>
          Menampilkan barang titipan dengan &gt;1 versi historis setelah simulasi perubahan berat satuan / kategori:
          <code> current_*</code> selalu ter-update ke nilai terbaru di semua versi, sedangkan <code>historical_*</code> dan <code>previous_*</code> melacak histori.
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>SK</th>
                <th>SKU</th>
                <th>Nama Produk</th>
                <th>Ver</th>
                <th>Current?</th>
                <th className="num">Current Berat Kg (T1)</th>
                <th className="num">Historical Berat Kg (T2)</th>
                <th className="num">Previous Berat Kg (T3)</th>
                <th>Current Kat</th>
                <th>Historical Kat</th>
                <th>Effective From</th>
                <th>Effective To</th>
              </tr>
            </thead>
            <tbody>
              {(overview?.scd6_product_versions || []).length === 0 ? (
                <EmptyRow
                  colSpan={12}
                  loading={loading}
                  text="Belum ada produk dengan >1 versi. Jalankan Simulasi Perubahan Master lalu Jalankan ETL untuk melihat versi SCD Tipe 6."
                />
              ) : (
                overview.scd6_product_versions.map((r) => (
                  <tr key={r.product_sk}>
                    <td>{r.product_sk}</td>
                    <td><strong>{r.sku}</strong></td>
                    <td>{r.nama_produk}</td>
                    <td>v{r.version}</td>
                    <td><span className={`badge ${r.is_current ? 'ok' : ''}`}>{r.is_current ? 'AKTIF' : 'HISTORIS'}</span></td>
                    <td className="num">{formatNumber(r.current_berat_kg)} Kg</td>
                    <td className="num">{formatNumber(r.historical_berat_kg)} Kg</td>
                    <td className="num">{r.previous_berat_kg ? `${formatNumber(r.previous_berat_kg)} Kg` : '-'}</td>
                    <td>{r.current_nama_kategori}</td>
                    <td>{r.historical_nama_kategori}</td>
                    <td>{new Date(r.effective_from).toLocaleString('id-ID')}</td>
                    <td>{new Date(r.effective_to).toLocaleString('id-ID')}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h3>Entitas Multi-Versi SCD Tipe 2 (Supplier, Customer, Location, Employee)</h3>
        </div>
        <div className="form-grid">
          {Object.entries(overview?.scd2_multi_version_entities || {}).map(([dim, list]) => (
            <div key={dim} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12 }}>
              <strong style={{ display: 'block', marginBottom: 8 }}>{dim}</strong>
              {list.length === 0 ? (
                <span className="muted" style={{ fontSize: 12 }}>Belum ada perubahan (&gt;1 versi).</span>
              ) : (
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                  {list.map((item) => (
                    <li key={item.kode}>
                      <code>{item.kode}</code> &mdash; {item.versions} versi
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
