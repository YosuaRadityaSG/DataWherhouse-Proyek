import React, { useEffect, useState } from 'react'
import {
  LayoutDashboard, PackagePlus, BookmarkCheck, Truck,
  Flame, Workflow, ShieldCheck, BarChart3, Gauge, Package, MapPin, FileSignature,
  ListChecks, Menu, Warehouse, Table2, Server, KeyRound,
} from 'lucide-react'
import { api, getStoredAuth } from './api'
import { TRX_META, REPORT_META } from './trxConfig'
import OverviewDwPage from './pages/OverviewDwPage'
import FactTablePage from './pages/FactTablePage'
import TransactionsPage from './pages/TransactionsPage'
import SpamPage from './pages/SpamPage'
import EtlControlPage from './pages/EtlControlPage'
import DataQualityPage from './pages/DataQualityPage'
import ReportPage from './pages/ReportPage'
import CapacityPage from './pages/CapacityPage'
import ProductsPage from './pages/ProductsPage'
import StockItemsPage from './pages/StockItemsPage'
import ContractsPage from './pages/ContractsPage'
import ChecksPage from './pages/ChecksPage'
import ClusterRolePage from './pages/ClusterRolePage'

const NAV_GROUPS = [
  {
    title: 'Operasional Gudang',
    items: [
      { id: 'kapasitas', label: 'Kapasitas Gudang', icon: Gauge },
      { id: 'produk', label: 'Master Produk', icon: Package },
      { id: 'stok', label: 'Stok per Item & Lokasi', icon: MapPin },
      { id: 'kontrak', label: 'Kontrak & Biaya Sewa', icon: FileSignature },
      { id: 'pengecekan', label: 'Pengecekan Barang', icon: ListChecks },
    ],
  },
  {
    title: 'Transaksi (CockroachDB)',
    items: [
      { id: 'trx_inbound', label: 'Barang Masuk', icon: PackagePlus },
      { id: 'trx_booking', label: 'Booking Barang', icon: BookmarkCheck },
      { id: 'trx_shipment', label: 'Pengangkutan', icon: Truck },
    ],
  },
  {
    title: 'Report Data Warehouse',
    items: [
      { id: 'overview', label: 'Overview DW & SCD', icon: LayoutDashboard },
      { id: 'fact_tables', label: 'Fact Table (DW)', icon: Table2 },
      { id: 'report_inbound', label: 'Report Inbound', icon: BarChart3 },
      { id: 'report_booking', label: 'Report Booking', icon: BarChart3 },
      { id: 'report_shipment', label: 'Report Shipment', icon: BarChart3 },
      { id: 'report_contract', label: 'Report Kontrak Sewa', icon: BarChart3 },
      { id: 'report_inspection', label: 'Report Pengecekan', icon: BarChart3 },
    ],
  },
  {
    title: 'Pipeline & Kontrol',
    items: [
      { id: 'cluster_rbac', label: 'Cluster 3-Node & RBAC', icon: Server },
      { id: 'etl', label: 'Kontrol ETL & Watermark', icon: Workflow },
      { id: 'dq', label: 'Data Quality (Lake)', icon: ShieldCheck },
      { id: 'spam', label: 'Spam & Orang Rese', icon: Flame },
    ],
  },
]

const DEFAULT_PAGE = 'kapasitas'

function readHash() {
  return decodeURIComponent(window.location.hash.replace(/^#/, '')) || DEFAULT_PAGE
}

export default function App() {
  const [activePage, setActivePageState] = useState(readHash)
  const [health, setHealth] = useState(null)
  const [menuOpen, setMenuOpen] = useState(false)
  const [authUser, setAuthUser] = useState(() => getStoredAuth().user)

  const setActivePage = (id) => {
    window.location.hash = id
    setActivePageState(id)
    setMenuOpen(false)
    window.scrollTo({ top: 0 })
  }

  useEffect(() => {
    const onHash = () => setActivePageState(readHash())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: 'DOWN', oltp: { connected: false } }))
  }, [])

  const [section, param] = activePage.split('/')

  const renderPage = () => {
    if (section === 'kapasitas') return <CapacityPage onNavigate={setActivePage} />
    if (section === 'produk') return <ProductsPage onNavigate={setActivePage} />
    if (section === 'stok') return <StockItemsPage sku={param} onNavigate={setActivePage} />
    if (section === 'kontrak') return <ContractsPage />
    if (section === 'pengecekan') return <ChecksPage onNavigate={setActivePage} />
    if (section === 'overview') return <OverviewDwPage onNavigate={setActivePage} />
    if (section === 'fact_tables') return <FactTablePage initialFact={param} onNavigate={setActivePage} />
    if (section === 'cluster_rbac') return <ClusterRolePage authUser={authUser} onAuthChange={setAuthUser} />
    if (section === 'etl') return <EtlControlPage />
    if (section === 'dq') return <DataQualityPage />
    if (section === 'spam') return <SpamPage />
    if (section.startsWith('trx_')) {
      const trxKey = section.replace('trx_', '')
      if (TRX_META[trxKey]) return <TransactionsPage key={section} trxType={trxKey} />
    }
    if (section.startsWith('report_')) {
      const repKey = section.replace('report_', '')
      if (REPORT_META[repKey]) return <ReportPage key={section} trxType={repKey} onNavigate={setActivePage} />
    }
    return <CapacityPage onNavigate={setActivePage} />
  }

  const connected = health?.oltp?.connected

  return (
    <div className="layout">
      <header className="mobile-header">
        <button className="btn btn-sm btn-icon" onClick={() => setMenuOpen(true)} aria-label="Buka menu">
          <Menu size={18} />
        </button>
        <strong>Warehouse DW Studio</strong>
      </header>

      <div className={`sidebar-overlay ${menuOpen ? 'open' : ''}`} onClick={() => setMenuOpen(false)} />

      <aside className={`sidebar ${menuOpen ? 'open' : ''}`}>
        <div className="brand">
          <div className="brand-logo"><Warehouse size={18} /></div>
          <div>
            <h1>Warehouse DW Studio</h1>
            <span>Jasa Penitipan &amp; Penyimpanan Gudang</span>
          </div>
        </div>

        <div className="sidebar-status">
          <span className={`pill block ${health === null ? '' : connected ? 'ok' : 'warn'}`} title={health?.oltp?.message || ''}>
            <span className="dot" />
            {health === null
              ? 'Memeriksa koneksi...'
              : connected
                ? `CockroachDB ${health?.oltp?.live_nodes ? `${health.oltp.live_nodes}/${health.oltp.total_nodes} Node` : 'terhubung'}${health?.oltp?.tls_secure ? ' • TLS' : ''}`
                : 'CockroachDB offline'}
          </span>
          <button
            className="nav-btn"
            style={{ marginTop: 6, background: '#1e293b', fontSize: 12, padding: '6px 10px' }}
            onClick={() => setActivePage('cluster_rbac')}
            title="Klik untuk ganti role atau uji RBAC"
          >
            <KeyRound size={14} />
            <span>{authUser ? `${authUser.label}` : 'Role: Admin Gudang (Default)'}</span>
          </button>
        </div>

        {NAV_GROUPS.map((grp) => (
          <nav key={grp.title}>
            <div className="nav-section">{grp.title}</div>
            {grp.items.map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.id}
                  className={`nav-btn ${section === item.id ? 'active' : ''}`}
                  onClick={() => setActivePage(item.id)}
                >
                  <Icon size={16} />
                  <span>{item.label}</span>
                </button>
              )
            })}
          </nav>
        ))}
      </aside>

      <main className="main">
        {health && !connected && (
          <div className="alert warn">
            <span>
              <strong>CockroachDB belum terhubung.</strong> Halaman operasional &amp; transaksi membutuhkan cluster CockroachDB aktif
              (jalankan <code>python scripts/cluster_manage.py serve</code>). Halaman Report DW tetap bisa dibuka.
            </span>
          </div>
        )}
        {renderPage()}
      </main>
    </div>
  )
}
