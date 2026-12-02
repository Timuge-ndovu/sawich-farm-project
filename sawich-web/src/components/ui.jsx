import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { label } from '../lib/format'

const BADGE = {
  PENDING_APPROVAL: 'bg-amber-100 text-amber-800', APPROVED: 'bg-sky-100 text-sky-800',
  IN_DELIVERY: 'bg-indigo-100 text-indigo-800', DELIVERED: 'bg-green-100 text-green-800',
  REJECTED: 'bg-red-100 text-red-800', CANCELLED: 'bg-stone-200 text-stone-700',
  OPEN: 'bg-green-100 text-green-800', DRAFT: 'bg-stone-200 text-stone-700', CLOSED: 'bg-amber-100 text-amber-800',
  AWARDED: 'bg-sky-100 text-sky-800', SUBMITTED: 'bg-amber-100 text-amber-800',
  IN_STOCK: 'bg-green-100 text-green-800', LOW_STOCK: 'bg-amber-100 text-amber-800', OUT_OF_STOCK: 'bg-red-100 text-red-800',
  INTAKE: 'bg-green-100 text-green-800', DELIVERY_DEDUCTION: 'bg-indigo-100 text-indigo-800', ADJUSTMENT: 'bg-amber-100 text-amber-800',
  ADMIN: 'bg-purple-100 text-purple-800', WORKER: 'bg-sky-100 text-sky-800', CUSTOMER: 'bg-stone-200 text-stone-700',
}
export const Badge = ({ value }) => (
  <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${BADGE[value] || 'bg-stone-200 text-stone-700'}`}>{label(value)}</span>
)

export const Spinner = ({ text = 'Loading…' }) => (
  <div className="flex items-center gap-3 p-6 text-stone-500" role="status">
    <span className="h-5 w-5 animate-spin rounded-full border-2 border-farm-500 border-t-transparent" />
    {text}
  </div>
)

export const Skeleton = ({ rows = 4 }) => (
  <div className="space-y-2" aria-hidden>{Array.from({ length: rows }).map((_, i) => <div key={i} className="h-12 animate-pulse rounded-lg bg-stone-200" />)}</div>
)

export const ErrorBox = ({ error }) =>
  error ? (
    <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      {error.message || String(error)}
      {error.details?.lines?.length > 0 && (
        <ul className="mt-1 list-disc pl-5">
          {error.details.lines.map((l) => (
            <li key={l.product_id}>{l.product}: requested {Number(l.requested)}, available {Number(l.available)} (short by {Number(l.shortfall)})</li>
          ))}
        </ul>
      )}
      {error.details?.fields?.length > 0 && (
        <ul className="mt-1 list-disc pl-5">{error.details.fields.map((f, i) => <li key={i}>{f.field}: {f.message}</li>)}</ul>
      )}
    </div>
  ) : null

export const Field = ({ label: text, hint, children }) => (
  <label className="block space-y-1">
    <span className="text-sm font-medium text-stone-700">{text}</span>
    {children}
    {hint && <span className="block text-xs text-stone-500">{hint}</span>}
  </label>
)

export const PageTitle = ({ title, children }) => (
  <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
    <h1 className="text-xl font-semibold text-stone-900 sm:text-2xl">{title}</h1>
    <div className="flex flex-wrap gap-2">{children}</div>
  </div>
)

export const Empty = ({ children }) => <div className="rounded-xl border border-dashed border-stone-300 p-8 text-center text-stone-500">{children}</div>

export function Table({ head, children }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-stone-200 bg-white">
      <table className="min-w-full divide-y divide-stone-200">
        <thead className="bg-stone-50"><tr>{head.map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-stone-100">{children}</tbody>
      </table>
    </div>
  )
}

export function Pager({ page, pageSize, total, onChange }) {
  const pages = Math.max(1, Math.ceil((total || 0) / pageSize))
  if (pages <= 1) return null
  return (
    <div className="mt-3 flex items-center justify-between text-sm">
      <button className="btn-secondary" disabled={page <= 1} onClick={() => onChange(page - 1)}>Previous</button>
      <span className="text-stone-600">Page {page} of {pages}</span>
      <button className="btn-secondary" disabled={page >= pages} onClick={() => onChange(page + 1)}>Next</button>
    </div>
  )
}

export function Modal({ title, onClose, children, wide }) {
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}
        className={`max-h-[92vh] w-full overflow-y-auto rounded-t-2xl bg-white p-5 shadow-xl sm:rounded-2xl ${wide ? 'sm:max-w-3xl' : 'sm:max-w-lg'}`}>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button className="rounded p-2 text-stone-500 hover:bg-stone-100" onClick={onClose} aria-label="Close">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

/** Confirmation before irreversible actions (approve, reject, deliver). */
export function Confirm({ title, message, confirmText = 'Confirm', danger, busy, error, onConfirm, onClose, children }) {
  return (
    <Modal title={title} onClose={onClose}>
      <p className="mb-3 text-sm text-stone-700">{message}</p>
      {children}
      <div className="mt-3"><ErrorBox error={error} /></div>
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn-secondary" onClick={onClose}>Back</button>
        <button className={danger ? 'btn-danger' : 'btn-primary'} disabled={busy} onClick={onConfirm}>{busy ? 'Working…' : confirmText}</button>
      </div>
    </Modal>
  )
}

const ToastCtx = createContext(() => {})
export const useToast = () => useContext(ToastCtx)
export function ToastProvider({ children }) {
  const [items, setItems] = useState([])
  const push = useCallback((message, kind = 'ok') => {
    const id = Math.random()
    setItems((s) => [...s, { id, message, kind }])
    setTimeout(() => setItems((s) => s.filter((i) => i.id !== id)), 4500)
  }, [])
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-4 z-[60] flex flex-col items-center gap-2 px-4" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`pointer-events-auto rounded-lg px-4 py-2 text-sm text-white shadow-lg ${t.kind === 'error' ? 'bg-red-700' : t.kind === 'warn' ? 'bg-amber-600' : 'bg-farm-700'}`}>{t.message}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}
