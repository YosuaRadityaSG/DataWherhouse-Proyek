import React, { useEffect, useState } from 'react'
import { RefreshCw, ClipboardCheck, CheckCircle2, XCircle, Clock } from 'lucide-react'
import { api } from '../api'
import { TRX_META, formatNumber } from '../trxConfig'
import { Alert, Kpi, ProgressBar, StatusBadge, EmptyRow } from '../ui'

export default function ChecksPage({ onNavigate }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      setData(await api.getChecksOverview())
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const s = data?.summary

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Pengecekan Barang</h2>
          <p>Status verifikasi fisik barang untuk setiap transaksi. Buka menu transaksi lalu klik tombol <strong>Cek</strong> pada baris dokumen.</p>
        </div>
        <button className="btn" onClick={load} disabled={loading}>
          <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
        </button>
      </div>

      <Alert onClose={() => setError('')} title="Kendala:">{error}</Alert>

      <div className="card-grid">
        <Kpi icon={ClipboardCheck} label="Total Pemeriksaan" value={formatNumber(s?.total_pemeriksaan || 0)} />
        <Kpi icon={CheckCircle2} label="Hasil Sesuai" value={formatNumber(s?.sesuai || 0)} tone="ok" />
        <Kpi icon={XCircle} label="Tidak Sesuai" value={formatNumber(s?.tidak_sesuai || 0)} tone={(s?.tidak_sesuai || 0) > 0 ? 'err' : undefined} />
        <Kpi icon={Clock} label="Transaksi Belum Dicek" value={formatNumber(s?.belum_dicek || 0)} tone="warn" />
      </div>

      <div className="panel">
        <div className="panel-header"><h3>Progres Pengecekan per Jenis Transaksi</h3></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Jenis Transaksi</th>
                <th className="num">Total Dokumen</th>
                <th className="num">Sudah Dicek</th>
                <th className="num">Sesuai</th>
                <th className="num">Tidak Sesuai</th>
                <th className="num">Belum Dicek</th>
                <th style={{ minWidth: 180 }}>Progres</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {(data?.per_transaksi || []).length === 0 ? (
                <EmptyRow colSpan={8} loading={loading} text="Belum ada data." />
              ) : data.per_transaksi.map((p) => {
                const pct = p.total_transaksi ? Math.round((p.sudah_dicek / p.total_transaksi) * 1000) / 10 : 0
                return (
                  <tr key={p.trx_type}>
                    <td><strong>{TRX_META[p.trx_type]?.label || p.trx_type}</strong></td>
                    <td className="num">{formatNumber(p.total_transaksi)}</td>
                    <td className="num">{formatNumber(p.sudah_dicek)}</td>
                    <td className="num" style={{ color: 'var(--success)' }}>{formatNumber(p.sesuai)}</td>
                    <td className="num" style={{ color: p.tidak_sesuai ? 'var(--danger)' : undefined }}>{formatNumber(p.tidak_sesuai)}</td>
                    <td className="num">{formatNumber(p.belum_dicek)}</td>
                    <td>
                      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                        <div style={{ flex: 1 }}><ProgressBar neutral pct={pct} /></div>
                        <span style={{ fontSize: 12, width: 46, textAlign: 'right' }}>{formatNumber(pct)}%</span>
                      </div>
                    </td>
                    <td><button className="btn btn-sm" onClick={() => onNavigate(`trx_${p.trx_type}`)}>Buka</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header"><h3>Riwayat Pemeriksaan Terbaru</h3></div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Waktu</th><th>Transaksi</th><th>No. Dokumen</th><th>Petugas</th><th>Hasil Petugas</th><th>Cek Otomatis</th><th>Catatan</th></tr>
            </thead>
            <tbody>
              {(data?.riwayat || []).length === 0 ? (
                <EmptyRow colSpan={7} loading={loading} text="Belum ada pemeriksaan. Buka menu transaksi dan klik tombol “Cek” untuk memulai." />
              ) : data.riwayat.map((r) => (
                <tr key={r.id}>
                  <td>{new Date(r.diperiksa_at).toLocaleString('id-ID')}</td>
                  <td>{TRX_META[r.trx_type]?.shortLabel || r.trx_type}</td>
                  <td><strong>{r.no_dokumen || '-'}</strong></td>
                  <td>{r.diperiksa_oleh}</td>
                  <td><StatusBadge value={r.hasil} /></td>
                  <td><StatusBadge value={r.hasil_otomatis} /></td>
                  <td className="wrap">{r.catatan || '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
