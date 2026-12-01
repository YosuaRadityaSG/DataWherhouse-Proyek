import React, { useEffect, useMemo, useState } from 'react'
import { Plus, Search, Pencil, RefreshCw, MapPin, Package } from 'lucide-react'
import { api } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Modal, StatusBadge, EmptyRow, Kpi } from '../ui'

const EMPTY_FORM = {
  sku: '',
  nama_produk: '',
  kode_kategori: '',
  satuan_standar: 'PCS',
  berat_kg: '',
  status_aktif: 'AKTIF',
}

const SATUAN = ['PCS', 'BOX', 'DUS', 'KARTON', 'PALLET', 'KG', 'LITER', 'ROLL', 'UNIT', 'SET']

export default function ProductsPage({ onNavigate }) {
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [kategori, setKategori] = useState([])
  const [search, setSearch] = useState('')
  const [kat, setKat] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [modal, setModal] = useState(null) // null | 'create' | sku (edit)
  const [form, setForm] = useState(EMPTY_FORM)
  const [formError, setFormError] = useState('')
  const [saving, setSaving] = useState(false)

  const load = async (q = search, k = kat) => {
    setLoading(true)
    setError('')
    try {
      const res = await api.listProducts({ search: q, kategori: k, limit: 500 })
      setItems(res.items || [])
      setTotal(res.total || 0)
      setKategori(res.kategori || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  // Pencarian langsung saat mengetik (debounce 300 ms) — juga memuat data awal
  useEffect(() => {
    const t = setTimeout(() => load(search, kat), 300)
    return () => clearTimeout(t)
  }, [search, kat])

  const stats = useMemo(() => ({
    aktif: items.filter((i) => i.status_aktif === 'AKTIF').length,
    adaStok: items.filter((i) => i.stok_total > 0).length,
  }), [items])

  const openCreate = () => {
    setForm({ ...EMPTY_FORM, kode_kategori: kategori[0]?.kode_kategori || '' })
    setFormError('')
    setModal('create')
  }

  const openEdit = (p) => {
    setForm({
      sku: p.sku,
      nama_produk: p.nama_produk,
      kode_kategori: p.kode_kategori,
      satuan_standar: p.satuan_standar,
      berat_kg: p.berat_kg,
      status_aktif: p.status_aktif === 'AKTIF' ? 'AKTIF' : 'NONAKTIF',
    })
    setFormError('')
    setModal(p.sku)
  }

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setFormError('')
    try {
      const payload = { ...form, berat_kg: Number(String(form.berat_kg).replace(',', '.')), sku: form.sku || null }
      if (modal === 'create') {
        const res = await api.createProduct(payload)
        setNotice(`Produk ${res.sku} — ${form.nama_produk} berhasil ditambahkan. Jalankan ETL agar masuk ke Data Warehouse.`)
      } else {
        await api.updateProduct(modal, payload)
        setNotice(`Produk ${modal} berhasil diperbarui (perubahan berat/kategori akan tercatat sebagai versi SCD Tipe 6 setelah ETL).`)
      }
      setModal(null)
      load()
    } catch (err) {
      setFormError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Master Produk</h2>
          <p>Cari, tambah, dan ubah data barang titipan (tersimpan di CockroachDB &amp; ikut ETL ke DW)</p>
        </div>
        <div className="topbar-actions">
          <button className="btn btn-primary" onClick={openCreate}><Plus size={16} /> Tambah Produk</button>
        </div>
      </div>

      <Alert onClose={() => setError('')} title="Kendala:">{error}</Alert>
      <Alert kind="ok" onClose={() => setNotice('')}>{notice}</Alert>

      <div className="card-grid">
        <Kpi icon={Package} label="Hasil Pencarian" value={formatNumber(total)} sub="produk" />
        <Kpi label="Produk Aktif" value={formatNumber(stats.aktif)} tone="ok" />
        <Kpi label="Punya Stok di Gudang" value={formatNumber(stats.adaStok)} />
        <Kpi label="Kategori" value={formatNumber(kategori.length)} />
      </div>

      <div className="panel">
        <div className="filters-row">
          <div className="field grow">
            <label>Cari produk</label>
            <div className="input-icon">
              <Search size={15} />
              <input
                type="search"
                value={search}
                placeholder="Ketik SKU, nama produk, atau kategori..."
                onChange={(e) => setSearch(e.target.value)}
                autoFocus
              />
            </div>
          </div>
          <div className="field">
            <label>Kategori</label>
            <select value={kat} onChange={(e) => setKat(e.target.value)}>
              <option value="">Semua Kategori</option>
              {kategori.map((k) => (
                <option key={k.kode_kategori} value={k.kode_kategori}>{k.nama_kategori}</option>
              ))}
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
                <th>SKU</th>
                <th>Nama Produk</th>
                <th>Kategori</th>
                <th>Satuan</th>
                <th className="num">Berat / Satuan</th>
                <th className="num">Stok di Gudang</th>
                <th className="num">Jml Lokasi</th>
                <th>Status</th>
                <th>Aksi</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <EmptyRow colSpan={9} loading={loading} text={search ? `Tidak ada produk yang cocok dengan "${search}".` : 'Belum ada produk.'} />
              ) : (
                items.map((p) => (
                  <tr key={p.sku}>
                    <td><strong>{p.sku}</strong></td>
                    <td>{p.nama_produk}</td>
                    <td>{p.nama_kategori}</td>
                    <td>{p.satuan_standar}</td>
                    <td className="num">{formatNumber(p.berat_kg)} kg</td>
                    <td className="num">{formatNumber(p.stok_total)}</td>
                    <td className="num">{p.jumlah_lokasi}</td>
                    <td><StatusBadge value={p.status_aktif} /></td>
                    <td>
                      <div className="btn-group">
                        <button className="btn btn-sm" onClick={() => openEdit(p)}><Pencil size={13} /> Edit</button>
                        <button className="btn btn-sm" onClick={() => onNavigate(`stok/${encodeURIComponent(p.sku)}`)}>
                          <MapPin size={13} /> Lokasi
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {modal && (
        <Modal
          size="sm"
          title={modal === 'create' ? 'Tambah Produk Baru' : `Edit Produk ${modal}`}
          subtitle={modal === 'create' ? 'Kosongkan SKU agar dibuat otomatis (SKU-xxxx).' : 'SKU tidak dapat diubah.'}
          onClose={() => setModal(null)}
        >
          <form onSubmit={save}>
            {formError && <Alert>{formError}</Alert>}
            <div className="form-grid">
              <div className="field">
                <label>SKU</label>
                <input value={form.sku} onChange={set('sku')} placeholder="Otomatis" disabled={modal !== 'create'} />
              </div>
              <div className="field">
                <label>Status</label>
                <select value={form.status_aktif} onChange={set('status_aktif')}>
                  <option value="AKTIF">AKTIF</option>
                  <option value="NONAKTIF">NONAKTIF</option>
                </select>
              </div>
              <div className="field span-2">
                <label>Nama Produk *</label>
                <input value={form.nama_produk} onChange={set('nama_produk')} required minLength={2} placeholder="Contoh: Kardus Arsip Besar" />
              </div>
              <div className="field span-2">
                <label>Kategori *</label>
                <select value={form.kode_kategori} onChange={set('kode_kategori')} required>
                  <option value="">-- Pilih kategori --</option>
                  {kategori.map((k) => (
                    <option key={k.kode_kategori} value={k.kode_kategori}>{k.kode_kategori} — {k.nama_kategori}</option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Satuan Standar *</label>
                <select value={form.satuan_standar} onChange={set('satuan_standar')}>
                  {SATUAN.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Berat per Satuan (kg) *</label>
                <input type="number" min="0.001" step="0.001" value={form.berat_kg} onChange={set('berat_kg')} required placeholder="1.5" />
              </div>
            </div>
            <div className="modal-footer">
              <button type="button" className="btn" onClick={() => setModal(null)}>Batal</button>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? 'Menyimpan...' : modal === 'create' ? 'Simpan Produk' : 'Simpan Perubahan'}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
