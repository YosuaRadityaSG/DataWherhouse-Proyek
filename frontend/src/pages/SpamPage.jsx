import React, { useState } from 'react'
import { Flame, GitBranch, Sparkles } from 'lucide-react'
import { api } from '../api'

export default function SpamPage() {
  const [trxType, setTrxType] = useState('all')
  const [countPerTrx, setCountPerTrx] = useState(20)
  const [dirtyRatio, setDirtyRatio] = useState(0.5)
  const [loadingSpam, setLoadingSpam] = useState(false)
  const [loadingSim, setLoadingSim] = useState(false)
  const [spamRes, setSpamRes] = useState(null)
  const [simRes, setSimRes] = useState(null)
  const [error, setError] = useState('')

  const handleSpam = async () => {
    setLoadingSpam(true)
    setError('')
    try {
      const res = await api.runSpam({
        trx_type: trxType,
        count_per_trx: Number(countPerTrx),
        dirty_ratio: Number(dirtyRatio),
      })
      setSpamRes(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoadingSpam(false)
    }
  }

  const handleSimulateChanges = async () => {
    setLoadingSim(true)
    setError('')
    try {
      const res = await api.simulateChanges({ new_trx_per_type: 5, dirty_ratio: 0.0 })
      setSimRes(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoadingSim(false)
    }
  }

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Spam &amp; Orang Rese Simulator</h2>
          <p>Suntikkan transaksi kotor &amp; perubahan master data ke CockroachDB OLTP untuk menguji ETL + SCD</p>
        </div>
      </div>

      {error && (
        <div className="alert err">
          <span>{error}</span>
          <button className="btn btn-sm" onClick={() => setError('')}>Tutup</button>
        </div>
      )}

      <div className="chart-grid">
        <div className="panel">
          <div className="panel-header">
            <h3><Flame size={16} style={{ verticalAlign: 'text-bottom', marginRight: 6 }} />Generator "Orang Rese" (Data Kotor)</h3>
          </div>
          <p style={{ color: 'var(--text-muted)', marginTop: 0 }}>
            Menghasilkan batch transaksi ke CockroachDB berisi gabungan data normal dan 8 jenis data kotor:
            format tanggal beragam, qty negatif/nol/teks, spasi &amp; huruf acak, typo status, kolom kosong,
            duplikat dokumen, satuan tidak konsisten, dan kode master fiktif.
          </p>

          <div className="form-grid" style={{ marginBottom: 14 }}>
            <div className="field">
              <label>Target Transaksi</label>
              <select value={trxType} onChange={(e) => setTrxType(e.target.value)}>
                <option value="all">Semua 5 Transaksi</option>
                <option value="inbound">Barang Masuk (Inbound)</option>
                <option value="stock_opname">Stock Opname</option>
                <option value="booking">Booking Barang</option>
                <option value="sorting">Sorting Sebelum Truk</option>
                <option value="shipment">Pengangkutan (Shipment)</option>
              </select>
            </div>
            <div className="field">
              <label>Jumlah Header / Jenis</label>
              <input
                type="number"
                min={1}
                max={500}
                value={countPerTrx}
                onChange={(e) => setCountPerTrx(e.target.value)}
              />
            </div>
            <div className="field">
              <label>Rasio Data Kotor ({Math.round(dirtyRatio * 100)}%)</label>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={dirtyRatio}
                onChange={(e) => setDirtyRatio(parseFloat(e.target.value))}
              />
            </div>
          </div>

          <button className="btn btn-warning" onClick={handleSpam} disabled={loadingSpam}>
            <Sparkles size={16} />
            {loadingSpam ? 'Menyuntikkan ke CockroachDB...' : 'Jalankan Spam & Orang Rese'}
          </button>

          {spamRes && (
            <div style={{ marginTop: 16 }}>
              <div className="alert ok">
                <span>Berhasil menyuntikkan batch spam pada {new Date(spamRes.injected_at).toLocaleString('id-ID')}.</span>
              </div>
              <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 12, borderRadius: 8, overflowX: 'auto', fontSize: 12 }}>
                {JSON.stringify(spamRes.results, null, 2)}
              </pre>
            </div>
          )}
        </div>

        <div className="panel">
          <div className="panel-header">
            <h3><GitBranch size={16} style={{ verticalAlign: 'text-bottom', marginRight: 6 }} />Simulasi Perubahan Master &amp; Transaksi Baru (Demo SCD)</h3>
          </div>
          <p style={{ color: 'var(--text-muted)', marginTop: 0 }}>
            Mengubah berat satuan &amp; kategori produk (SCD Tipe 6), alamat supplier, tier customer, mutasi karyawan,
            dan kapasitas lokasi (SCD Tipe 2), melakukan soft-delete 1 transaksi, serta menambah 5 transaksi baru per jenis.
            Setelah klik tombol ini, buka halaman <strong>Kontrol ETL</strong> lalu klik <strong>Jalankan ETL</strong>.
          </p>

          <button className="btn btn-primary" onClick={handleSimulateChanges} disabled={loadingSim}>
            <GitBranch size={16} />
            {loadingSim ? 'Mensimulasikan Perubahan...' : 'Simulasikan Perubahan Master + Transaksi Baru'}
          </button>

          {simRes && (
            <div style={{ marginTop: 16 }}>
              <div className="alert ok">
                <span>Simulasi perubahan master &amp; transaksi baru berhasil ditulis ke CockroachDB!</span>
              </div>
              <pre style={{ background: '#0f172a', color: '#e2e8f0', padding: 12, borderRadius: 8, overflowX: 'auto', fontSize: 12, maxHeight: 360 }}>
                {JSON.stringify(simRes, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
