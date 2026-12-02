import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, api, postQueued } from '../lib/api'
import { dateTime, qty, unitLabel } from '../lib/format'
import { Badge, Confirm, Empty, ErrorBox, Field, PageTitle, Pager, Skeleton, Table, useToast } from '../components/ui'

export function WorkerIntake() {
  const qc = useQueryClient()
  const toast = useToast()
  const [form, setForm] = useState({ product_id: '', quantity: '', note: '' })
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [page, setPage] = useState(1)
  const products = useQuery({ queryKey: ['products', 'all'], queryFn: () => api('/products', { params: { page_size: 100 }, auth: false }) })
  const logs = useQuery({ queryKey: ['logs', 'mine', page], queryFn: () => api('/inventory/logs', { params: { page, page_size: 10, log_type: 'INTAKE' } }) })
  const submit = async (e) => {
    e.preventDefault(); setErr(null); setBusy(true)
    try {
      const { data, queued } = await postQueued('/inventory/intake', { product_id: form.product_id, quantity: form.quantity, note: form.note || null })
      if (queued) toast('No connection. Saved on this phone and will be sent automatically.', 'warn')
      else toast(`${data.product_name}: +${qty(data.quantity_change)} recorded. New total ${qty(data.new_stock)}`)
      setForm({ product_id: form.product_id, quantity: '', note: '' })
      qc.invalidateQueries({ queryKey: ['logs'] })
    } catch (ex) { setErr(ex instanceof ApiError ? ex : new Error('Something went wrong')) } finally { setBusy(false) }
  }
  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageTitle title="Record harvest / intake" />
      <form className="card space-y-4" onSubmit={submit}>
        <Field label="Product">
          <select className="input" required value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })}>
            <option value="">Select a product…</option>
            {products.data?.items?.map((p) => <option key={p.id} value={p.id}>{p.name} ({unitLabel(p.unit)})</option>)}
          </select>
        </Field>
        <Field label="Quantity"><input className="input !text-lg" type="number" inputMode="decimal" min="0.001" step="0.001" required value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
        <Field label="Source (block, field or supplier) – optional"><input className="input" maxLength={255} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
        <ErrorBox error={err} />
        <button className="btn-primary w-full !min-h-[52px] text-base" disabled={busy}>{busy ? 'Saving…' : 'Save intake'}</button>
      </form>
      <section>
        <h2 className="mb-2 font-semibold">My recent intake</h2>
        {logs.isLoading ? <Skeleton rows={3} /> : !logs.data?.items?.length ? <Empty>No intake recorded yet.</Empty> : (
          <Table head={['When', 'Product', 'Added', 'New total']}>
            {logs.data.items.map((l) => <tr key={l.id}><td className="td">{dateTime(l.created_at)}</td><td className="td">{l.product_name}</td><td className="td">+{qty(l.quantity_change)}</td><td className="td">{qty(l.new_stock)}</td></tr>)}
          </Table>
        )}
        <Pager page={page} pageSize={10} total={logs.data?.total} onChange={setPage} />
      </section>
    </div>
  )
}

export function WorkerOrders() {
  const qc = useQueryClient()
  const toast = useToast()
  const [tab, setTab] = useState('')
  const [action, setAction] = useState(null) // {order, kind}
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const { data, isLoading, error } = useQuery({ queryKey: ['worker-orders', tab], queryFn: () => api('/worker/orders', { params: { status: tab, page_size: 50 } }), refetchInterval: 30000 })
  const run = async () => {
    setBusy(true); setErr(null)
    try {
      const path = `/orders/${action.order.id}/${action.kind === 'start' ? 'start-delivery' : 'deliver'}`
      const { queued } = await postQueued(path, undefined)
      toast(queued ? 'Saved offline. It will be sent when you are back online.' : action.kind === 'start' ? 'Delivery started' : 'Delivery confirmed. Stock updated.', queued ? 'warn' : 'ok')
      setAction(null)
      qc.invalidateQueries({ queryKey: ['worker-orders'] })
    } catch (ex) { setErr(ex) } finally { setBusy(false) }
  }
  const tabs = [['', 'Open'], ['DELIVERED', 'Delivered']]
  const rows = (data?.items || []).filter((o) => (tab === '' ? ['APPROVED', 'IN_DELIVERY'].includes(o.status) : true))
  return (
    <div>
      <PageTitle title="My deliveries" />
      <div className="mb-3 flex gap-2">{tabs.map(([v, t]) => <button key={t} className={tab === v ? 'btn-primary' : 'btn-secondary'} onClick={() => setTab(v)}>{t}</button>)}</div>
      <ErrorBox error={error} />
      {isLoading ? <Skeleton /> : !rows.length ? <Empty>No orders here.</Empty> : (
        <div className="space-y-3">{rows.map((o) => (
          <div key={o.id} className="card space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2"><Link to={`/orders/${o.id}`} className="font-semibold text-farm-700 underline">{o.order_number}</Link><Badge value={o.status} /></div>
            <ul className="text-sm">{o.items.map((i) => <li key={i.id}>{i.product_name}: <b>{qty(i.quantity)} {unitLabel(i.unit)}</b></li>)}</ul>
            <p className="text-sm text-stone-600">{o.delivery_address}</p>
            <p className="text-sm">Customer: {o.customer_name} · <a className="text-farm-700 underline" href={`tel:${o.contact_phone}`}>{o.contact_phone}</a></p>
            {['APPROVED', 'IN_DELIVERY'].includes(o.status) && (
              <div className="flex flex-wrap gap-2 pt-1">
                {o.status === 'APPROVED' && <button className="btn-secondary flex-1" onClick={() => setAction({ order: o, kind: 'start' })}>Start delivery</button>}
                <button className="btn-primary flex-1" onClick={() => setAction({ order: o, kind: 'deliver' })}>Mark delivered</button>
              </div>)}
          </div>))}</div>
      )}
      {action && <Confirm title={action.kind === 'start' ? 'Start delivery?' : 'Confirm delivery?'} busy={busy} error={err} confirmText={action.kind === 'start' ? 'Start' : 'Yes, delivered'}
        message={action.kind === 'start' ? `Mark ${action.order.order_number} as on its way.` : `Confirm that ${action.order.order_number} was handed over. Stock will be deducted and this cannot be undone.`}
        onConfirm={run} onClose={() => setAction(null)} />}
    </div>
  )
}
