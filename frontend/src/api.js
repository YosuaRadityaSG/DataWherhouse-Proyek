const API_BASE = import.meta.env.VITE_API_BASE_URL || '/api'
const AUTH_TOKEN_KEY = 'wdw_auth_token'
const AUTH_USER_KEY = 'wdw_auth_user'

export function getStoredAuth() {
  try {
    const token = localStorage.getItem(AUTH_TOKEN_KEY) || ''
    const rawUser = localStorage.getItem(AUTH_USER_KEY)
    const user = rawUser ? JSON.parse(rawUser) : null
    return { token, user }
  } catch {
    return { token: '', user: null }
  }
}

export function setStoredAuth(token, user) {
  try {
    if (token) localStorage.setItem(AUTH_TOKEN_KEY, token)
    else localStorage.removeItem(AUTH_TOKEN_KEY)
    if (user) localStorage.setItem(AUTH_USER_KEY, JSON.stringify(user))
    else localStorage.removeItem(AUTH_USER_KEY)
  } catch {
    // Abaikan jika storage tidak tersedia
  }
}

export function clearStoredAuth() {
  setStoredAuth('', null)
}

async function request(path, options = {}) {
  const { token } = getStoredAuth()
  const authHeaders = token ? { Authorization: `Bearer ${token}` } : {}
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...authHeaders, ...(options.headers || {}) },
    ...options,
  })
  const text = await res.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = { detail: text }
  }
  if (!res.ok) {
    const msg = data?.detail || `HTTP ${res.status}`
    const err = new Error(msg)
    err.status = res.status
    err.data = data
    throw err
  }
  return data
}

function qs(params = {}) {
  const q = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') q.set(k, v)
  })
  const s = q.toString()
  return s ? `?${s}` : ''
}

const post = (path, body, method = 'POST') =>
  request(path, { method, body: JSON.stringify(body) })

export const api = {
  // ---- Operasional gudang ----
  listProducts: (params) => request(`/products${qs(params)}`),
  createProduct: (payload) => post('/products', payload),
  updateProduct: (sku, payload) => post(`/products/${encodeURIComponent(sku)}`, payload, 'PUT'),
  listStockItems: (params) => request(`/stock/items${qs(params)}`),
  exportStockItemsCsvUrl: (params = {}) => `${API_BASE}/stock/items/export.csv${qs(params)}`,
  getStockItem: (sku) => request(`/stock/items/${encodeURIComponent(sku)}`),
  getCapacity: (params) => request(`/capacity${qs(params)}`),
  exportCapacityCsvUrl: (params = {}) => `${API_BASE}/capacity/export.csv${qs(params)}`,
  listContracts: (params) => request(`/contracts${qs(params)}`),
  exportContractsCsvUrl: (params = {}) => `${API_BASE}/contracts/export.csv${qs(params)}`,
  getContract: (id) => request(`/contracts/${id}`),
  createContract: (payload) => post('/contracts', payload),
  updateContract: (id, payload) => post(`/contracts/${id}`, payload, 'PUT'),
  deleteContract: (id) => request(`/contracts/${id}`, { method: 'DELETE' }),
  getChecksOverview: () => request('/checks'),
  previewCheck: (trxType, payload, headerId) =>
    post(`/checks/preview/${trxType}${qs({ header_id: headerId })}`, payload),
  getTransactionCheck: (trxType, id) => request(`/transactions/${trxType}/${id}/check`),
  submitTransactionCheck: (trxType, id, payload) => post(`/transactions/${trxType}/${id}/check`, payload),

  health: () => request('/health'),
  getRoles: () => request('/auth/roles'),
  login: (username, password) => post('/auth/login', { username, password }),
  getMe: () => request('/auth/me'),
  getClusterStatus: () => request('/cluster/status'),
  verifyLiveRbac: () => request('/cluster/verify-rbac', { method: 'POST' }),
  initOltp: () => request('/oltp/init', { method: 'POST' }),
  getOltpMasters: () => request('/oltp/masters'),

  listTransactions: (trxType, params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v)
    })
    return request(`/transactions/${trxType}?${qs.toString()}`)
  },
  getTransaction: (trxType, id) => request(`/transactions/${trxType}/${id}`),
  createTransaction: (trxType, payload) =>
    request(`/transactions/${trxType}`, { method: 'POST', body: JSON.stringify(payload) }),
  updateTransaction: (trxType, id, payload) =>
    request(`/transactions/${trxType}/${id}`, { method: 'PUT', body: JSON.stringify(payload) }),
  deleteTransaction: (trxType, id) =>
    request(`/transactions/${trxType}/${id}`, { method: 'DELETE' }),

  runSpam: (payload) => request('/spam', { method: 'POST', body: JSON.stringify(payload) }),
  simulateChanges: (payload) =>
    request('/simulate-changes', { method: 'POST', body: JSON.stringify(payload) }),

  runEtl: (force_reprocess = false) =>
    request('/etl/run', { method: 'POST', body: JSON.stringify({ force_reprocess }) }),
  getEtlStatus: () => request('/etl/status'),
  getDqSummary: (params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v)
    })
    return request(`/dq/summary?${qs.toString()}`)
  },

  getReportFilters: () => request('/reports/filters'),
  getDwOverview: () => request('/reports/overview'),
  listFactTables: () => request('/reports/facts'),
  getFactTable: (factName, params = {}) => request(`/reports/facts/${factName}${qs(params)}`),
  exportFactTableCsvUrl: (factName, params = {}) =>
    `${API_BASE}/reports/facts/${factName}/export.csv${qs(params)}`,
  getReport: (trxType, params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v)
    })
    return request(`/reports/${trxType}?${qs.toString()}`)
  },
  exportReportCsvUrl: (trxType, params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v)
    })
    return `${API_BASE}/reports/${trxType}/export.csv?${qs.toString()}`
  },
}
