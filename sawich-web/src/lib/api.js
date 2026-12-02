// Thin fetch wrapper: JWT bearer auth, silent refresh, Idempotency-Key, offline queue.
const BASE = import.meta.env.VITE_API_URL || '/api/v1'
const REFRESH_KEY = 'sawich.refresh'
const QUEUE_KEY = 'sawich.queue'

let accessToken = null // kept in memory only; the refresh token survives reloads
let refreshing = null
const listeners = new Set()

export class ApiError extends Error {
  constructor(status, code, message, details = {}) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

export const onSession = (fn) => (listeners.add(fn), () => listeners.delete(fn))
const emit = (user) => listeners.forEach((fn) => fn(user))

export function setSession(tokens) {
  accessToken = tokens.access_token
  localStorage.setItem(REFRESH_KEY, tokens.refresh_token)
  emit(tokens.user)
}

export function clearSession() {
  accessToken = null
  localStorage.removeItem(REFRESH_KEY)
  emit(null)
}

export const hasStoredSession = () => !!localStorage.getItem(REFRESH_KEY)

export function refreshTokens() {
  if (!refreshing) {
    refreshing = (async () => {
      const rt = localStorage.getItem(REFRESH_KEY)
      if (!rt) throw new ApiError(401, 'NO_SESSION', 'Please log in')
      const res = await fetch(`${BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: rt }),
      })
      if (!res.ok) {
        clearSession()
        throw new ApiError(401, 'SESSION_EXPIRED', 'Your session has expired. Please log in again.')
      }
      const tokens = await res.json()
      setSession(tokens)
      return tokens
    })().finally(() => (refreshing = null))
  }
  return refreshing
}

function qs(params) {
  const p = new URLSearchParams()
  Object.entries(params || {}).forEach(([k, v]) => v !== undefined && v !== null && v !== '' && p.set(k, v))
  const s = p.toString()
  return s ? `?${s}` : ''
}

async function parseError(res) {
  let body = null
  try { body = await res.json() } catch { /* not JSON */ }
  const e = body?.error
  return new ApiError(res.status, e?.code || 'HTTP_ERROR', e?.message || `Request failed (${res.status})`, e?.details || {})
}

export async function api(path, { method = 'GET', body, params, idem, auth = true, blob = false } = {}, retried = false) {
  if (auth && !accessToken && hasStoredSession()) await refreshTokens()
  const headers = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`
  if (idem) headers['Idempotency-Key'] = idem
  // a network failure throws a TypeError, which callers (and the offline queue) can tell apart from ApiError
  const res = await fetch(`${BASE}${path}${qs(params)}`, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined })
  if (res.status === 401 && auth && !retried && hasStoredSession()) {
    await refreshTokens()
    return api(path, { method, body, params, idem, auth, blob }, true)
  }
  if (!res.ok) throw await parseError(res)
  if (res.status === 204) return null
  return blob ? res.blob() : res.json()
}

// ---------- offline queue for field work (intake and delivery) ----------
const readQueue = () => { try { return JSON.parse(localStorage.getItem(QUEUE_KEY) || '[]') } catch { return [] } }
const writeQueue = (q) => localStorage.setItem(QUEUE_KEY, JSON.stringify(q))
export const queueLength = () => readQueue().length

/** POST that survives a dropped connection: queued and replayed later with the SAME Idempotency-Key. */
export async function postQueued(path, body) {
  const key = crypto.randomUUID()
  try {
    return { data: await api(path, { method: 'POST', body, idem: key }), queued: false }
  } catch (e) {
    if (e instanceof ApiError) throw e
    writeQueue([...readQueue(), { path, body, key, at: Date.now() }])
    return { data: null, queued: true }
  }
}

export async function flushQueue() {
  const done = []
  for (const item of readQueue()) {
    try {
      await api(item.path, { method: 'POST', body: item.body, idem: item.key })
      done.push(item.key)
    } catch (e) {
      if (e instanceof ApiError && e.status !== 401) done.push(item.key) // permanent failure: drop it
      else break // still offline or logged out: try again later
    }
  }
  if (done.length) writeQueue(readQueue().filter((i) => !done.includes(i.key)))
  return done.length
}

export async function downloadReport(name, params) {
  const blob = await api(`/reports/${name}`, { params: { ...params, format: 'csv' }, blob: true })
  const url = URL.createObjectURL(blob)
  const a = Object.assign(document.createElement('a'), { href: url, download: `${name}-report.csv` })
  a.click()
  URL.revokeObjectURL(url)
}
