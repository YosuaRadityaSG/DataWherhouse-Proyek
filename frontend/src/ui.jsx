import React, { useEffect } from 'react'
import { X, CheckCircle2, AlertTriangle, XCircle } from 'lucide-react'

export function Alert({ kind = 'err', title, children, onClose }) {
  if (!children) return null
  return (
    <div className={`alert ${kind}`}>
      <div>
        {title && <strong>{title} </strong>}
        {children}
      </div>
      {onClose && (
        <button className="btn btn-sm" onClick={onClose}>Tutup</button>
      )}
    </div>
  )
}

export function Modal({ title, subtitle, onClose, children, footer, size = '' }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      window.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
    }
  }, [onClose])

  return (
    <div className="modal-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div className={`modal ${size}`} role="dialog" aria-modal="true">
        <div className="modal-title">
          <div>
            <h3>{title}</h3>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <button className="btn btn-sm btn-icon" onClick={onClose} aria-label="Tutup">
            <X size={16} />
          </button>
        </div>
        {children}
        {footer && <div className="modal-footer">{footer}</div>}
      </div>
    </div>
  )
}

export function Kpi({ label, value, sub, icon: Icon, tone, onClick, small }) {
  const color = tone === 'ok' ? 'var(--success)' : tone === 'warn' ? 'var(--warning)' : tone === 'err' ? 'var(--danger)' : undefined
  return (
    <div className={`kpi-card ${onClick ? 'clickable' : ''}`} onClick={onClick}>
      <div className="kpi-label">{Icon && <Icon size={14} />}{label}</div>
      <div className={`kpi-value ${small ? 'sm' : ''}`} style={{ color }}>{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  )
}

export function ProgressBar({ pct, large, neutral }) {
  const v = Number(pct) || 0
  const tone = neutral ? 'info' : v >= 90 ? 'err' : v >= 70 ? 'warn' : ''
  return (
    <div className={`progress ${tone} ${large ? 'lg' : ''}`} title={`${v}%`}>
      <span style={{ width: `${Math.min(v, 100)}%` }} />
    </div>
  )
}

const STATUS_TONE = {
  AMAN: 'ok',
  'HAMPIR PENUH': 'warn',
  PENUH: 'err',
  'MELEBIHI KAPASITAS': 'err',
  AKTIF: 'ok',
  NONAKTIF: 'muted',
  'SEGERA BERAKHIR': 'warn',
  BERAKHIR: 'muted',
  'BELUM MULAI': 'info',
  DIBATALKAN: 'err',
  SESUAI: 'ok',
  TIDAK_SESUAI: 'err',
  LOLOS: 'ok',
  'PERLU PERHATIAN': 'warn',
  GAGAL: 'err',
  OK: 'ok',
  WARN: 'warn',
  FAIL: 'err',
  'ADA STOK': 'ok',
  KOSONG: 'muted',
  'SELISIH (KELUAR > MASUK)': 'warn',
  'LOKASI TIDAK TERDAFTAR': 'err',
  'SUDAH JATUH TEMPO': 'info',
  'AKAN DATANG': 'muted',
  masuk: 'ok',
  keluar: 'err',
  booking: 'info',
}

export function StatusBadge({ value, label }) {
  if (!value) return <span className="badge muted">-</span>
  return <span className={`badge ${STATUS_TONE[value] || ''}`}>{label || String(value).replaceAll('_', ' ')}</span>
}

export function CheckIcon({ status, size = 15 }) {
  if (status === 'OK') return <CheckCircle2 size={size} className="ic-ok" />
  if (status === 'WARN') return <AlertTriangle size={size} className="ic-warn" />
  return <XCircle size={size} className="ic-err" />
}

export function EmptyRow({ colSpan, loading, text }) {
  return (
    <tr>
      <td colSpan={colSpan} className="empty-cell">
        {loading ? 'Memuat data...' : text}
      </td>
    </tr>
  )
}

export function toneOf(status) {
  return STATUS_TONE[status] || ''
}
