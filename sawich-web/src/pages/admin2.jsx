import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, downloadReport } from '../lib/api'
import { date, dateTime, eatLocalToIso, label, money, qty, unitLabel } from '../lib/format'
import { Badge, Confirm, Empty, ErrorBox, Field, Modal, PageTitle, Pager, Skeleton, Table, useToast } from '../components/ui'

const CATS = ['VEGETABLE', 'FRUIT', 'POTATO', 'CEREAL', 'OTHER']
const UNITS = ['KG', 'BAG', 'CRATE', 'TONNE', 'PIECE']
const useProducts = () => useQuery({ queryKey: ['admin-products'], queryFn: () => api('/admin/products', { params: { page_size: 100 } }) })

// ------------------------------------------------------------------ products
export function AdminProducts() {
  const qc = useQueryClient()
  const toast = useToast()
  const { data, isLoading, error } = useProducts()
  const [edit, setEdit] = useState(null)
  const blank = { name: '', category: 'VEGETABLE', unit: 'KG', unit_price: '', reorder_level: '0', description: '', image_url: '' }
  const save = useMutation({
    mutationFn: () => {
      const body = { ...edit, description: edit.description || null, image_url: edit.image_url || null }
      return edit.id ? api(`/products/${edit.id}`, { method: 'PUT', body }) : api('/products', { method: 'POST', body })
    },
    onSuccess: () => { toast('Product saved'); setEdit(null); qc.invalidateQueries({ queryKey: ['admin-products'] }) },
  })
  const toggle = useMutation({
    mutationFn: (p) => api(`/products/${p.id}/status`, { method: 'PATCH', body: { is_active: !p.is_active } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin-products'] }),
  })
  const set = (k) => (e) => setEdit({ ...edit, [k]: e.target.value })
  return (
    <div>
      <PageTitle title="Products"><button className="btn-primary" onClick={() => { save.reset(); setEdit(blank) }}>Add product</button></PageTitle>
      <ErrorBox error={error || toggle.error} />
      {isLoading ? <Skeleton /> : (
        <Table head={['Product', 'Category', 'Price', 'Stock', 'Reserved', 'Available', 'Status', '']}>
          {data.items.map((p) => (
            <tr key={p.id} className={p.is_active ? '' : 'opacity-60'}>
              <td className="td font-medium">{p.name}</td><td className="td">{label(p.category)}</td><td className="td">{money(p.unit_price)}/{unitLabel(p.unit)}</td>
              <td className="td">{qty(p.stock_quantity)}</td><td className="td">{qty(p.reserved_quantity)}</td><td className="td"><Badge value={p.availability} /> {qty(p.available_quantity)}</td>
              <td className="td">{p.is_active ? 'Active' : 'Inactive'}</td>
              <td className="td whitespace-nowrap"><button className="btn-secondary !min-h-[36px]" onClick={() => { save.reset(); setEdit({ ...p, description: p.description || '', image_url: p.image_url || '' }) }}>Edit</button>{' '}
                <button className="btn-secondary !min-h-[36px]" onClick={() => toggle.mutate(p)}>{p.is_active ? 'Deactivate' : 'Activate'}</button></td>
            </tr>))}
        </Table>)}
      <p className="mt-2 text-xs text-stone-500">New products start with zero stock. Add stock through Intake so the stock log stays complete.</p>
      {edit && (
        <Modal title={edit.id ? `Edit ${edit.name}` : 'New product'} onClose={() => setEdit(null)}>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
            <Field label="Name"><input className="input" required value={edit.name} onChange={set('name')} /></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Category"><select className="input" value={edit.category} onChange={set('category')}>{CATS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select></Field>
              <Field label="Unit"><select className="input" value={edit.unit} onChange={set('unit')}>{UNITS.map((u) => <option key={u} value={u}>{unitLabel(u)}</option>)}</select></Field>
              <Field label="Unit price (KES)"><input className="input" type="number" min="0" step="0.01" required value={edit.unit_price} onChange={set('unit_price')} /></Field>
              <Field label="Reorder level"><input className="input" type="number" min="0" step="0.001" required value={edit.reorder_level} onChange={set('reorder_level')} /></Field>
            </div>
            <Field label="Description"><textarea className="input" rows={2} value={edit.description} onChange={set('description')} /></Field>
            <Field label="Image URL"><input className="input" type="url" value={edit.image_url} onChange={set('image_url')} /></Field>
            <ErrorBox error={save.error} />
            <button className="btn-primary w-full" disabled={save.isPending}>Save</button>
          </form>
        </Modal>)}
    </div>
  )
}

// ------------------------------------------------------------------ inventory
export function AdminInventory() {
  const qc = useQueryClient()
  const toast = useToast()
  const [page, setPage] = useState(1)
  const [filter, setFilter] = useState({ product_id: '', log_type: '' })
  const [form, setForm] = useState(null) // {kind: intake|adjust}
  const summary = useQuery({ queryKey: ['inv-summary'], queryFn: () => api('/inventory/summary'), refetchInterval: 20000 })
  const logs = useQuery({ queryKey: ['inv-logs', filter, page], queryFn: () => api('/inventory/logs', { params: { ...filter, page, page_size: 15 } }) })
  const send = useMutation({
    mutationFn: () => form.kind === 'intake'
      ? api('/inventory/intake', { method: 'POST', idem: form.idem, body: { product_id: form.product_id, quantity: form.quantity, note: form.note || null } })
      : api('/inventory/adjustments', { method: 'POST', idem: form.idem, body: { product_id: form.product_id, quantity_change: form.quantity, reason: form.note } }),
    onSuccess: () => { toast('Stock updated'); setForm(null); ['inv-summary', 'inv-logs', 'admin-products', 'dashboard'].forEach((k) => qc.invalidateQueries({ queryKey: [k] })) },
  })
  const open = (kind) => { send.reset(); setForm({ kind, product_id: '', quantity: '', note: '', idem: crypto.randomUUID() }) }
  return (
    <div className="space-y-6">
      <PageTitle title="Stock"><button className="btn-primary" onClick={() => open('intake')}>Record intake</button><button className="btn-secondary" onClick={() => open('adjust')}>Adjust stock</button></PageTitle>
      <ErrorBox error={summary.error} />
      {summary.isLoading ? <Skeleton /> : (
        <Table head={['Product', 'Stock', 'Reserved', 'Available', 'Reorder at', 'Flag']}>
          {summary.data.items.map((p) => <tr key={p.id}><td className="td font-medium">{p.name}</td><td className="td">{qty(p.stock_quantity)}</td><td className="td">{qty(p.reserved_quantity)}</td><td className="td">{qty(p.available_quantity)}</td><td className="td">{qty(p.reorder_level)}</td><td className="td">{p.low_stock && <Badge value="LOW_STOCK" />}</td></tr>)}
        </Table>)}
      <section>
        <h2 className="mb-2 font-semibold">Stock log</h2>
        <div className="mb-3 grid gap-2 sm:grid-cols-2">
          <select className="input" aria-label="Product" value={filter.product_id} onChange={(e) => { setFilter({ ...filter, product_id: e.target.value }); setPage(1) }}><option value="">All products</option>{summary.data?.items.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
          <select className="input" aria-label="Type" value={filter.log_type} onChange={(e) => { setFilter({ ...filter, log_type: e.target.value }); setPage(1) }}><option value="">All movements</option><option value="INTAKE">Intake</option><option value="DELIVERY_DEDUCTION">Delivery deduction</option><option value="ADJUSTMENT">Adjustment</option></select>
        </div>
        {logs.isLoading ? <Skeleton /> : !logs.data?.items?.length ? <Empty>No stock movements.</Empty> : (
          <Table head={['When', 'Product', 'Type', 'Change', 'Before', 'After', 'By', 'Note']}>
            {logs.data.items.map((l) => <tr key={l.id}><td className="td whitespace-nowrap">{dateTime(l.created_at)}</td><td className="td">{l.product_name}</td><td className="td"><Badge value={l.log_type} /></td>
              <td className={`td font-medium ${Number(l.quantity_change) < 0 ? 'text-red-700' : 'text-green-700'}`}>{Number(l.quantity_change) > 0 ? '+' : ''}{qty(l.quantity_change)}</td>
              <td className="td">{qty(l.previous_stock)}</td><td className="td">{qty(l.new_stock)}</td><td className="td">{l.recorded_by_name}</td><td className="td">{l.order_number || l.note || ''}</td></tr>)}
          </Table>)}
        <Pager page={page} pageSize={15} total={logs.data?.total} onChange={setPage} />
      </section>
      {form && (
        <Modal title={form.kind === 'intake' ? 'Record intake' : 'Adjust stock'} onClose={() => setForm(null)}>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
            <Field label="Product"><select className="input" required value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })}><option value="">Select…</option>{summary.data?.items.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
            <Field label={form.kind === 'intake' ? 'Quantity' : 'Change (use a minus sign to remove stock)'}><input className="input" type="number" step="0.001" required min={form.kind === 'intake' ? '0.001' : undefined} value={form.quantity} onChange={(e) => setForm({ ...form, quantity: e.target.value })} /></Field>
            <Field label={form.kind === 'intake' ? 'Source (optional)' : 'Reason (required, logged)'}><input className="input" required={form.kind !== 'intake'} minLength={form.kind === 'intake' ? 0 : 3} maxLength={255} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
            <ErrorBox error={send.error} />
            <button className="btn-primary w-full" disabled={send.isPending}>Save</button>
          </form>
        </Modal>)}
    </div>
  )
}

// ------------------------------------------------------------------ tenders
export function AdminTenders() {
  const qc = useQueryClient()
  const toast = useToast()
  const products = useProducts()
  const tenders = useQuery({ queryKey: ['admin-tenders'], queryFn: () => api('/admin/tenders', { params: { page_size: 50 } }) })
  const [form, setForm] = useState(null)
  const [reviewing, setReviewing] = useState(null)
  const [reject, setReject] = useState(null)
  const [reason, setReason] = useState('')
  const refresh = () => ['admin-tenders', 'tender-apps', 'dashboard', 'admin-products'].forEach((k) => qc.invalidateQueries({ queryKey: [k] }))
  const create = useMutation({
    mutationFn: (publish) => api('/tenders', { method: 'POST', body: { ...form, description: form.description || null, opening_date: eatLocalToIso(form.opening), closing_date: eatLocalToIso(form.closing), publish } }),
    onSuccess: () => { toast('Tender saved'); setForm(null); refresh() },
  })
  const close = useMutation({ mutationFn: (id) => api(`/tenders/${id}/close`, { method: 'POST' }), onSuccess: () => { toast('Tender closed'); refresh() } })
  const apps = useQuery({ queryKey: ['tender-apps', reviewing?.id], enabled: !!reviewing, queryFn: () => api(`/tenders/${reviewing.id}/applications`, { params: { page_size: 100 } }) })
  const approve = useMutation({ mutationFn: (id) => api(`/tender-applications/${id}/approve`, { method: 'POST', body: {} }), onSuccess: (r) => { toast(`Awarded. Order ${r.order.order_number} created.`); setReviewing(null); refresh() } })
  const rej = useMutation({ mutationFn: () => api(`/tender-applications/${reject.id}/reject`, { method: 'POST', body: { reason } }), onSuccess: () => { toast('Application rejected'); setReject(null); setReason(''); refresh() } })
  const f = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  return (
    <div>
      <PageTitle title="Tenders"><button className="btn-primary" onClick={() => { create.reset(); setForm({ title: '', description: '', product_id: '', quantity_required: '', delivery_location: '', opening: '', closing: '' }) }}>New tender</button></PageTitle>
      <ErrorBox error={tenders.error || close.error} />
      {tenders.isLoading ? <Skeleton /> : !tenders.data?.items?.length ? <Empty>No tenders yet.</Empty> : (
        <Table head={['Reference', 'Title', 'Required', 'Closes', 'Status', '']}>
          {tenders.data.items.map((t) => <tr key={t.id}><td className="td">{t.reference_no}</td><td className="td font-medium">{t.title}</td><td className="td">{qty(t.quantity_required)} {unitLabel(t.unit)} {t.product_name}</td><td className="td">{dateTime(t.closing_date)}</td><td className="td"><Badge value={t.status} /></td>
            <td className="td whitespace-nowrap">{['OPEN', 'CLOSED', 'AWARDED'].includes(t.status) && <button className="btn-secondary !min-h-[36px]" onClick={() => { approve.reset(); setReviewing(t) }}>Applications</button>}{' '}
              {t.status === 'OPEN' && <button className="btn-secondary !min-h-[36px]" onClick={() => close.mutate(t.id)}>Close</button>}</td></tr>)}
        </Table>)}
      {form && (
        <Modal title="New tender" onClose={() => setForm(null)}>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); create.mutate(true) }}>
            <Field label="Title"><input className="input" required minLength={3} value={form.title} onChange={f('title')} /></Field>
            <Field label="Product"><select className="input" required value={form.product_id} onChange={f('product_id')}><option value="">Select…</option>{products.data?.items.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
            <Field label="Quantity required"><input className="input" type="number" min="0.001" step="0.001" required value={form.quantity_required} onChange={f('quantity_required')} /></Field>
            <Field label="Delivery location"><input className="input" required value={form.delivery_location} onChange={f('delivery_location')} /></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Opens (EAT)"><input className="input" type="datetime-local" required value={form.opening} onChange={f('opening')} /></Field>
              <Field label="Closes (EAT)"><input className="input" type="datetime-local" required value={form.closing} onChange={f('closing')} /></Field>
            </div>
            <Field label="Description"><textarea className="input" rows={3} value={form.description} onChange={f('description')} /></Field>
            <ErrorBox error={create.error} />
            <div className="flex gap-2"><button type="button" className="btn-secondary flex-1" disabled={create.isPending} onClick={(e) => { if (e.currentTarget.form.reportValidity()) create.mutate(false) }}>Save as draft</button><button className="btn-primary flex-1" disabled={create.isPending}>Publish</button></div>
          </form>
        </Modal>)}
      {reviewing && (
        <Modal wide title={`Applications: ${reviewing.title}`} onClose={() => setReviewing(null)}>
          <p className="mb-3 text-sm text-stone-600">Requires {qty(reviewing.quantity_required)} {unitLabel(reviewing.unit)} of {reviewing.product_name}. Approving checks and reserves stock, awards the tender and creates an approved order. Cheapest quote is listed first.</p>
          <ErrorBox error={approve.error} />
          {apps.isLoading ? <Skeleton rows={2} /> : !apps.data?.items?.length ? <Empty>No applications yet.</Empty> : (
            <div className="space-y-2">{apps.data.items.map((a) => (
              <div key={a.id} className="card flex flex-wrap items-center justify-between gap-3">
                <div><p className="font-medium">{a.customer_name} <Badge value={a.status} /></p><p className="text-sm">{money(a.quoted_unit_price)} / {unitLabel(reviewing.unit)} · offers {qty(a.quantity_offered)} · total {money(Number(a.quoted_unit_price) * Number(a.quantity_offered))}</p>{a.proposal_notes && <p className="text-sm text-stone-600">{a.proposal_notes}</p>}<p className="text-xs text-stone-500">Applied {dateTime(a.created_at)}</p></div>
                {a.status === 'SUBMITTED' && reviewing.status !== 'AWARDED' && <div className="flex gap-2"><button className="btn-primary" disabled={approve.isPending} onClick={() => approve.mutate(a.id)}>Approve</button><button className="btn-danger" onClick={() => { setReason(''); rej.reset(); setReject(a) }}>Reject</button></div>}
              </div>))}</div>)}
        </Modal>)}
      {reject && <Confirm title="Reject application" danger confirmText="Reject" busy={rej.isPending || reason.trim().length < 3} error={rej.error} onConfirm={() => rej.mutate()} onClose={() => setReject(null)} message={`Tell ${reject.customer_name} why.`}><Field label="Reason"><textarea className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field></Confirm>}
    </div>
  )
}

// ------------------------------------------------------------------ users
export function AdminUsers() {
  const qc = useQueryClient()
  const toast = useToast()
  const [role, setRole] = useState('')
  const [page, setPage] = useState(1)
  const [form, setForm] = useState(null)
  const users = useQuery({ queryKey: ['admin-users', role, page], queryFn: () => api('/admin/users', { params: { role, page, page_size: 15 } }) })
  const create = useMutation({ mutationFn: () => api('/admin/users', { method: 'POST', body: form }), onSuccess: () => { toast('Account created'); setForm(null); qc.invalidateQueries({ queryKey: ['admin-users'] }); qc.invalidateQueries({ queryKey: ['workers'] }) } })
  const toggle = useMutation({ mutationFn: (u) => api(`/admin/users/${u.id}`, { method: 'PATCH', body: { is_active: !u.is_active } }), onSuccess: () => qc.invalidateQueries({ queryKey: ['admin-users'] }) })
  const f = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  return (
    <div>
      <PageTitle title="Users"><button className="btn-primary" onClick={() => { create.reset(); setForm({ full_name: '', email: '', phone: '', password: '', role: 'WORKER' }) }}>Add worker / admin</button></PageTitle>
      <div className="mb-3 flex flex-wrap gap-2">{['', 'CUSTOMER', 'WORKER', 'ADMIN'].map((r) => <button key={r} className={role === r ? 'btn-primary' : 'btn-secondary'} onClick={() => { setRole(r); setPage(1) }}>{r ? label(r) + 's' : 'All'}</button>)}</div>
      <ErrorBox error={users.error || toggle.error} />
      {users.isLoading ? <Skeleton /> : (
        <Table head={['Name', 'Email', 'Phone', 'Role', 'Last login', 'Status', '']}>
          {users.data.items.map((u) => <tr key={u.id}><td className="td font-medium">{u.full_name}</td><td className="td">{u.email}</td><td className="td">{u.phone}</td><td className="td"><Badge value={u.role} /></td><td className="td">{dateTime(u.last_login_at)}</td><td className="td">{u.is_active ? 'Active' : 'Deactivated'}</td>
            <td className="td"><button className="btn-secondary !min-h-[36px]" onClick={() => toggle.mutate(u)}>{u.is_active ? 'Deactivate' : 'Activate'}</button></td></tr>)}
        </Table>)}
      <Pager page={page} pageSize={15} total={users.data?.total} onChange={setPage} />
      {form && (
        <Modal title="New staff account" onClose={() => setForm(null)}>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); create.mutate() }}>
            <Field label="Full name"><input className="input" required value={form.full_name} onChange={f('full_name')} /></Field>
            <Field label="Email"><input className="input" type="email" required value={form.email} onChange={f('email')} /></Field>
            <Field label="Phone"><input className="input" type="tel" required value={form.phone} onChange={f('phone')} /></Field>
            <Field label="Role"><select className="input" value={form.role} onChange={f('role')}><option value="WORKER">Worker</option><option value="ADMIN">Admin</option></select></Field>
            <Field label="Temporary password" hint="At least 8 characters with a letter and a number. Ask them to change it after first login."><input className="input" type="text" required minLength={8} value={form.password} onChange={f('password')} /></Field>
            <ErrorBox error={create.error} />
            <button className="btn-primary w-full" disabled={create.isPending}>Create account</button>
          </form>
        </Modal>)}
    </div>
  )
}

// ------------------------------------------------------------------ reports
const REPORTS = [['stock', 'Stock'], ['orders', 'Orders'], ['tenders', 'Tenders'], ['workers', 'Workers']]
export function AdminReports() {
  const [name, setName] = useState('stock')
  const [range, setRange] = useState({ from: '', to: '' })
  const params = { date_from: range.from ? `${range.from}T00:00:00+03:00` : '', date_to: range.to ? `${range.to}T23:59:59+03:00` : '' }
  const { data, isLoading, error } = useQuery({ queryKey: ['report', name, params], queryFn: () => api(`/reports/${name}`, { params }) })
  const [dlErr, setDlErr] = useState(null)
  const cols = data?.items?.[0] ? Object.keys(data.items[0]) : []
  return (
    <div>
      <PageTitle title="Reports"><button className="btn-primary" onClick={() => downloadReport(name, params).catch(setDlErr)}>Export CSV</button></PageTitle>
      <div className="mb-3 flex flex-wrap gap-2">{REPORTS.map(([v, t]) => <button key={v} className={name === v ? 'btn-primary' : 'btn-secondary'} onClick={() => setName(v)}>{t}</button>)}</div>
      <div className="mb-3 grid max-w-md grid-cols-2 gap-3">
        <Field label="From"><input className="input" type="date" value={range.from} onChange={(e) => setRange({ ...range, from: e.target.value })} /></Field>
        <Field label="To"><input className="input" type="date" value={range.to} onChange={(e) => setRange({ ...range, to: e.target.value })} /></Field>
      </div>
      <ErrorBox error={error || dlErr} />
      {isLoading ? <Skeleton /> : !data?.items?.length ? <Empty>No data for this report and period.</Empty> : (
        <Table head={cols.map(label)}>{data.items.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c} className="td">{String(r[c])}</td>)}</tr>)}</Table>)}
    </div>
  )
}
