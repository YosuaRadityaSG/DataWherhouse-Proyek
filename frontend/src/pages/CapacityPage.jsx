import React, { useEffect, useState } from 'react'
import { RefreshCw, Download, Warehouse, Boxes, Gauge, AlertTriangle, FileSignature } from 'lucide-react'
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid, Legend } from 'recharts'
import { api } from '../api'
import { formatCurrency, formatNumber } from '../trxConfig'
import { Alert, Kpi, ProgressBar, StatusBadge, EmptyRow } from '../ui'

export default function CapacityPage({ onNavigate }) {
  const [data, setData] = useState(null)
  const [warehouse, setWarehouse] = useState('')
  const [whOptions, setWhOptions] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = async (wh = warehouse) => {
    setLoading(true)
    setError('')
    try {
      const res = await api.getCapacity({ kode_warehouse: wh })
      setData(res)
      if (!wh) setWhOptions(res.warehouses || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load('') }, [])

  const s = data?.summary
  const whs = data?.warehouses || []
  const locs = data?.locations || []
  const chartData = whs.map((w) => ({
    name: w.kode_warehouse,
    Terpakai: w.terpakai_unit,
    'Dikontrak': w.kapasitas_dikontrak,
    Kapasitas: w.kapasitas_total,
  }))

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Kapasitas Gudang</h2>
          <p>Utilisasi ruang simpan setiap gudang &amp; rak secara real-time dari transaksi OLTP (stok = barang masuk − barang keluar)</p>
        </div>
        <div className="topbar-actions">
          <select value={warehouse} onChange={(e) => { setWarehouse(e.target.value); load(e.target.value) }} style={{ width: 220 }}>
            <option value="">Semua Gudang</option>
            {whOptions.map((w) => (
              <option key={w.kode_warehouse} value={w.kode_warehouse}>{w.kode_warehouse} — {w.kota}</option>
            ))}
          </select>
          <button className="btn" onClick={() => load()} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
          <a className="btn btn-primary" href={api.exportCapacityCsvUrl({ kode_warehouse: warehouse })} download="kapasitas_gudang.csv">
            <Download size={15} /> Export CSV
          </a>
        </div>
      </div>

      <Alert onClose={() => setError('')} title="Gagal memuat kapasitas:">{error}</Alert>

      <div className="card-grid">
        <Kpi icon={Warehouse} label="Kapasitas Total" value={`${formatNumber(s?.kapasitas_total || 0)} unit`} sub={`${s?.jumlah_gudang || 0} gudang`} />
        <Kpi icon={Boxes} label="Terpakai (Stok di Rak)" value={`${formatNumber(s?.terpakai_unit || 0)} unit`} sub={`Sisa ${formatNumber(s?.sisa_unit || 0)} unit`} />
        <Kpi
          icon={Gauge}
          label="Utilisasi Keseluruhan"
          value={`${formatNumber(s?.utilisasi_pct || 0)}%`}
          tone={(s?.utilisasi_pct || 0) >= 90 ? 'err' : (s?.utilisasi_pct || 0) >= 70 ? 'warn' : 'ok'}
          sub={<ProgressBar pct={s?.utilisasi_pct || 0} />}
        />
        <Kpi
          icon={AlertTriangle}
          label="Rak Penuh (≥ 90%)"
          value={`${s?.lokasi_penuh || 0} / ${s?.jumlah_lokasi || 0}`}
          tone={(s?.lokasi_penuh || 0) > 0 ? 'warn' : 'ok'}
          sub="Lokasi rak yang perlu dikosongkan"
        />
      </div>

      <div className="card-grid" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 290px), 1fr))' }}>
        {whs.map((w) => (
          <div className="kpi-card cap-card" key={w.kode_warehouse}>
            <div className="cap-head">
              <div>
                <h4>{w.nama_warehouse}</h4>
                <span className="muted" style={{ fontSize: 12 }}>{w.kode_warehouse} · {w.kota}</span>
              </div>
              <StatusBadge value={w.status} />
            </div>
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, marginBottom: 6 }}>
              <span className="cap-pct">{formatNumber(w.utilisasi_pct)}%</span>
              <span className="muted" style={{ fontSize: 12 }}>terisi</span>
            </div>
            <ProgressBar pct={w.utilisasi_pct} large />
            <div className="cap-meta">
              <div><span>Kapasitas</span><strong>{formatNumber(w.kapasitas_total)} unit</strong></div>
              <div><span>Terpakai</span><strong>{formatNumber(w.terpakai_unit)} unit</strong></div>
              <div><span>Sisa ruang</span><strong>{formatNumber(w.sisa_unit)} unit</strong></div>
              <div><span>Rak penuh</span><strong>{w.lokasi_penuh} / {w.jumlah_lokasi}</strong></div>
              <div><span>Dikontrak</span><strong>{formatNumber(w.kapasitas_dikontrak)} unit</strong></div>
              <div><span>Bisa dikontrakkan</span><strong>{formatNumber(w.sisa_bisa_dikontrak)} unit</strong></div>
              <div style={{ gridColumn: 'span 2' }}>
                <span>Pendapatan sewa / bulan ({w.jumlah_kontrak_aktif} kontrak)</span>
                <strong>{formatCurrency(w.pendapatan_bulanan)}</strong>
              </div>
            </div>
          </div>
        ))}
      </div>

      {chartData.length > 0 && (
        <div className="panel">
          <div className="panel-header">
            <h3>Perbandingan Kapasitas, Stok Terpakai &amp; Kapasitas Dikontrak</h3>
            <button className="btn btn-sm" onClick={() => onNavigate('kontrak')}><FileSignature size={14} /> Kelola Kontrak</button>
          </div>
          <div className="chart-box">
            <ResponsiveContainer>
              <BarChart data={chartData} margin={{ left: 10, right: 10 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => formatNumber(v)} width={70} />
                <Tooltip formatter={(v) => `${formatNumber(v)} unit`} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="Kapasitas" fill="#cbd5e1" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="Terpakai" fill="#2563eb" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                <Bar dataKey="Dikontrak" fill="#0d9488" radius={[4, 4, 0, 0]} isAnimationActive={false} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="panel">
        <div className="panel-header">
          <h3>Kapasitas per Lokasi Rak</h3>
          <div className="legend">
            <span><i style={{ background: '#10b981' }} />Aman &lt; 70%</span>
            <span><i style={{ background: '#f59e0b' }} />Hampir penuh 70–89%</span>
            <span><i style={{ background: '#ef4444' }} />Penuh ≥ 90%</span>
          </div>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Lokasi</th>
                <th>Gudang</th>
                <th>Zona / Rak</th>
                <th className="num">Kapasitas</th>
                <th className="num">Terpakai</th>
                <th className="num">Dibooking</th>
                <th className="num">Sisa</th>
                <th className="num">Jml SKU</th>
                <th style={{ minWidth: 160 }}>Utilisasi</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {locs.length === 0 ? (
                <EmptyRow colSpan={10} loading={loading} text="Belum ada data lokasi." />
              ) : (
                locs.map((l) => (
                  <tr key={l.kode_lokasi}>
                    <td><strong>{l.kode_lokasi}</strong></td>
                    <td>{l.kode_warehouse}</td>
                    <td>{l.zona} / {l.rak} / {l.bin}</td>
                    <td className="num">{formatNumber(l.kapasitas_unit)}</td>
                    <td className="num">{formatNumber(l.terpakai_unit)}</td>
                    <td className="num">{formatNumber(l.dibooking_unit)}</td>
                    <td className="num">{formatNumber(l.sisa_unit)}</td>
                    <td className="num">{l.jumlah_sku}</td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <div style={{ flex: 1 }}><ProgressBar pct={l.utilisasi_pct} /></div>
                        <span style={{ fontSize: 12, width: 52, textAlign: 'right' }}>{formatNumber(l.utilisasi_pct)}%</span>
                      </div>
                    </td>
                    <td><StatusBadge value={l.status} /></td>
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
