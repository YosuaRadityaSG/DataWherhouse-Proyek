import React, { useEffect, useState } from 'react'
import { ClipboardCheck, History, Save } from 'lucide-react'
import { api } from '../api'
import { Alert, Modal, StatusBadge, CheckIcon, toneOf } from '../ui'

/** Menampilkan hasil pengecekan otomatis (header + tiap baris barang). */
export function CheckResult({ result, compact }) {
  if (!result) return null
  const s = result.summary
  return (
    <div>
      <div className={`check-banner ${toneOf(result.status)}`}>
        <CheckIcon status={result.status === 'LOLOS' ? 'OK' : result.status === 'GAGAL' ? 'FAIL' : 'WARN'} size={22} />
        <div>
          <strong>Hasil cek otomatis: {result.status}</strong>
          <div style={{ fontSize: 12 }}>
            {result.status === 'LOLOS' && 'Semua data barang sesuai master, stok, dan kapasitas.'}
            {result.status === 'PERLU PERHATIAN' && 'Tidak ada kesalahan fatal, tetapi ada data yang perlu diperiksa ulang.'}
            {result.status === 'GAGAL' && `${s.item_bermasalah} dari ${s.item_total} baris barang bermasalah — periksa fisik barang & perbaiki data.`}
          </div>
        </div>
        <div className="counts">
          <span className="badge ok">{s.ok} OK</span>
          <span className="badge warn">{s.warn} Peringatan</span>
          <span className="badge err">{s.fail} Gagal</span>
        </div>
      </div>

      <h4 className="section-title">Dokumen</h4>
      <ul className="check-list" style={{ marginBottom: 14 }}>
        {result.header_checks
          .filter((c) => !compact || c.status !== 'OK')
          .map((c, i) => (
            <li key={i}>
              <CheckIcon status={c.status} />
              <span className="lbl">{c.label}</span>
              <span>{c.pesan}</span>
            </li>
          ))}
        {compact && result.header_checks.every((c) => c.status === 'OK') && (
          <li><CheckIcon status="OK" /><span>Data dokumen lengkap &amp; valid.</span></li>
        )}
      </ul>

      <h4 className="section-title">Barang ({result.items.length} baris)</h4>
      {result.items.map((it) => (
        <div key={it.line_no} className={`check-item ${toneOf(it.status === 'OK' ? 'OK' : it.status)}`}>
          <div className="check-item-head">
            <StatusBadge value={it.status} label={it.status === 'OK' ? 'SESUAI' : it.status === 'WARN' ? 'PERHATIAN' : 'BERMASALAH'} />
            <strong>#{it.line_no} {it.sku}</strong>
            <span className="muted">{it.nama_produk}</span>
            <span className="muted">· {it.kode_lokasi} · qty {String(it.qty ?? '-')} {it.satuan || ''}</span>
          </div>
          <ul className="check-list">
            {it.checks
              .filter((c) => !compact || c.status !== 'OK')
              .map((c, i) => (
                <li key={i}>
                  <CheckIcon status={c.status} />
                  <span className="lbl">{c.label}</span>
                  <span>{c.pesan}</span>
                </li>
              ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

/** Modal pengecekan barang untuk transaksi tersimpan: hasil otomatis + form verifikasi petugas + riwayat. */
export default function CheckModal({ trxType, headerId, label, onClose, onSaved }) {
  const [result, setResult] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [petugas, setPetugas] = useState(() => {
    try { return localStorage.getItem('cek_petugas') || '' } catch { return '' }
  })
  const [catatan, setCatatan] = useState('')
  const [lines, setLines] = useState({})

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const res = await api.getTransactionCheck(trxType, headerId)
      setResult(res)
      const init = {}
      res.items.forEach((it) => {
        init[it.line_no] = { sesuai: it.status !== 'FAIL', qty_diperiksa: String(it.qty ?? ''), catatan: '' }
      })
      setLines(init)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [trxType, headerId])

  const allOk = Object.values(lines).every((l) => l.sesuai)

  const submit = async (hasil) => {
    if (!petugas.trim()) {
      setError('Isi nama petugas pemeriksa terlebih dahulu.')
      return
    }
    setSaving(true)
    setError('')
    try {
      try { localStorage.setItem('cek_petugas', petugas.trim()) } catch { /* abaikan */ }
      const res = await api.submitTransactionCheck(trxType, headerId, {
        hasil,
        diperiksa_oleh: petugas.trim(),
        catatan: catatan || null,
        items: Object.entries(lines).map(([line_no, l]) => ({ line_no: Number(line_no), ...l })),
      })
      setResult(res)
      setCatatan('')
      onSaved?.(hasil)
    } catch (e) {
      setError(e.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      title={<span style={{ display: 'flex', alignItems: 'center', gap: 8 }}><ClipboardCheck size={18} /> Pengecekan Barang</span>}
      subtitle={label}
      onClose={onClose}
    >
      <Alert onClose={() => setError('')}>{error}</Alert>
      {loading && <p className="muted">Menjalankan pengecekan...</p>}
      {result && (
        <>
          <CheckResult result={result} />

          <div className="panel" style={{ background: 'var(--surface-alt)', marginTop: 8 }}>
            <div className="panel-header" style={{ marginBottom: 10 }}>
              <h3><Save size={16} /> Verifikasi Fisik oleh Petugas</h3>
            </div>
            <div className="table-wrap" style={{ marginBottom: 12, background: '#fff' }}>
              <table>
                <thead>
                  <tr><th>#</th><th>Barang</th><th>Qty Dokumen</th><th>Qty Dihitung</th><th>Sesuai?</th><th>Catatan</th></tr>
                </thead>
                <tbody>
                  {result.items.map((it) => {
                    const l = lines[it.line_no] || {}
                    const upd = (patch) => setLines({ ...lines, [it.line_no]: { ...l, ...patch } })
                    return (
                      <tr key={it.line_no}>
                        <td>{it.line_no}</td>
                        <td>{it.sku}<div className="muted" style={{ fontSize: 12 }}>{it.kode_lokasi}</div></td>
                        <td>{String(it.qty ?? '-')}</td>
                        <td style={{ width: 120 }}>
                          <input
                            value={l.qty_diperiksa ?? ''}
                            onChange={(e) => {
                              const raw = e.target.value
                              const trimmed = raw.trim()
                              const qtyStr = String(it.qty ?? '').trim()
                              const sameNum = trimmed !== '' && qtyStr !== '' && !Number.isNaN(Number(trimmed)) && !Number.isNaN(Number(qtyStr)) && Number(trimmed) === Number(qtyStr)
                              upd({ qty_diperiksa: raw, sesuai: sameNum || (trimmed !== '' && trimmed === qtyStr) })
                            }}
                          />
                        </td>
                        <td>
                          <label className="toggle">
                            <input type="checkbox" checked={!!l.sesuai} onChange={(e) => upd({ sesuai: e.target.checked })} />
                            {l.sesuai ? 'Sesuai' : 'Tidak'}
                          </label>
                        </td>
                        <td style={{ minWidth: 180 }}>
                          <input value={l.catatan || ''} placeholder="Opsional" onChange={(e) => upd({ catatan: e.target.value })} />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <div className="form-grid">
              <div className="field">
                <label>Nama Petugas Pemeriksa *</label>
                <input value={petugas} onChange={(e) => setPetugas(e.target.value)} placeholder="Nama petugas" />
              </div>
              <div className="field span-2">
                <label>Catatan Pemeriksaan</label>
                <input value={catatan} onChange={(e) => setCatatan(e.target.value)} placeholder="Contoh: kemasan penyok 1 dus" />
              </div>
            </div>
            <div className="modal-footer" style={{ borderTop: 0, paddingTop: 0 }}>
              <button className="btn btn-danger" disabled={saving} onClick={() => submit('TIDAK_SESUAI')}>Tandai TIDAK SESUAI</button>
              <button className="btn btn-success" disabled={saving || !allOk} title={allOk ? '' : 'Ada baris yang ditandai tidak sesuai'} onClick={() => submit('SESUAI')}>
                {saving ? 'Menyimpan...' : 'Tandai SESUAI'}
              </button>
            </div>
          </div>

          <h4 className="section-title" style={{ display: 'flex', alignItems: 'center', gap: 6 }}><History size={15} /> Riwayat Pemeriksaan</h4>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Waktu</th><th>Petugas</th><th>Hasil Petugas</th><th>Cek Otomatis</th><th>Catatan</th></tr>
              </thead>
              <tbody>
                {(result.riwayat || []).length === 0 ? (
                  <tr><td colSpan={5} className="empty-cell">Transaksi ini belum pernah diperiksa.</td></tr>
                ) : result.riwayat.map((r) => (
                  <tr key={r.id}>
                    <td>{new Date(r.diperiksa_at).toLocaleString('id-ID')}</td>
                    <td>{r.diperiksa_oleh}</td>
                    <td><StatusBadge value={r.hasil} /></td>
                    <td><StatusBadge value={r.hasil_otomatis} /></td>
                    <td className="wrap">{r.catatan || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Modal>
  )
}
