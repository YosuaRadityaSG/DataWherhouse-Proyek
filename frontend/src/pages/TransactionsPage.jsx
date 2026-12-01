import React, { useEffect, useState } from 'react'
import { Plus, Pencil, Trash2, Search, RefreshCw, AlertTriangle, ClipboardCheck, ShieldCheck } from 'lucide-react'
import { api } from '../api'
import { TRX_META } from '../trxConfig'
import { Alert, Modal, StatusBadge, EmptyRow } from '../ui'
import CheckModal, { CheckResult } from '../components/CheckPanel'

function todayIso() {
  const d = new Date()
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10)
}

function MasterOrTextInput({ field, value, onChange, masters, manualMode }) {
  if (manualMode || !field.type || !masters) {
    return (
      <input
        type="text"
        value={value ?? ''}
        placeholder={field.placeholder || ''}
        onChange={(e) => onChange(e.target.value)}
      />
    )
  }

  let options = []
  if (field.type === 'warehouse') {
    options = (masters.warehouses || []).map((w) => ({ value: w.kode_warehouse, label: `${w.kode_warehouse} — ${w.nama_warehouse}` }))
  } else if (field.type === 'location') {
    options = (masters.lokasi || []).map((l) => ({ value: l.kode_lokasi, label: `${l.kode_lokasi} (${l.kode_warehouse} / ${l.zona})` }))
  } else if (field.type === 'product') {
    options = (masters.produk || []).map((p) => ({ value: p.sku, label: `${p.sku} — ${p.nama_produk}` }))
  } else if (field.type === 'supplier') {
    options = (masters.supplier || []).map((s) => ({ value: s.kode_supplier, label: `${s.kode_supplier} — ${s.nama_supplier}` }))
  } else if (field.type === 'customer') {
    options = (masters.customer || []).map((c) => ({ value: c.kode_customer, label: `${c.kode_customer} — ${c.nama_customer}` }))
  } else if (field.type === 'employee') {
    options = (masters.karyawan || []).map((e) => ({ value: e.kode_karyawan, label: `${e.kode_karyawan} — ${e.nama_karyawan}` }))
  } else if (field.type === 'vehicle') {
    options = (masters.kendaraan || []).map((v) => ({ value: v.kode_kendaraan, label: `${v.kode_kendaraan} — ${v.no_plat}` }))
  } else if (field.type === 'driver') {
    options = (masters.driver || []).map((d) => ({ value: d.kode_driver, label: `${d.kode_driver} — ${d.nama_driver}` }))
  }

  const known = options.some((o) => o.value === value)
  return (
    <select value={value ?? ''} onChange={(e) => onChange(e.target.value)}>
      <option value="">-- Pilih {field.label} --</option>
      {value && !known && <option value={value}>{value} (tidak terdaftar)</option>}
      {options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  )
}

const CEK_LABEL = { SESUAI: 'SESUAI', TIDAK_SESUAI: 'TIDAK SESUAI' }

export default function TransactionsPage({ trxType }) {
  const meta = TRX_META[trxType]
  const [items, setItems] = useState([])
  const [total, setTotal] = useState(0)
  const [search, setSearch] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [page, setPage] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [masters, setMasters] = useState(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [manualMode, setManualMode] = useState(false)
  const [headerForm, setHeaderForm] = useState({})
  const [detailRows, setDetailRows] = useState([{}])
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState('')
  const [preview, setPreview] = useState(null)
  const [checking, setChecking] = useState(false)

  const [checkTarget, setCheckTarget] = useState(null)

  const limit = 20

  const loadData = async (pageIdx = page, q = search, wh = warehouse) => {
    setLoading(true)
    setError('')
    try {
      const [listRes, mRes] = await Promise.all([
        api.listTransactions(trxType, { search: q, warehouse: wh, limit, offset: pageIdx * limit }),
        masters ? Promise.resolve(masters) : api.getOltpMasters().catch(() => null),
      ])
      setItems(listRes.items || [])
      setTotal(listRes.total || 0)
      if (mRes) setMasters(mRes)
    } catch (e) {
      setError(e.message)
      setItems([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setPage(0)
    setSearch('')
    setWarehouse('')
    setNotice('')
    loadData(0, '', '')
  }, [trxType])

  const emptyDetail = (lineNo) => {
    const row = { line_no: lineNo }
    meta.detailFields.forEach((f) => { row[f.name] = f.name === 'satuan' ? 'PCS' : '' })
    return row
  }

  const openCreateModal = () => {
    const today = todayIso()
    const initialHeader = {}
    meta.headerFields.forEach((f) => {
      if (f.name.includes('tanggal')) initialHeader[f.name] = today
      else if (f.name === 'no_dokumen') initialHeader[f.name] = `${trxType.slice(0, 3).toUpperCase()}-MANUAL-${Date.now().toString().slice(-5)}`
      else initialHeader[f.name] = ''
    })
    setEditingId(null)
    setManualMode(false)
    setHeaderForm(initialHeader)
    setDetailRows([emptyDetail(1)])
    setPreview(null)
    setFormError('')
    setModalOpen(true)
  }

  const openEditModal = async (id) => {
    setError('')
    try {
      const res = await api.getTransaction(trxType, id)
      setEditingId(id)
      setManualMode(false)
      setHeaderForm(res.header || {})
      setDetailRows(res.details && res.details.length > 0 ? res.details : [emptyDetail(1)])
      setPreview(null)
      setFormError('')
      setModalOpen(true)
    } catch (e) {
      setError(e.message)
    }
  }

  const buildPayload = () => ({
    header: headerForm,
    details: detailRows.map((d, idx) => ({ ...d, line_no: idx + 1 })),
  })

  const runPreviewCheck = async () => {
    setChecking(true)
    setFormError('')
    try {
      setPreview(await api.previewCheck(trxType, buildPayload(), editingId))
    } catch (e) {
      setFormError(e.message)
    } finally {
      setChecking(false)
    }
  }

  const handleSave = async (e) => {
    e.preventDefault()
    setSaving(true)
    setFormError('')
    setNotice('')
    try {
      if (editingId) {
        await api.updateTransaction(trxType, editingId, buildPayload())
        setNotice(`Transaksi ${headerForm.no_dokumen || editingId} berhasil diperbarui di CockroachDB.`)
      } else {
        await api.createTransaction(trxType, buildPayload())
        setNotice(`Transaksi ${headerForm.no_dokumen || 'baru'} berhasil disimpan ke CockroachDB.`)
      }
      setModalOpen(false)
      loadData(page)
    } catch (err) {
      setFormError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async (id, noDok) => {
    if (!window.confirm(`Soft-delete transaksi ${noDok || id} dari CockroachDB?`)) return
    setError('')
    try {
      await api.deleteTransaction(trxType, id)
      setNotice(`Transaksi ${noDok || id} ditandai is_deleted=true (akan ditarik pada ETL berikutnya).`)
      loadData(page)
    } catch (e) {
      setError(e.message)
    }
  }

  const updateHeader = (name, val) => {
    setHeaderForm({ ...headerForm, [name]: val })
    // Saat gudang berubah di mode dropdown, bersihkan pilihan lokasi rak yang bukan milik gudang baru
    if (name === meta.whCol && !manualMode && masters && val) {
      const validLocs = new Set((masters.lokasi || []).filter((l) => l.kode_warehouse === val).map((l) => l.kode_lokasi))
      const locField = meta.detailFields.find((f) => f.type === 'location')?.name
      if (locField) {
        setDetailRows((rows) =>
          rows.map((r) => (r[locField] && !validLocs.has(r[locField]) ? { ...r, [locField]: '' } : r))
        )
      }
    }
    setPreview(null)
  }

  const updateDetail = (idx, name, val) => {
    const copy = [...detailRows]
    copy[idx] = { ...copy[idx], [name]: val }
    // Isi satuan & nama produk otomatis saat SKU dipilih
    if (name === 'sku' && masters && !manualMode) {
      const prod = (masters.produk || []).find((p) => p.sku === val)
      if (prod) {
        if ('satuan' in copy[idx]) copy[idx].satuan = prod.satuan_standar
        if (meta.detailFields.some((f) => f.name === 'nama_produk_input')) copy[idx].nama_produk_input = prod.nama_produk
      }
    }
    setDetailRows(copy)
    setPreview(null)
  }

  const filteredLocations = (masters && headerForm[meta.whCol] && !manualMode)
    ? { ...masters, lokasi: (masters.lokasi || []).filter((l) => l.kode_warehouse === headerForm[meta.whCol]) }
    : masters

  const goPage = (p) => { setPage(p); loadData(p) }

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>{meta.label}</h2>
          <p>Transaksi OLTP CockroachDB — tambah, ubah, hapus, dan cek fisik barang per dokumen</p>
        </div>
        <div className="topbar-actions">
          <button className="btn btn-primary" onClick={openCreateModal}>
            <Plus size={16} /> Tambah Transaksi
          </button>
        </div>
      </div>

      <Alert onClose={() => setError('')} title="Kendala koneksi / request OLTP:">{error}</Alert>
      <Alert kind="ok" onClose={() => setNotice('')}>{notice}</Alert>

      <div className="panel">
        <form className="filters-row" onSubmit={(e) => { e.preventDefault(); goPage(0) }}>
          <div className="field grow">
            <label>Cari No. Dokumen / Catatan</label>
            <div className="input-icon">
              <Search size={15} />
              <input type="search" value={search} placeholder="Contoh: INB-2026 atau catatan..." onChange={(e) => setSearch(e.target.value)} />
            </div>
          </div>
          <div className="field">
            <label>Gudang</label>
            <select value={warehouse} onChange={(e) => { setWarehouse(e.target.value); setPage(0); loadData(0, search, e.target.value) }}>
              <option value="">Semua Gudang</option>
              {(masters?.warehouses || []).map((w) => (
                <option key={w.kode_warehouse} value={w.kode_warehouse}>{w.kode_warehouse} — {w.kota}</option>
              ))}
            </select>
          </div>
          <button type="submit" className="btn btn-primary" disabled={loading}>
            <Search size={15} /> Cari
          </button>
          <button type="button" className="btn" onClick={() => loadData(page)} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh
          </button>
        </form>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>No. Dokumen</th>
                <th>Tanggal</th>
                <th>Gudang</th>
                <th>Status</th>
                <th className="num">Item</th>
                <th>Cek Barang</th>
                <th>Diperbarui</th>
                <th>Aksi</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <EmptyRow colSpan={8} loading={loading} text="Belum ada data atau CockroachDB belum terkoneksi." />
              ) : (
                items.map((row) => (
                  <tr key={row.id}>
                    <td><strong>{row.no_dokumen || <em style={{ color: 'var(--danger)' }}>(kosong)</em>}</strong></td>
                    <td>{row[meta.dateCol] || <em style={{ color: 'var(--danger)' }}>(kosong)</em>}</td>
                    <td>{row[meta.whCol] || '-'}</td>
                    <td><span className="badge">{row[meta.statusCol] || '-'}</span></td>
                    <td className="num">{row.item_count}</td>
                    <td>
                      {row.cek_hasil ? (
                        <span title={`Oleh ${row.cek_oleh} • ${new Date(row.cek_at).toLocaleString('id-ID')}`}>
                          <StatusBadge value={row.cek_hasil} label={CEK_LABEL[row.cek_hasil]} />
                        </span>
                      ) : (
                        <span className="badge muted">Belum dicek</span>
                      )}
                    </td>
                    <td className="muted">{row.updated_at ? new Date(row.updated_at).toLocaleString('id-ID') : '-'}</td>
                    <td>
                      <div className="btn-group">
                        <button className="btn btn-sm btn-success" onClick={() => setCheckTarget(row)} title="Cek barang">
                          <ClipboardCheck size={13} /> Cek
                        </button>
                        <button className="btn btn-sm" onClick={() => openEditModal(row.id)} title="Edit">
                          <Pencil size={13} /> Edit
                        </button>
                        <button className="btn btn-sm btn-danger btn-icon" onClick={() => handleDelete(row.id, row.no_dokumen)} title="Hapus">
                          <Trash2 size={13} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="pagination">
          <span>
            Menampilkan {total ? page * limit + 1 : 0}–{page * limit + items.length} dari {total} transaksi aktif
          </span>
          <div className="btn-group">
            <button className="btn btn-sm" disabled={page === 0 || loading} onClick={() => goPage(page - 1)}>Sebelumnya</button>
            <span style={{ alignSelf: 'center', padding: '0 6px' }}>Hal. {page + 1} / {Math.max(1, Math.ceil(total / limit))}</span>
            <button className="btn btn-sm" disabled={(page + 1) * limit >= total || loading} onClick={() => goPage(page + 1)}>Berikutnya</button>
          </div>
        </div>
      </div>

      {checkTarget && (
        <CheckModal
          trxType={trxType}
          headerId={checkTarget.id}
          label={`${meta.label} · ${checkTarget.no_dokumen || checkTarget.id}`}
          onClose={() => setCheckTarget(null)}
          onSaved={() => loadData(page)}
        />
      )}

      {modalOpen && (
        <Modal
          title={editingId ? `Edit ${meta.label}` : `Tambah ${meta.label}`}
          subtitle="Klik “Cek Barang” untuk memvalidasi barang, lokasi, qty & stok sebelum menyimpan."
          onClose={() => setModalOpen(false)}
        >
          <form onSubmit={handleSave}>
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 10 }}>
              <label className="toggle">
                <input type="checkbox" checked={manualMode} onChange={(e) => setManualMode(e.target.checked)} />
                Mode input teks bebas (uji data kotor / typo)
              </label>
            </div>

            {manualMode && (
              <div className="alert warn">
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <AlertTriangle size={16} />
                  <span>Mode bebas aktif: Anda dapat memasukkan tanggal aneh, qty negatif/teks, typo status, atau kode fiktif untuk menguji DQ Engine.</span>
                </div>
              </div>
            )}

            {formError && <Alert>{formError}</Alert>}

            <h4 className="section-title">Data Dokumen</h4>
            <div className="form-grid" style={{ marginBottom: 18 }}>
              {meta.headerFields.map((f) => (
                <div className="field" key={f.name}>
                  <label>{f.label}</label>
                  {f.name.includes('tanggal') && !manualMode ? (
                    <input type="date" value={(headerForm[f.name] || '').slice(0, 10)} onChange={(e) => updateHeader(f.name, e.target.value)} />
                  ) : (
                    <MasterOrTextInput
                      field={f}
                      value={headerForm[f.name]}
                      onChange={(val) => updateHeader(f.name, val)}
                      masters={masters}
                      manualMode={manualMode}
                    />
                  )}
                </div>
              ))}
            </div>

            <div className="panel-header" style={{ marginBottom: 10 }}>
              <h4 className="section-title" style={{ margin: 0 }}>Detail Barang ({detailRows.length})</h4>
              <button type="button" className="btn btn-sm" onClick={() => { setDetailRows([...detailRows, emptyDetail(detailRows.length + 1)]); setPreview(null) }}>
                <Plus size={14} /> Tambah Baris
              </button>
            </div>

            <div className="table-wrap" style={{ marginBottom: 14 }}>
              <table className="detail-table">
                <thead>
                  <tr>
                    <th>#</th>
                    {meta.detailFields.map((df) => <th key={df.name}>{df.label}</th>)}
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {detailRows.map((row, idx) => (
                    <tr key={idx}>
                      <td>{idx + 1}</td>
                      {meta.detailFields.map((df) => (
                        <td key={df.name} className={df.type === 'product' || df.type === 'location' ? 'sku-cell' : ''}>
                          <MasterOrTextInput
                            field={df}
                            value={row[df.name]}
                            onChange={(val) => updateDetail(idx, df.name, val)}
                            masters={df.type === 'location' ? filteredLocations : masters}
                            manualMode={manualMode}
                          />
                        </td>
                      ))}
                      <td>
                        <button
                          type="button"
                          className="btn btn-sm btn-danger btn-icon"
                          disabled={detailRows.length <= 1}
                          onClick={() => { setDetailRows(detailRows.filter((_, i) => i !== idx)); setPreview(null) }}
                        >
                          <Trash2 size={13} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {preview && <CheckResult result={preview} compact />}

            <div className="modal-footer">
              <button type="button" className="btn" onClick={() => setModalOpen(false)}>Batal</button>
              <button type="button" className="btn" onClick={runPreviewCheck} disabled={checking}>
                <ShieldCheck size={15} /> {checking ? 'Mengecek...' : 'Cek Barang'}
              </button>
              <button type="submit" className="btn btn-primary" disabled={saving}>
                {saving ? 'Menyimpan...' : 'Simpan ke CockroachDB'}
              </button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  )
}
