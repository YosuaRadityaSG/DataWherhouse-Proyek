import React, { useEffect, useState } from 'react'
import { Search, RefreshCw, Download, MapPin, Warehouse, Package, ArrowLeft } from 'lucide-react'
import { ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, CartesianGrid } from 'recharts'
import { api } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Kpi, StatusBadge, EmptyRow } from '../ui'

const JENIS_LABEL = { masuk: 'Masuk', keluar: 'Keluar', booking: 'Booking' }

function ItemDetail({ sku, onBack }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let alive = true
    setLoading(true)
    setError('')
    setData(null)
    api.getStockItem(sku)
      .then((r) => alive && setData(r))
      .catch((e) => alive && setError(e.message))
      .finally(() => alive && setLoading(false))
    return () => { alive = false }
  }, [sku])

  const p = data?.product
  const s = data?.summary

  return (
    <div className="panel">
      <div className="panel-header">
        <h3><MapPin size={16} /> {p ? `${p.sku} — ${p.nama_produk}` : sku}</h3>
        <button className="btn btn-sm" onClick={onBack}><ArrowLeft size={14} /> Kembali ke daftar</button>
      </div>
      <Alert>{error}</Alert>
      {loading && <p className="muted">Memuat posisi barang...</p>}
      {p && (
        <>
          <div className="kv" style={{ marginBottom: 16 }}>
            <div><span>Kategori</span><strong>{p.nama_kategori || p.kode_kategori}</strong></div>
            <div><span>Satuan</span><strong>{p.satuan_standar}</strong></div>
            <div><span>Berat / satuan</span><strong>{formatNumber(p.berat_kg)} kg</strong></div>
            <div><span>Status</span><strong><StatusBadge value={p.status_aktif} /></strong></div>
          </div>

          <div className="card-grid">
            <Kpi label="Stok di Gudang" value={formatNumber(s.stok)} sub={`${formatNumber(s.berat_stok_kg)} kg`} />
            <Kpi label="Tersebar di" value={`${s.jumlah_gudang} gudang`} sub={`${s.jumlah_lokasi} lokasi rak`} />
            <Kpi label="Total Masuk / Keluar" value={`${formatNumber(s.total_masuk)} / ${formatNumber(s.total_keluar)}`} small />
            <Kpi label="Sedang Dibooking" value={formatNumber(s.total_booking)} small />
          </div>

          <h4 className="section-title">Stok per Gudang</h4>
          <div className="chart-grid">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Gudang</th><th>Kota</th><th className="num">Stok</th><th className="num">Berat (kg)</th><th className="num">Lokasi</th></tr>
                </thead>
                <tbody>
                  {data.per_gudang.length === 0 ? (
                    <EmptyRow colSpan={5} text="Barang ini belum pernah masuk ke gudang mana pun." />
                  ) : data.per_gudang.map((w) => (
                    <tr key={w.kode_warehouse}>
                      <td><strong>{w.kode_warehouse}</strong><div className="muted" style={{ fontSize: 12 }}>{w.nama_warehouse}</div></td>
                      <td>{w.kota}</td>
                      <td className="num">{formatNumber(w.stok)}</td>
                      <td className="num">{formatNumber(w.berat_stok_kg)}</td>
                      <td className="num">{w.jumlah_lokasi}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.per_gudang.length > 0 && (
              <div className="chart-box" style={{ height: 230 }}>
                <ResponsiveContainer>
                  <BarChart data={data.per_gudang} layout="vertical" margin={{ left: 10, right: 20 }}>
                    <CartesianGrid strokeDasharray="3 3" horizontal={false} />
                    <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => formatNumber(v)} />
                    <YAxis type="category" dataKey="kode_warehouse" width={85} tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(v) => formatNumber(v)} />
                    <Bar dataKey="stok" name="Stok" fill="#2563eb" radius={[0, 4, 4, 0]} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>

          <h4 className="section-title">Posisi Barang per Lokasi Rak</h4>
          <div className="table-wrap" style={{ marginBottom: 18 }}>
            <table>
              <thead>
                <tr>
                  <th>Lokasi</th><th>Gudang</th><th>Zona</th><th>Lorong / Rak / Bin</th>
                  <th className="num">Masuk</th><th className="num">Keluar</th><th className="num">Stok</th>
                  <th className="num">Dibooking</th><th className="num">Sisa Booking</th><th>Status</th>
                </tr>
              </thead>
              <tbody>
                {data.lokasi.length === 0 ? (
                  <EmptyRow colSpan={10} text="Belum ada pergerakan barang." />
                ) : data.lokasi.map((l) => (
                  <tr key={l.kode_lokasi}>
                    <td><strong>{l.kode_lokasi}</strong></td>
                    <td>{l.kode_warehouse} <span className="muted">· {l.kota}</span></td>
                    <td>{l.zona}</td>
                    <td>{l.lorong} / {l.rak} / {l.bin}</td>
                    <td className="num">{formatNumber(l.total_masuk)}</td>
                    <td className="num">{formatNumber(l.total_keluar)}</td>
                    <td className="num"><strong>{formatNumber(l.stok)}</strong></td>
                    <td className="num">{formatNumber(l.total_booking)}</td>
                    <td className="num"><strong>{formatNumber(l.sisa_kuota_booking)}</strong></td>
                    <td><StatusBadge value={l.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h4 className="section-title">Riwayat Pergerakan Terakhir</h4>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Jenis</th><th>No. Dokumen</th><th>Tanggal</th><th>Gudang</th><th>Lokasi</th><th className="num">Qty</th><th>Status Dok.</th></tr>
              </thead>
              <tbody>
                {data.riwayat.length === 0 ? (
                  <EmptyRow colSpan={7} text="Belum ada transaksi." />
                ) : data.riwayat.map((m, i) => (
                  <tr key={`${m.no_dokumen}-${i}`}>
                    <td><StatusBadge value={m.jenis} label={JENIS_LABEL[m.jenis]} /></td>
                    <td>{m.no_dokumen || '-'}</td>
                    <td>{m.tanggal || '-'}</td>
                    <td>{m.kode_warehouse || '-'}</td>
                    <td>{m.kode_lokasi || '-'}</td>
                    <td className="num">{formatNumber(m.qty)}</td>
                    <td>{m.status || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

export default function StockItemsPage({ sku, onNavigate }) {
  const [items, setItems] = useState([])
  const [summary, setSummary] = useState(null)
  const [search, setSearch] = useState('')
  const [warehouse, setWarehouse] = useState('')
  const [whOptions, setWhOptions] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const load = async (q = search, wh = warehouse) => {
    setLoading(true)
    setError('')
    try {
      const res = await api.listStockItems({ search: q, kode_warehouse: wh })
      setItems(res.items || [])
      setSummary(res.summary)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    api.getOltpMasters().then((m) => setWhOptions(m.warehouses || [])).catch(() => {})
  }, [])

  useEffect(() => {
    const t = setTimeout(() => load(search, warehouse), 300)
    return () => clearTimeout(t)
  }, [search, warehouse])

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Report Stok per Item &amp; Lokasi</h2>
          <p>Lihat jumlah setiap barang dan di gudang / rak mana saja barang tersebut disimpan (real-time dari OLTP)</p>
        </div>
        {!sku && (
          <div className="topbar-actions">
            <a className="btn btn-primary" href={api.exportStockItemsCsvUrl({ search, kode_warehouse: warehouse })} download="stok_per_item.csv">
              <Download size={15} /> Export CSV
            </a>
          </div>
        )}
      </div>

      <Alert onClose={() => setError('')} title="Kendala:">{error}</Alert>

      {sku ? (
        <ItemDetail sku={sku} onBack={() => onNavigate('stok')} />
      ) : (
        <>
          <div className="card-grid">
            <Kpi icon={Package} label="Jumlah SKU" value={formatNumber(summary?.total_sku || 0)} sub={`${summary?.sku_ada_stok || 0} SKU punya stok`} />
            <Kpi icon={Warehouse} label="Total Stok" value={formatNumber(summary?.total_stok || 0)} sub="unit di seluruh rak" />
            <Kpi label="Total Berat Titipan" value={`${formatNumber(summary?.total_berat_kg || 0)} kg`} small />
          </div>

          <div className="panel">
            <div className="filters-row">
              <div className="field grow">
                <label>Cari barang</label>
                <div className="input-icon">
                  <Search size={15} />
                  <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="SKU, nama produk, kategori..." />
                </div>
              </div>
              <div className="field">
                <label>Gudang</label>
                <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
                  <option value="">Semua Gudang</option>
                  {whOptions.map((w) => (
                    <option key={w.kode_warehouse} value={w.kode_warehouse}>{w.kode_warehouse} — {w.kota}</option>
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
                    <th className="num">Masuk</th>
                    <th className="num">Keluar</th>
                    <th className="num">Stok</th>
                    <th className="num">Dibooking</th>
                    <th className="num">Berat Stok (kg)</th>
                    <th>Disimpan di Gudang</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {items.length === 0 ? (
                    <EmptyRow colSpan={10} loading={loading} text="Tidak ada barang yang cocok." />
                  ) : items.map((it) => (
                    <tr key={it.sku} className="clickable" onClick={() => onNavigate(`stok/${encodeURIComponent(it.sku)}`)}>
                      <td><strong>{it.sku}</strong></td>
                      <td>{it.nama_produk}</td>
                      <td>{it.nama_kategori}</td>
                      <td className="num">{formatNumber(it.total_masuk)}</td>
                      <td className="num">{formatNumber(it.total_keluar)}</td>
                      <td className="num"><strong>{formatNumber(it.stok)}</strong> <span className="muted">{it.satuan_standar}</span></td>
                      <td className="num">{formatNumber(it.total_booking)}</td>
                      <td className="num">{formatNumber(it.berat_stok_kg)}</td>
                      <td>
                        <div className="chips">
                          {it.gudang.length === 0 ? <span className="badge muted">Tidak ada stok</span> : it.gudang.map((g) => <span key={g} className="badge info">{g}</span>)}
                        </div>
                      </td>
                      <td>
                        <button className="btn btn-sm"><MapPin size={13} /> {it.jumlah_lokasi} lokasi</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
