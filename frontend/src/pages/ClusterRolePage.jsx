import React, { useEffect, useState } from 'react'
import {
  Server, ShieldCheck, Lock, Database, KeyRound, RefreshCw, Play, CheckCircle2, XCircle, LogIn, LogOut, Layers,
} from 'lucide-react'
import { api, clearStoredAuth, setStoredAuth } from '../api'
import { formatNumber } from '../trxConfig'
import { Alert, Kpi, EmptyRow } from '../ui'

export default function ClusterRolePage({ authUser, onAuthChange }) {
  const [cluster, setCluster] = useState(null)
  const [roles, setRoles] = useState([])
  const [rbacAudit, setRbacAudit] = useState(null)
  const [loading, setLoading] = useState(false)
  const [testingRbac, setTestingRbac] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const [username, setUsername] = useState('user_admin')
  const [password, setPassword] = useState('AdminGudang#2026')
  const [loggingIn, setLoggingIn] = useState(false)

  const loadAll = async () => {
    setLoading(true)
    setError('')
    try {
      const [cRes, rRes] = await Promise.all([api.getClusterStatus(), api.getRoles()])
      setCluster(cRes)
      setRoles(rRes.roles || [])
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleLogin = async (u = username, p = password) => {
    setLoggingIn(true)
    setError('')
    setNotice('')
    try {
      const res = await api.login(u, p)
      setStoredAuth(res.access_token, res.user)
      onAuthChange?.(res.user)
      setNotice(`Berhasil login sebagai ${res.user.label} (${res.user.db_user} / ${res.user.db_role}).`)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoggingIn(false)
    }
  }

  const handleLogout = () => {
    clearStoredAuth()
    onAuthChange?.(null)
    setNotice('Sesi login dihapus (kembali ke mode default Admin).')
  }

  const handleVerifyRbac = async () => {
    setTestingRbac(true)
    setError('')
    try {
      const res = await api.verifyLiveRbac()
      setRbacAudit(res)
    } catch (e) {
      setError(e.message)
    } finally {
      setTestingRbac(false)
    }
  }

  const activeUser = authUser || roles[0]

  return (
    <div>
      <div className="topbar">
        <div>
          <h2>Cluster 3-Node Secure, Optimasi DD, &amp; Role RBAC</h2>
          <p>Monitoring cluster CockroachDB (min. 3 node, TLS tanpa --insecure), volume &ge; 1 juta data, index STORING &amp; Composite PK, serta uji hak akses 4 role.</p>
        </div>
        <div className="topbar-actions">
          <button className="btn" onClick={loadAll} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spin' : ''} /> Refresh Cluster
          </button>
          <button className="btn btn-primary" onClick={handleVerifyRbac} disabled={testingRbac}>
            <Play size={15} /> {testingRbac ? 'Menguji RBAC...' : 'Uji Hak Akses Live di CockroachDB'}
          </button>
        </div>
      </div>

      <Alert onClose={() => setError('')}>{error}</Alert>
      <Alert kind="ok" onClose={() => setNotice('')}>{notice}</Alert>

      <div className="card-grid">
        <Kpi
          icon={Server}
          label="Cluster CockroachDB"
          value={cluster ? `${cluster.live_nodes} / ${cluster.total_nodes} Live` : '-'}
          tone={cluster?.meets_cluster_criteria ? 'ok' : 'warn'}
          sub={cluster?.meets_cluster_criteria ? 'Memenuhi: min. 3 node, >= 2 aktif' : 'Jalankan 3 node cluster'}
        />
        <Kpi
          icon={Lock}
          label="Keamanan TLS (Bonus)"
          value={cluster?.tls_secure ? `TLS (${cluster.sslmode})` : 'Insecure'}
          tone={cluster?.tls_secure ? 'ok' : 'warn'}
          sub={cluster?.tls_secure ? 'Tanpa --insecure (CA + Client Cert)' : 'Mode non-TLS'}
        />
        <Kpi
          icon={Database}
          label="Total Baris OLTP"
          value={cluster ? formatNumber(cluster.total_oltp_rows) : '-'}
          tone={cluster?.meets_1m_criteria ? 'ok' : 'warn'}
          sub={cluster?.meets_1m_criteria ? 'Memenuhi kriteria >= 1.000.000 baris' : 'Target minimal 1.000.000 baris'}
        />
        <Kpi
          icon={Layers}
          label="Optimasi STORING / Composite PK"
          value={cluster ? `${(cluster.storing_indexes || []).length} / ${(cluster.composite_pks || []).length}` : '-'}
          tone="ok"
          sub="Covering Index STORING + Composite PK + UUID"
        />
      </div>

      <div className="chart-grid">
        <div className="panel">
          <div className="panel-header">
            <h3>Status Node Cluster (3 Node Terhubung)</h3>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Node ID</th>
                  <th>Address</th>
                  <th>SQL Address</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(cluster?.nodes || []).length === 0 ? (
                  <EmptyRow colSpan={4} loading={loading} text="Belum ada node cluster terdeteksi." />
                ) : (
                  cluster.nodes.map((n) => (
                    <tr key={n.node_id}>
                      <td><strong>Node #{n.node_id}</strong></td>
                      <td><code>{n.address}</code></td>
                      <td><code>{n.sql_address}</code></td>
                      <td>
                        <span className={`badge ${n.is_live ? 'ok' : 'err'}`}>
                          {n.is_live ? 'LIVE / AKTIF' : 'OFFLINE'}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          <p className="muted" style={{ marginTop: 10, fontSize: 12 }}>
            Uji Failover: jalankan <code>python scripts/cluster_manage.py stop --nodes 3</code> lalu klik <strong>Refresh Cluster</strong> — aplikasi tetap berjalan normal dengan 2 node aktif.
          </p>
        </div>

        <div className="panel">
          <div className="panel-header">
            <h3>Login &amp; Ganti Role Pengguna</h3>
            {authUser && (
              <button className="btn btn-sm" onClick={handleLogout}>
                <LogOut size={14} /> Reset Default
              </button>
            )}
          </div>
          <div style={{ marginBottom: 12 }}>
            <span className="badge ok">Aktif: {activeUser?.label || 'Admin Gudang'} ({activeUser?.db_user || 'root'})</span>
          </div>
          <div className="filter-bar" style={{ marginBottom: 12 }}>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Username (user_admin / user_operator / ...)"
            />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
            />
            <button className="btn btn-primary" onClick={() => handleLogin()} disabled={loggingIn}>
              <LogIn size={14} /> {loggingIn ? 'Masuk...' : 'Login'}
            </button>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 8 }}>
            {roles.map((r) => (
              <button
                key={r.role}
                className={`btn btn-sm ${activeUser?.role === r.role ? 'btn-primary' : ''}`}
                onClick={() => {
                  setUsername(r.db_user)
                  setPassword(r.demo_password)
                  handleLogin(r.db_user, r.demo_password)
                }}
                style={{ justifyContent: 'flex-start', textAlign: 'left' }}
              >
                <KeyRound size={14} />
                <span>{r.label}</span>
              </button>
            ))}
          </div>
        </div>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-header">
          <h3>Matriks 4 Role CockroachDB &amp; Kemampuan Aksesnya</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Jenis User / Role Aplikasi</th>
                <th>Role &amp; User DB</th>
                <th>Hak Akses SQL (GRANT/REVOKE)</th>
                <th>Izin Fitur Aplikasi</th>
              </tr>
            </thead>
            <tbody>
              {roles.map((r) => (
                <tr key={r.role}>
                  <td><strong>{r.label}</strong></td>
                  <td>
                    <code>{r.db_role}</code><br />
                    <span className="muted" style={{ fontSize: 12 }}>user: <code>{r.db_user}</code></span>
                  </td>
                  <td>{r.db_grants}</td>
                  <td style={{ fontSize: 12 }}>
                    {(r.permissions || []).map((p) => (
                      <span key={p} className="badge info" style={{ marginRight: 4, marginBottom: 4, display: 'inline-block' }}>
                        {p}
                      </span>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {rbacAudit && (
        <div className="panel" style={{ marginTop: 16 }}>
          <div className="panel-header">
            <h3>Hasil Uji Live Hak Akses Database CockroachDB (Real GRANT/REVOKE)</h3>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>User DB</th>
                  <th>SELECT Master</th>
                  <th>INSERT Master</th>
                  <th>INSERT Transaksi</th>
                  <th>DELETE Transaksi</th>
                  <th>INSERT Pemeriksaan</th>
                </tr>
              </thead>
              <tbody>
                {(rbacAudit.results || []).map((row) => (
                  <tr key={row.db_user}>
                    <td><strong><code>{row.db_user}</code></strong> ({row.label})</td>
                    {['select_master', 'insert_master', 'insert_transaksi', 'delete_transaksi', 'insert_pemeriksaan'].map((k) => {
                      const val = row.checks?.[k] || row.error || '-'
                      const ok = val === 'DIIZINKAN'
                      return (
                        <td key={k}>
                          <span className={`badge ${ok ? 'ok' : 'err'}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                            {ok ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                            {ok ? 'DIIZINKAN' : 'DITOLAK'}
                          </span>
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <div className="chart-grid" style={{ marginTop: 16 }}>
        <div className="panel">
          <div className="panel-header">
            <h3>Covering Index STORING &amp; Bukti EXPLAIN</h3>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Tabel</th>
                  <th>Nama Index STORING</th>
                  <th className="num">Kolom</th>
                </tr>
              </thead>
              <tbody>
                {(cluster?.storing_indexes || []).length === 0 ? (
                  <EmptyRow colSpan={3} loading={loading} text="Tidak ada index STORING." />
                ) : (
                  cluster.storing_indexes.map((idx) => (
                    <tr key={`${idx.table_name}-${idx.index_name}`}>
                      <td><code>{idx.table_name}</code></td>
                      <td><code>{idx.index_name}</code></td>
                      <td className="num">{idx.total_cols}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          {(cluster?.explain_storing || []).length > 0 && (
            <pre style={{ marginTop: 12, fontSize: 11, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, overflowX: 'auto' }}>
              {cluster.explain_storing.join('\n')}
            </pre>
          )}
        </div>

        <div className="panel">
          <div className="panel-header">
            <h3>Composite Primary Key (UUID) &amp; Bukti EXPLAIN</h3>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Tabel</th>
                  <th>Kolom Composite PK</th>
                </tr>
              </thead>
              <tbody>
                {(cluster?.composite_pks || []).length === 0 ? (
                  <EmptyRow colSpan={2} loading={loading} text="Tidak ada Composite PK." />
                ) : (
                  cluster.composite_pks.map((pk) => (
                    <tr key={pk.table_name}>
                      <td><code>{pk.table_name}</code></td>
                      <td><code>({(pk.pk_columns || []).join(', ')})</code></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
          {(cluster?.explain_composite_pk || []).length > 0 && (
            <pre style={{ marginTop: 12, fontSize: 11, background: '#0f172a', color: '#e2e8f0', padding: 10, borderRadius: 8, overflowX: 'auto' }}>
              {cluster.explain_composite_pk.join('\n')}
            </pre>
          )}
        </div>
      </div>

      <div className="panel" style={{ marginTop: 16 }}>
        <div className="panel-header">
          <h3>Distribusi Volume Data OLTP per Tabel (Total: {formatNumber(cluster?.total_oltp_rows || 0)} baris)</h3>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Tabel OLTP</th>
                <th className="num">Jumlah Baris</th>
              </tr>
            </thead>
            <tbody>
              {(cluster?.oltp_row_counts || []).map((t) => (
                <tr key={t.table_name}>
                  <td><code>{t.table_name}</code></td>
                  <td className="num"><strong>{formatNumber(t.row_count)}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
