import React, { useEffect, useMemo, useState } from 'react'
import { Plus, Search, Pencil, Trash2, Eye, RefreshCw, Download, Wallet, CalendarClock, FileSignature, TrendingUp } from 'lucide-react'
import { api } from '../api'
import { formatCurrency, formatNumber } from '../trxConfig'
import { Alert, Modal, Kpi, StatusBadge, EmptyRow, ProgressBar } from '../ui'

const DEFAULT_TARIF = 30000000

function todayIso() {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

function formatDate(iso) {
  if (!iso) return '-'
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' })
}

function addMonthsDate(iso, months) {
  const [y, m, d] = iso.split('-').map(Number)
  const target = new Date(y, m - 1 + Number(months), 1)
  const lastDay = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate()
  target.setDate(Math.min(d, lastDay))
  return `${target.getFullYear()}-${String(target.getMonth() + 1).padStart(2, '0')}-${String(target.getDate()).padStart(2, '0')}`
}

function addMonthsIso(iso, months) {
  if (!iso || !months) return ''
  const [y, m, d] = addMonthsDate(iso, months).split('-').map(Number)
  const prev = new Date(y, m - 1, d - 1)
  return `${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, '0')}-${String(prev.getDate()).padStart(2, '0')}`
}

function billingMonths(startIso, endIso) {
  let m = 0
  while (addMonthsDate(startIso, m) <= endIso && m < 600) m += 1
  return m
}

function sisaLabel(c) {
  if (c.status_masa === 'BELUM MULAI') return `Mulai ${formatDate(c.tanggal_mulai)}`
  if (c.status_masa === 'BERAKHIR') return `Berakhir ${Math.abs(c.sisa_hari)} hari lalu`
  if (c.status_masa === 'DIBATALKAN') return 'Dibatalkan'
  return `${formatNumber(c.sisa_hari)} hari lagi`
}

const EMPTY = {
  no_kontrak: '',
  kode_customer: '',
  kode_warehouse: '',
  tanggal_mulai: todayIso(),
  mode: 'durasi',
  durasi_bulan: 12,
  tanggal_selesai: '',
  tarif_bulanan: DEFAULT_TARIF,
  kapasitas_unit: 1000,
  status_kontrak: 'AKTIF',
  catatan: '',
}

export default function ContractsPage() {
  const [data, setData] = useState(null)
  const [masters, setMasters] = useState(null)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [modal, setModal] = useState(null) // 'create' | id
  const [form, setForm] = useState(EMPTY)
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)
  const [detail, setDetail] = useState(null)

  const load = async (q = search, st = status) => {
    setLoading(true)
    setError('')
    try {
      setData(await api.listContracts({ search: q, status: st }))
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    api.getOltpMasters().then(setMasters).catch(() => {})
  }, [])

  useEffect(() => {
    const t = setTimeout(() => load(search, status), 300)
    return () => clearTimeout(t)
  }, [search, status])

  const s = data?.summary
  const items = data?.items || []

  // Pratinjau biaya di form (selaras dengan rumus _billing_months di backend)
  const preview = useMemo(() => {
    const tarif = Number(form.tarif_bulanan) || 0
    const end = form.mode === 'durasi' ? addMonthsIso(form.tanggal_mulai, form.durasi_bulan) : form.tanggal_selesai
    let months = 0
    if (form.tanggal_mulai && end && end >= form.tanggal_mulai) {
      months = form.mode === 'durasi' ? (Number(form.durasi_bulan) || 0) : billingMonths(form.tanggal_mulai, end)
    }
    return { end, months, total: tarif * months, tarif }
  }, [form])

  const openCreate = () => {
    setForm({ ...EMPTY, tanggal_mulai: todayIso() })
    setFormError('')
    setModal('create')
  }

  const openEdit = (c) => {
    setForm({
      no_kontrak: c.no_kontrak,
      kode_customer: c.kode_customer,
      kode_warehouse: c.kode_warehouse,
      tanggal_mulai: c.tanggal_mulai,
      mode: 'tanggal',
      durasi_bulan: c.durasi_bulan,
      tanggal_selesai: c.tanggal_selesai,
      tarif_bulanan: c.tarif_bulanan,
      kapasitas_unit: c.kapasitas_unit,
      status_kontrak: c.status_kontrak === 'DIBATALKAN' ? 'DIBATALKAN' : 'AKTIF',
      catatan: c.catatan || '',
    })
    setFormError('')
    setModal(c.id)
  }

  const openDetail = async (id) => {
    try {
      setDetail(await api.getContract(id))
    } catch (e) {
      setError(e.message)
    }
  }

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setFormError('')
    const payload = {
      no_kontrak: form.no_kontrak || null,
      kode_customer: form.kode_customer,
      kode_warehouse: form.kode_warehouse,
      tanggal_mulai: form.tanggal_mulai,
      tanggal_selesai: form.mode === 'tanggal' ? form.tanggal_selesai : null,
      durasi_bulan: form.mode === 'durasi' ? Number(form.durasi_bulan) : null,
      tarif_bulanan: Number(form.tarif_bulanan),
      kapasitas_unit: Number(form.kapasitas_unit) || 0,
      status_kontrak: form.status_kontrak,
      catatan: form.catatan || null,
    }
    try {
      if (modal === 'create') {
        const res = await api.createContract(payload)
        setNotice(`Kontrak ${res.no_kontrak} tersimpan: ${formatCurrency(res.tarif_bulanan)}/bulan selama ${res.durasi_bulan} bulan (s.d. ${formatDate(res.tanggal_selesai)}).`)
      } else {
        const res = await api.updateContract(modal, payload)
        setNotice(`Kontrak ${res.no_kontrak} diperbarui.`)
      }
      setModal(null)
      load()
    } catch (err) {
      setFormError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const remove = async (c) => {
    if (!window.confirm(`Hapus kontrak ${c.no_kontrak} (${c.nama_customer})?`)) return
    try {
      await api.deleteContract(c.id)
      setNotice(`Kontrak ${c.no_kontrak} dihapus.`)
      load()
    } catch (e) {
      setError(e.message)
    }
  }

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Kontrak &amp; Biaya Jasa Penyimpanan</h2>
          <p>Tarif sewa ruang gudang per bulan (standar {formatCurrency(DEFAULT_TARIF)}/bulan), masa berlaku kontrak, dan jadwal tagihan</p>
        </div>
        <div className="topbar-actions">
          <a className="btn" href={api.exportContractsCsvUrl({ search, status })} download="kontrak_penyimpanan.csv">
            <Download size={15} /> Export CSV
          </a>
          <button className="btn btn-primary" onClick={openCreate}><Plus size={16} /> Kontrak Baru</button>
        </div>
      </div>

      <Alert onClose={() => setError('')} title="Kendala:">{error}</Alert>
      <Alert kind="ok" onClose={() => setNotice('')}>{notice}</Alert>

      <div className="card-grid">
        <Kpi icon={FileSignature} label="Kontrak Berjalan" value={formatNumber(s?.kontrak_aktif || 0)} sub={`${formatNumber(s?.kapasitas_dikontrak || 0)} unit ruang dikontrak`} />
        <Kpi icon={Wallet} label="Pendapatan Sewa / Bulan" value={formatCurrency(s?.pendapatan_bulanan || 0)} small tone="ok" />
        <Kpi icon={TrendingUp} label="Nilai Kontrak Berjalan" value={formatCurrency(s?.total_nilai_aktif || 0)} small sub={`Sisa belum jatuh tempo ${formatCurrency(s?.sisa_nilai_aktif || 0)}`} />
        <Kpi icon={CalendarClock} label="Segera Berakhir (≤ 30 hari)" value={formatNumber(s?.segera_berakhir || 0)} tone={(s?.segera_berakhir || 0) > 0 ? 'warn' : undefined} sub={`${s?.berakhir || 0} kontrak sudah berakhir`} />
      </div>

      <div className="panel">
        <div className="filters-row">
          <div className="field grow">
            <label>Cari kontrak</label>
            <div className="input-icon">
              <Search size={15} />
              <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="No. kontrak, customer, gudang..." />
            </div>
          </div>
          <div className="field">
            <label>Status masa berlaku</label>
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Semua</option>
              {['AKTIF', 'SEGERA BERAKHIR', 'BELUM MULAI', 'BERAKHIR', 'DIBATALKAN'].map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
          </div>
          <button className="btn" onClick={() => load()} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Kontrak &amp; Customer</th>
                <th>Gudang &amp; Ruang</th>
                <th>Masa Berlaku / Sampai Kapan</th>
                <th className="num">Biaya Sewa</th>
                <th style={{ minWidth: 130 }}>Sudah Jatuh Tempo</th>
                <th>Status</th>
                <th>Aksi</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <EmptyRow colSpan={7} loading={loading} text="Belum ada kontrak. Klik “Kontrak Baru” untuk menambahkan." />
              ) : items.map((c) => (
                <tr key={c.id}>
                  <td>
                    <strong>{c.no_kontrak}</strong>
                    <div style={{ fontSize: 12, maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis' }} title={c.nama_customer}>{c.nama_customer} <span className="muted">· {c.kode_customer}</span></div>
                  </td>
                  <td><span title={c.nama_warehouse}>{c.kode_warehouse}</span><div className="muted" style={{ fontSize: 12 }}>{formatNumber(c.kapasitas_unit)} unit ruang</div></td>
                  <td>
                    {formatDate(c.tanggal_mulai)} – {formatDate(c.tanggal_selesai)}
                    <div style={{ fontSize: 12, fontWeight: 600, color: c.status_masa === 'SEGERA BERAKHIR' ? 'var(--warning)' : 'var(--text-muted)' }}>{sisaLabel(c)}</div>
                  </td>
                  <td className="num">
                    <strong>{formatCurrency(c.total_nilai)}</strong>
                    <div className="muted" style={{ fontSize: 12 }}>{formatCurrency(c.tarif_bulanan)} × {c.durasi_bulan} bln</div>
                  </td>
                  <td>
                    <div style={{ fontSize: 12, marginBottom: 3 }}>{formatCurrency(c.tagihan_berjalan)} · {c.bulan_berjalan}/{c.durasi_bulan} bln</div>
                    <ProgressBar neutral pct={c.durasi_bulan ? (c.bulan_berjalan / c.durasi_bulan) * 100 : 0} />
                  </td>
                  <td><StatusBadge value={c.status_masa} /></td>
                  <td>
                    <div className="btn-group">
                      <button className="btn btn-sm" title="Detail & jadwal tagihan" onClick={() => openDetail(c.id)}><Eye size={13} /></button>
                      <button className="btn btn-sm" title="Edit" onClick={() => openEdit(c)}><Pencil size={13} /></button>
                      <button className="btn btn-sm btn-danger" title="Hapus" onClick={() => remove(c)}><Trash2 size={13} /></button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {modal && (
        <Modal
          size="sm"
          title={modal === 'create' ? 'Kontrak Penyimpanan Baru' : `Edit Kontrak ${form.no_kontrak}`}
          subtitle="Biaya dihitung per bulan berjalan sejak tanggal mulai."
          onClose={() => setModal(null)}
        >
          <form onSubmit={save}>
            {formError && <Alert>{formError}</Alert>}
            <div className="form-grid">
              <div className="field span-2">
                <label>Customer / Penitip *</label>
                <select value={form.kode_customer} onChange={set('kode_customer')} required>
                  <option value="">-- Pilih customer --</option>
                  {(masters?.customer || []).map((c) => (
                    <option key={c.kode_customer} value={c.kode_customer}>{c.kode_customer} — {c.nama_customer}</option>
                  ))}
                </select>
              </div>
              <div className="field span-2">
                <label>Gudang *</label>
                <select value={form.kode_warehouse} onChange={set('kode_warehouse')} required>
                  <option value="">-- Pilih gudang --</option>
                  {(masters?.warehouses || []).map((w) => (
                    <option key={w.kode_warehouse} value={w.kode_warehouse}>{w.kode_warehouse} — {w.nama_warehouse} (kap. {formatNumber(w.kapasitas_total)} unit)</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>No. Kontrak</label>
                <input value={form.no_kontrak} onChange={set('no_kontrak')} placeholder="Otomatis" disabled={modal !== 'create'} />
              </div>
              <div className="field">
                <label>Tanggal Mulai *</label>
                <input type="date" value={form.tanggal_mulai} onChange={set('tanggal_mulai')} required />
              </div>
              <div className="field">
                <label>Tentukan akhir kontrak</label>
                <select value={form.mode} onChange={set('mode')}>
                  <option value="durasi">Berdasarkan durasi (bulan)</option>
                  <option value="tanggal">Pilih tanggal selesai</option>
                </select>
              </div>
              {form.mode === 'durasi' ? (
                <div className="field">
                  <label>Durasi (bulan) *</label>
                  <input type="number" min="1" max="120" value={form.durasi_bulan} onChange={set('durasi_bulan')} required />
                </div>
              ) : (
                <div className="field">
                  <label>Tanggal Selesai *</label>
                  <input type="date" value={form.tanggal_selesai} min={form.tanggal_mulai} onChange={set('tanggal_selesai')} required />
                </div>
              )}
              <div className="field">
                <label>Tarif per Bulan (Rp) *</label>
                <input type="number" min="1" step="1000" value={form.tarif_bulanan} onChange={set('tarif_bulanan')} required />
                <span className="hint">Standar {formatCurrency(DEFAULT_TARIF)}</span>
              </div>
              <div className="field">
                <label>Ruang Dialokasikan (unit)</label>
                <input type="number" min="0" value={form.kapasitas_unit} onChange={set('kapasitas_unit')} />
              </div>
              <div className="field">
                <label>Status</label>
                <select value={form.status_kontrak} onChange={set('status_kontrak')}>
                  <option value="AKTIF">AKTIF</option>
                  <option value="DIBATALKAN">DIBATALKAN</option>
                </select>
              </div>
              <div className="field span-2">
                <label>Catatan</label>
                <textarea rows={2} value={form.catatan} onChange={set('catatan')} placeholder="Opsional" />
              </div>
            </div>

            <div className="alert info" style={{ marginTop: 14, marginBottom: 0, display: 'block' }}>
              <strong>Ringkasan biaya:</strong> {formatCurrency(preview.tarif)} × {preview.months} bulan ={' '}
              <strong>{formatCurrency(preview.total)}</strong>
              {preview.end && <> · berlaku sampai <strong>{formatDate(preview.end)}</strong></>}
            </div>

            <div className="modal-footer">
              <button type="button" className="btn" onClick={() => setModal(null)}>Batal</button>
              <button type="submit" className="btn btn-primary" disabled={saving}>{saving ? 'Menyimpan...' : 'Simpan Kontrak'}</button>
            </div>
          </form>
        </Modal>
      )}

      {detail && (
        <Modal title={`Kontrak ${detail.no_kontrak}`} subtitle={`${detail.nama_customer} · ${detail.nama_warehouse}`} onClose={() => setDetail(null)}>
          <div className="kv" style={{ marginBottom: 16 }}>
            <div><span>Status</span><strong><StatusBadge value={detail.status_masa} /></strong></div>
            <div><span>Mulai</span><strong>{formatDate(detail.tanggal_mulai)}</strong></div>
            <div><span>Berakhir</span><strong>{formatDate(detail.tanggal_selesai)}</strong></div>
            <div><span>Sisa waktu</span><strong>{sisaLabel(detail)}</strong></div>
            <div><span>Tarif / bulan</span><strong>{formatCurrency(detail.tarif_bulanan)}</strong></div>
            <div><span>Durasi</span><strong>{detail.durasi_bulan} bulan</strong></div>
            <div><span>Total nilai kontrak</span><strong>{formatCurrency(detail.total_nilai)}</strong></div>
            <div><span>Sudah jatuh tempo</span><strong>{formatCurrency(detail.tagihan_berjalan)}</strong></div>
            <div><span>Sisa nilai</span><strong>{formatCurrency(detail.sisa_nilai)}</strong></div>
            <div><span>Ruang dialokasikan</span><strong>{formatNumber(detail.kapasitas_unit)} unit</strong></div>
          </div>
          <h4 className="section-title">Jadwal Tagihan Bulanan</h4>
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: 'auto' }}>
            <table>
              <thead>
                <tr><th>Periode</th><th>Masa Sewa</th><th>Jatuh Tempo</th><th className="num">Nominal</th><th>Status</th></tr>
              </thead>
              <tbody>
                {detail.jadwal_tagihan.map((j) => (
                  <tr key={j.periode_ke}>
                    <td>Bulan ke-{j.periode_ke}</td>
                    <td>{formatDate(j.mulai)} – {formatDate(j.selesai)}</td>
                    <td>{formatDate(j.jatuh_tempo)}</td>
                    <td className="num">{formatCurrency(j.nominal)}</td>
                    <td><StatusBadge value={j.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Modal>
      )}
    </div>
  )
}
