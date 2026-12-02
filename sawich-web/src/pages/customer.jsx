import { useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../lib/api'
import { dateTime, money, qty, unitLabel } from '../lib/format'
import { Badge, Confirm, Empty, ErrorBox, Field, PageTitle, Pager, Skeleton, Table, useToast } from '../components/ui'
import { useAuth } from '../auth'
import { useCart } from '../cart'

export function Cart() {
  const cart = useCart()
  const { user } = useAuth()
  const nav = useNavigate()
  const toast = useToast()
  const qc = useQueryClient()
  const [form, setForm] = useState({ delivery_address: user?.address || '', contact_phone: user?.phone || '', notes: '' })
  const idem = useRef(crypto.randomUUID()) // one key per checkout attempt: a double tap cannot create two orders
  const total = cart.lines.reduce((s, l) => s + Number(l.quantity) * Number(l.unit_price), 0)
  const place = useMutation({
    mutationFn: () => api('/orders', { method: 'POST', idem: idem.current, body: {
      items: cart.lines.map((l) => ({ product_id: l.product_id, quantity: String(l.quantity) })),
      delivery_address: form.delivery_address, contact_phone: form.contact_phone, notes: form.notes || null } }),
    onSuccess: (o) => { cart.clear(); idem.current = crypto.randomUUID(); qc.invalidateQueries({ queryKey: ['orders'] }); toast(`Order ${o.order_number} placed. Awaiting approval.`); nav(`/orders/${o.id}`) },
  })
  if (!cart.lines.length) return <Empty>Your cart is empty. <Link to="/products" className="text-farm-700 underline">Browse products</Link></Empty>
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
      <div>
        <PageTitle title="Your cart" />
        <div className="space-y-2">
          {cart.lines.map((l) => (
            <div key={l.product_id} className="card flex flex-wrap items-center gap-3">
              <div className="min-w-[140px] flex-1"><p className="font-medium">{l.name}</p><p className="text-sm text-stone-500">{money(l.unit_price)} / {unitLabel(l.unit)}</p></div>
              <input className="input !w-28" type="number" min="0.001" step="0.001" aria-label={`Quantity of ${l.name}`} value={l.quantity} onChange={(e) => cart.setQuantity(l.product_id, e.target.value)} />
              <p className="w-28 text-right font-medium">{money(Number(l.quantity) * Number(l.unit_price))}</p>
              <button className="btn-secondary" onClick={() => cart.remove(l.product_id)} aria-label={`Remove ${l.name}`}>✕</button>
            </div>
          ))}
        </div>
        <p className="mt-3 text-right text-lg font-semibold">Estimated total: {money(total)}</p>
        <p className="text-right text-xs text-stone-500">Final prices are confirmed when the order is placed. Payment is arranged with the farm offline.</p>
      </div>
      <form className="card h-fit space-y-3" onSubmit={(e) => { e.preventDefault(); place.mutate() }}>
        <h2 className="font-semibold">Delivery details</h2>
        <Field label="Delivery address"><textarea className="input" rows={3} required minLength={5} value={form.delivery_address} onChange={(e) => setForm({ ...form, delivery_address: e.target.value })} /></Field>
        <Field label="Contact phone"><input className="input" type="tel" required value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} /></Field>
        <Field label="Notes (optional)"><textarea className="input" rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
        <ErrorBox error={place.error} />
        <button className="btn-primary w-full" disabled={place.isPending}>{place.isPending ? 'Placing order…' : 'Place order'}</button>
      </form>
    </div>
  )
}

export function MyOrders() {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useQuery({ queryKey: ['orders', 'mine', page], queryFn: () => api('/orders/mine', { params: { page, page_size: 10 } }) })
  return (
    <div>
      <PageTitle title="My orders" />
      <ErrorBox error={error} />
      {isLoading ? <Skeleton /> : !data?.items?.length ? <Empty>You have not placed any orders yet.</Empty> : (
        <div className="space-y-3">{data.items.map((o) => (
          <Link key={o.id} to={`/orders/${o.id}`} className="card block hover:border-farm-500">
            <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-semibold">{o.order_number}</span><Badge value={o.status} /></div>
            <p className="text-sm text-stone-600">{o.items.map((i) => `${i.product_name} × ${qty(i.quantity)}`).join(', ')}</p>
            <p className="mt-1 flex justify-between text-sm"><span className="text-stone-500">{dateTime(o.created_at)}</span><span className="font-medium">{money(o.total_amount)}</span></p>
          </Link>))}</div>
      )}
      <Pager page={page} pageSize={10} total={data?.total} onChange={setPage} />
    </div>
  )
}

/** Shared by customer, worker and admin (the API only returns orders the caller may see). */
export function OrderDetail() {
  const { id } = useParams()
  const { user } = useAuth()
  const qc = useQueryClient()
  const toast = useToast()
  const [confirm, setConfirm] = useState(false)
  const { data: o, isLoading, error } = useQuery({ queryKey: ['order', id], queryFn: () => api(`/orders/${id}`) })
  const cancel = useMutation({
    mutationFn: () => api(`/orders/${id}/cancel`, { method: 'POST', body: {} }),
    onSuccess: () => { setConfirm(false); toast('Order cancelled'); qc.invalidateQueries({ queryKey: ['order', id] }); qc.invalidateQueries({ queryKey: ['orders'] }) },
  })
  if (isLoading) return <Skeleton rows={4} />
  if (error) return <ErrorBox error={error} />
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageTitle title={`Order ${o.order_number}`}><Badge value={o.status} />{o.source === 'TENDER' && <Badge value="AWARDED" />}</PageTitle>
      <div className="card grid gap-1 text-sm sm:grid-cols-2">
        <p><span className="text-stone-500">Customer:</span> {o.customer_name}</p>
        <p><span className="text-stone-500">Placed:</span> {dateTime(o.created_at)}</p>
        <p><span className="text-stone-500">Deliver to:</span> {o.delivery_address}</p>
        <p><span className="text-stone-500">Phone:</span> {o.contact_phone}</p>
        {o.assigned_worker_name && <p><span className="text-stone-500">Delivery by:</span> {o.assigned_worker_name}</p>}
        {o.rejection_reason && <p className="sm:col-span-2 text-red-700"><span className="font-medium">Rejected:</span> {o.rejection_reason}</p>}
        {o.notes && <p className="sm:col-span-2"><span className="text-stone-500">Notes:</span> {o.notes}</p>}
      </div>
      <Table head={['Product', 'Quantity', 'Unit price', 'Total']}>
        {o.items.map((i) => <tr key={i.id}><td className="td">{i.product_name}</td><td className="td">{qty(i.quantity)} {unitLabel(i.unit)}</td><td className="td">{money(i.unit_price)}</td><td className="td">{money(i.line_total)}</td></tr>)}
        <tr className="bg-stone-50 font-semibold"><td className="td" colSpan={3}>Total</td><td className="td">{money(o.total_amount)}</td></tr>
      </Table>
      <div className="card">
        <h2 className="mb-2 font-semibold">Status history</h2>
        <ol className="space-y-1 border-l-2 border-farm-200 pl-4 text-sm">
          {o.history.map((h) => <li key={h.id}><Badge value={h.to_status} /> <span className="text-stone-500">{dateTime(h.created_at)}</span>{h.reason && <span className="text-stone-600"> – {h.reason}</span>}</li>)}
        </ol>
      </div>
      {user.role === 'CUSTOMER' && o.status === 'PENDING_APPROVAL' && <button className="btn-danger" onClick={() => setConfirm(true)}>Cancel order</button>}
      {confirm && <Confirm title="Cancel this order?" message="You can only cancel while the order is pending approval." danger confirmText="Cancel order" busy={cancel.isPending} error={cancel.error} onConfirm={() => cancel.mutate()} onClose={() => setConfirm(false)} />}
    </div>
  )
}

export function MyApplications() {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useQuery({ queryKey: ['applications', 'mine', page], queryFn: () => api('/tenders/applications/mine', { params: { page, page_size: 10 } }) })
  return (
    <div>
      <PageTitle title="My tender applications" />
      <ErrorBox error={error} />
      {isLoading ? <Skeleton /> : !data?.items?.length ? <Empty>You have not applied to any tenders. <Link to="/tenders" className="text-farm-700 underline">See open tenders</Link></Empty> : (
        <div className="space-y-3">{data.items.map((a) => (
          <div key={a.id} className="card">
            <div className="flex flex-wrap items-center justify-between gap-2"><span className="font-semibold">{a.tender_title}</span><Badge value={a.status} /></div>
            <p className="text-xs text-stone-500">{a.tender_reference} · applied {dateTime(a.created_at)}</p>
            <p className="text-sm">Quote {money(a.quoted_unit_price)} for {qty(a.quantity_offered)}</p>
            {a.rejection_reason && <p className="text-sm text-red-700">Reason: {a.rejection_reason}</p>}
          </div>))}</div>
      )}
      <Pager page={page} pageSize={10} total={data?.total} onChange={setPage} />
    </div>
  )
}
