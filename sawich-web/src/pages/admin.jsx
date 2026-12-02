import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../lib/api'
import { dateTime, money, qty, unitLabel } from '../lib/format'
import { Badge, Confirm, Empty, ErrorBox, Field, Modal, PageTitle, Pager, Skeleton, Table, useToast } from '../components/ui'

export function AdminDashboard() {
  const { data, isLoading, error, dataUpdatedAt } = useQuery({ queryKey: ['dashboard'], queryFn: () => api('/admin/dashboard'), refetchInterval: 15000 })
  if (isLoading) return <Skeleton rows={6} />
  if (error) return <ErrorBox error={error} />
  const stat = (t, v, to, tone) => <Link to={to} className={`card ${tone}`}><p className="text-sm text-stone-600">{t}</p><p className="text-3xl font-bold">{v}</p></Link>
  return (
    <div className="space-y-6">
      <PageTitle title="Dashboard"><span className="text-xs text-stone-500">Live · updated {dateTime(new Date(dataUpdatedAt).toISOString())}</span></PageTitle>
      <div className="grid gap-3 sm:grid-cols-3">
        {stat('Orders awaiting approval', data.pending_orders.count, '/admin/orders', data.pending_orders.count ? 'border-amber-300 bg-amber-50' : '')}
        {stat('Orders in delivery', data.orders_in_delivery.count, '/admin/orders', '')}
        {stat('Low-stock products', data.low_stock.length, '/admin/inventory', data.low_stock.length ? 'border-red-300 bg-red-50' : '')}
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card">
          <h2 className="mb-2 font-semibold">Live intake feed</h2>
          {!data.latest_intake.length ? <p className="text-sm text-stone-500">No intake yet.</p> : (
            <ul className="divide-y divide-stone-100 text-sm">{data.latest_intake.map((l) => (
              <li key={l.id} className="py-2"><b>{l.product_name}: +{qty(l.quantity_change)}</b>. Previous: {qty(l.previous_stock)}. New total: <b>{qty(l.new_stock)}</b>.
                <span className="block text-xs text-stone-500">Recorded by {l.recorded_by_name} at {dateTime(l.created_at)}{l.note ? ` · ${l.note}` : ''}</span></li>))}</ul>)}
        </section>
        <section className="card">
          <h2 className="mb-2 font-semibold">Low stock</h2>
          {!data.low_stock.length ? <p className="text-sm text-stone-500">All products are above their reorder level.</p> : (
            <ul className="divide-y divide-stone-100 text-sm">{data.low_stock.map((p) => (
              <li key={p.id} className="flex justify-between py-2"><span>{p.name}</span><span className="text-red-700">{qty(p.available_quantity)} available (reorder at {qty(p.reorder_level)})</span></li>))}</ul>)}
        </section>
      </div>
      <section>
        <h2 className="mb-2 font-semibold">Pending orders</h2>
        {!data.pending_orders.items.length ? <Empty>Nothing waiting for approval.</Empty> : (
          <Table head={['Order', 'Customer', 'Items', 'Total', 'Placed']}>
            {data.pending_orders.items.map((o) => <tr key={o.id}><td className="td"><Link className="text-farm-700 underline" to="/admin/orders">{o.order_number}</Link></td><td className="td">{o.customer_name}</td><td className="td">{o.items.length}</td><td className="td">{money(o.total_amount)}</td><td className="td">{dateTime(o.created_at)}</td></tr>)}
          </Table>)}
      </section>
    </div>
  )
}

const STATUSES = ['', 'PENDING_APPROVAL', 'APPROVED', 'IN_DELIVERY', 'DELIVERED', 'REJECTED', 'CANCELLED']

export function AdminOrders() {
  const qc = useQueryClient()
  const toast = useToast()
  const [status, setStatus] = useState('PENDING_APPROVAL')
  const [page, setPage] = useState(1)
  const [act, setAct] = useState(null) // {order, kind: approve|reject|cancel|assign}
  const [worker, setWorker] = useState('')
  const [reason, setReason] = useState('')
  const orders = useQuery({ queryKey: ['admin-orders', status, page], queryFn: () => api('/admin/orders', { params: { status, page, page_size: 10 } }), refetchInterval: 20000 })
  const workers = useQuery({ queryKey: ['workers'], queryFn: () => api('/admin/users', { params: { role: 'WORKER', active: true, page_size: 100 } }) })
  const stock = useQuery({ queryKey: ['admin-products'], queryFn: () => api('/admin/products', { params: { page_size: 100 } }), enabled: !!act })
  const avail = Object.fromEntries((stock.data?.items || []).map((p) => [p.id, p]))
  const close = () => { setAct(null); setWorker(''); setReason('') }
  const m = useMutation({
    mutationFn: () => {
      const id = act.order.id
      if (act.kind === 'approve') return api(`/orders/${id}/approve`, { method: 'POST', idem: act.idem, body: { worker_id: worker || null, version: act.order.version } })
      if (act.kind === 'reject') return api(`/orders/${id}/reject`, { method: 'POST', body: { reason } })
      if (act.kind === 'cancel') return api(`/orders/${id}/cancel`, { method: 'POST', body: { reason: reason || null } })
      return api(`/orders/${id}/assign`, { method: 'POST', body: { worker_id: worker } })
    },
    onSuccess: () => { toast('Done'); close(); qc.invalidateQueries({ queryKey: ['admin-orders'] }); qc.invalidateQueries({ queryKey: ['dashboard'] }); qc.invalidateQueries({ queryKey: ['admin-products'] }) },
  })
  const open = (order, kind) => { m.reset(); setAct({ order, kind, idem: crypto.randomUUID() }); setWorker(order.assigned_worker_id || '') }
  const workerSelect = (
    <Field label="Delivery worker">
      <select className="input" value={worker} onChange={(e) => setWorker(e.target.value)} required={act?.kind === 'assign'}>
        {act?.kind !== 'assign' && <option value="">Auto-assign (fewest open deliveries)</option>}
        {act?.kind === 'assign' && <option value="">Select…</option>}
        {workers.data?.items?.map((w) => <option key={w.id} value={w.id}>{w.full_name}</option>)}
      </select>
    </Field>)
  return (
    <div>
      <PageTitle title="Orders" />
      <div className="mb-3 flex flex-wrap gap-2">{STATUSES.map((s) => <button key={s} className={status === s ? 'btn-primary' : 'btn-secondary'} onClick={() => { setStatus(s); setPage(1) }}>{s ? s.replaceAll('_', ' ').toLowerCase() : 'all'}</button>)}</div>
      <ErrorBox error={orders.error} />
      {orders.isLoading ? <Skeleton /> : !orders.data?.items?.length ? <Empty>No orders with this status.</Empty> : (
        <div className="space-y-3">{orders.data.items.map((o) => (
          <div key={o.id} className="card space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Link to={`/orders/${o.id}`} className="font-semibold text-farm-700 underline">{o.order_number}</Link>
              <div className="flex items-center gap-2">{o.source === 'TENDER' && <span className="text-xs text-stone-500">tender</span>}<Badge value={o.status} /></div>
            </div>
            <p className="text-sm">{o.customer_name} · {o.contact_phone} · {money(o.total_amount)} · {dateTime(o.created_at)}</p>
            <p className="text-sm text-stone-600">{o.items.map((i) => `${i.product_name} × ${qty(i.quantity)}`).join(', ')}</p>
            {o.assigned_worker_name && <p className="text-xs text-stone-500">Worker: {o.assigned_worker_name}</p>}
            <div className="flex flex-wrap gap-2">
              {o.status === 'PENDING_APPROVAL' && <><button className="btn-primary" onClick={() => open(o, 'approve')}>Review &amp; approve</button><button className="btn-danger" onClick={() => open(o, 'reject')}>Reject</button></>}
              {['APPROVED', 'IN_DELIVERY'].includes(o.status) && <><button className="btn-secondary" onClick={() => open(o, 'assign')}>Reassign worker</button><button className="btn-secondary" onClick={() => open(o, 'cancel')}>Cancel &amp; release stock</button></>}
            </div>
          </div>))}</div>
      )}
      <Pager page={page} pageSize={10} total={orders.data?.total} onChange={setPage} />

      {act?.kind === 'approve' && (
        <Confirm title={`Approve ${act.order.order_number}`} confirmText="Approve and reserve stock" busy={m.isPending} error={m.error} onConfirm={() => m.mutate()} onClose={close}
          message="Stock for every line is checked and reserved in one step. If any line is short, nothing is approved.">
          <Table head={['Product', 'Requested', 'Available']}>
            {act.order.items.map((i) => { const a = avail[i.product_id]; const short = a && Number(a.available_quantity) < Number(i.quantity)
              return <tr key={i.id} className={short ? 'bg-red-50' : ''}><td className="td">{i.product_name}</td><td className="td">{qty(i.quantity)}</td><td className={`td ${short ? 'font-semibold text-red-700' : ''}`}>{a ? qty(a.available_quantity) : '…'}</td></tr> })}
          </Table>
          <div className="mt-3">{workerSelect}</div>
        </Confirm>)}
      {act?.kind === 'assign' && <Confirm title="Reassign worker" confirmText="Reassign" busy={m.isPending || !worker} error={m.error} onConfirm={() => m.mutate()} onClose={close} message={`Choose who delivers ${act.order.order_number}.`}>{workerSelect}</Confirm>}
      {(act?.kind === 'reject' || act?.kind === 'cancel') && (
        <Confirm title={act.kind === 'reject' ? `Reject ${act.order.order_number}` : `Cancel ${act.order.order_number}`} danger confirmText={act.kind === 'reject' ? 'Reject order' : 'Cancel order'}
          busy={m.isPending || (act.kind === 'reject' && reason.trim().length < 3)} error={m.error} onConfirm={() => m.mutate()} onClose={close}
          message={act.kind === 'reject' ? 'The customer will see this reason.' : 'Reserved stock is released and the customer and worker are notified.'}>
          <Field label={act.kind === 'reject' ? 'Reason (required)' : 'Reason (optional)'}><textarea className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        </Confirm>)}
    </div>
  )
}
