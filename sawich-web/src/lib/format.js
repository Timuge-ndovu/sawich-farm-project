const TZ = 'Africa/Nairobi' // timestamps are stored in UTC and shown in East Africa Time

export const money = (v) =>
  new Intl.NumberFormat('en-KE', { style: 'currency', currency: 'KES', maximumFractionDigits: 2 }).format(Number(v || 0))

export const qty = (v) => {
  const n = Number(v || 0)
  return new Intl.NumberFormat('en-KE', { maximumFractionDigits: 3 }).format(n)
}

export const dateTime = (iso) =>
  iso ? new Intl.DateTimeFormat('en-KE', { dateStyle: 'medium', timeStyle: 'short', timeZone: TZ }).format(new Date(iso)) : '-'

export const date = (iso) =>
  iso ? new Intl.DateTimeFormat('en-KE', { dateStyle: 'medium', timeZone: TZ }).format(new Date(iso)) : '-'

// <input type="datetime-local"> values are wall-clock EAT (UTC+3, no daylight saving)
export const eatLocalToIso = (local) => (local ? new Date(`${local}:00+03:00`).toISOString() : null)
export const isoToEatLocal = (iso) =>
  iso ? new Date(new Date(iso).getTime() + 3 * 3600 * 1000).toISOString().slice(0, 16) : ''

export const label = (s) => (s || '').replaceAll('_', ' ').toLowerCase().replace(/^\w/, (c) => c.toUpperCase())

export const UNIT_LABEL = { KG: 'kg', BAG: 'bag', CRATE: 'crate', TONNE: 'tonne', PIECE: 'piece' }
export const unitLabel = (u) => UNIT_LABEL[u] || (u || '').toLowerCase()
