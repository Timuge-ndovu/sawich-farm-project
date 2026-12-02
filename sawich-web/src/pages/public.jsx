import { useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { dateTime, money, qty, unitLabel, label } from '../lib/format'
import { Badge, Empty, ErrorBox, Field, PageTitle, Pager, Skeleton, useToast } from '../components/ui'
import { homeFor, useAuth } from '../auth'
import { useCart } from '../cart'

export function About() {
  const { data } = useQuery({ queryKey: ['tenders', 'home'], queryFn: () => api('/tenders', { params: { page_size: 3 }, auth: false }) })
  return (
    <div className="space-y-8">
      <section className="rounded-2xl bg-gradient-to-br from-farm-600 to-farm-900 p-8 text-white sm:p-12">
        <h1 className="text-3xl font-bold sm:text-4xl">Fresh from Sawich Farm, straight to you</h1>
        <p className="mt-3 max-w-2xl text-farm-100">Vegetables, fruits, potatoes and cereals supplied to households, retailers, institutions and tender clients. Order online, track every delivery.</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link to="/products" className="btn bg-white text-farm-700 hover:bg-farm-50">Browse products</Link>
          <Link to="/tenders" className="btn border border-white/60 text-white hover:bg-white/10">View open tenders</Link>
        </div>
      </section>
      <section className="grid gap-4 sm:grid-cols-3">
        {[['Order online', 'Pick products, place your order and follow its status from approval to delivery.'],
          ['Honest availability', 'Stock levels update the moment produce is harvested or delivered.'],
          ['Bulk supply tenders', 'Institutions can quote on open tenders and be awarded supply contracts.']].map(([t, d]) => (
          <div key={t} className="card"><h2 className="font-semibold">{t}</h2><p className="mt-1 text-sm text-stone-600">{d}</p></div>
        ))}
      </section>
      {data?.items?.length > 0 && (
        <section>
          <h2 className="mb-2 text-lg font-semibold">Open tenders</h2>
          <div className="grid gap-3 sm:grid-cols-3">
            {data.items.map((t) => (
              <Link key={t.id} to={`/tenders/${t.id}`} className="card hover:border-farm-500">
                <p className="text-xs text-stone-500">{t.reference_no}</p><p className="font-medium">{t.title}</p>
                <p className="text-sm text-stone-600">{qty(t.quantity_required)} {unitLabel(t.unit)} of {t.product_name}</p>
                <p className="mt-1 text-xs text-amber-700">Closes {dateTime(t.closing_date)}</p>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

const CATEGORIES = ['VEGETABLE', 'FRUIT', 'POTATO', 'CEREAL', 'OTHER']
export function Products() {
  const [page, setPage] = useState(1)
  const [category, setCategory] = useState('')
  const [q, setQ] = useState('')
  const { user } = useAuth()
  const cart = useCart()
  const toast = useToast()
  const { data, isLoading, error } = useQuery({ queryKey: ['products', category, q, page], queryFn: () => api('/products', { params: { category, q, page, page_size: 12 }, auth: false }), placeholderData: (p) => p })
  return (
    <div>
      <PageTitle title="Products" />
      <div className="mb-4 grid gap-2 sm:grid-cols-[1fr_200px]">
        <input className="input" placeholder="Search products…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} aria-label="Search products" />
        <select className="input" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1) }} aria-label="Category">
          <option value="">All categories</option>{CATEGORIES.map((c) => <option key={c} value={c}>{label(c)}</option>)}
        </select>
      </div>
      <ErrorBox error={error} />
      {isLoading ? <Skeleton rows={6} /> : !data?.items?.length ? <Empty>No products match your search.</Empty> : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {data.items.map((p) => (
            <article key={p.id} className="card flex flex-col">
              {p.image_url && <img src={p.image_url} alt="" loading="lazy" className="mb-3 h-36 w-full rounded-lg object-cover" />}
              <div className="flex items-start justify-between gap-2"><h2 className="font-semibold">{p.name}</h2><Badge value={p.availability} /></div>
              <p className="text-xs text-stone-500">{label(p.category)}</p>
              {p.description && <p className="mt-1 text-sm text-stone-600">{p.description}</p>}
              <p className="mt-auto pt-3 text-lg font-semibold text-farm-700">{money(p.unit_price)} <span className="text-sm font-normal text-stone-500">/ {unitLabel(p.unit)}</span></p>
              {user?.role === 'CUSTOMER' ? (
                <button className="btn-primary mt-3" disabled={p.availability === 'OUT_OF_STOCK'} onClick={() => { cart.add(p, 1); toast(`${p.name} added to cart`) }}>
                  {p.availability === 'OUT_OF_STOCK' ? 'Out of stock' : 'Add to cart'}
                </button>
              ) : !user ? <Link to="/login" state={{ from: '/products' }} className="btn-secondary mt-3">Log in to order</Link> : null}
            </article>
          ))}
        </div>
      )}
      <Pager page={page} pageSize={12} total={data?.total} onChange={setPage} />
    </div>
  )
}

export function Tenders() {
  const [page, setPage] = useState(1)
  const { data, isLoading, error } = useQuery({ queryKey: ['tenders', page], queryFn: () => api('/tenders', { params: { page, page_size: 10 }, auth: false }) })
  return (
    <div>
      <PageTitle title="Open tenders" />
      <ErrorBox error={error} />
      {isLoading ? <Skeleton /> : !data?.items?.length ? <Empty>There are no open tenders right now. Check back soon.</Empty> : (
        <div className="grid gap-3">
          {data.items.map((t) => (
            <Link key={t.id} to={`/tenders/${t.id}`} className="card hover:border-farm-500">
              <div className="flex flex-wrap items-center justify-between gap-2"><span className="text-xs text-stone-500">{t.reference_no}</span><Badge value={t.status} /></div>
              <h2 className="font-semibold">{t.title}</h2>
              <p className="text-sm text-stone-600">{qty(t.quantity_required)} {unitLabel(t.unit)} of {t.product_name} · deliver to {t.delivery_location}</p>
              <p className="mt-1 text-xs text-amber-700">Closes {dateTime(t.closing_date)}</p>
            </Link>
          ))}
        </div>
      )}
      <Pager page={page} pageSize={10} total={data?.total} onChange={setPage} />
    </div>
  )
}

export function TenderDetail() {
  const { id } = useParams()
  const { user } = useAuth()
  const toast = useToast()
  const nav = useNavigate()
  const { data: t, isLoading, error } = useQuery({ queryKey: ['tender', id], queryFn: () => api(`/tenders/${id}`, { auth: false }) })
  const [form, setForm] = useState({ quoted_unit_price: '', quantity_offered: '', proposal_notes: '' })
  const apply = useMutation({
    mutationFn: () => api(`/tenders/${id}/applications`, { method: 'POST', body: { ...form, proposal_notes: form.proposal_notes || null } }),
    onSuccess: () => { toast('Application submitted'); nav('/my-tenders') },
  })
  if (isLoading) return <Skeleton rows={3} />
  if (error) return <ErrorBox error={error} />
  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <PageTitle title={t.title}><Badge value={t.status} /></PageTitle>
      <div className="card space-y-1 text-sm">
        <p><span className="text-stone-500">Reference:</span> {t.reference_no}</p>
        <p><span className="text-stone-500">Required:</span> {qty(t.quantity_required)} {unitLabel(t.unit)} of {t.product_name}</p>
        <p><span className="text-stone-500">Delivery location:</span> {t.delivery_location}</p>
        <p><span className="text-stone-500">Closes:</span> {dateTime(t.closing_date)}</p>
        {t.description && <p className="pt-2 text-stone-700">{t.description}</p>}
      </div>
      {t.status === 'OPEN' && (user?.role === 'CUSTOMER' ? (
        <form className="card space-y-3" onSubmit={(e) => { e.preventDefault(); apply.mutate() }}>
          <h2 className="font-semibold">Submit your quote</h2>
          <Field label={`Quoted unit price (KES per ${unitLabel(t.unit)})`}><input className="input" type="number" min="0" step="0.01" required value={form.quoted_unit_price} onChange={(e) => setForm({ ...form, quoted_unit_price: e.target.value })} /></Field>
          <Field label={`Quantity you can supply (${unitLabel(t.unit)})`}><input className="input" type="number" min="0.001" step="0.001" required value={form.quantity_offered} onChange={(e) => setForm({ ...form, quantity_offered: e.target.value })} /></Field>
          <Field label="Proposal notes (optional)"><textarea className="input" rows={3} value={form.proposal_notes} onChange={(e) => setForm({ ...form, proposal_notes: e.target.value })} /></Field>
          <ErrorBox error={apply.error} />
          <button className="btn-primary w-full" disabled={apply.isPending}>{apply.isPending ? 'Submitting…' : 'Submit application'}</button>
        </form>
      ) : !user ? (
        <div className="card text-center"><p className="mb-3 text-sm text-stone-600">Log in or register as a customer to apply.</p><Link to="/login" state={{ from: `/tenders/${id}` }} className="btn-primary">Log in</Link></div>
      ) : <p className="text-sm text-stone-500">Only customer accounts can apply to tenders.</p>)}
    </div>
  )
}

export function Contact() {
  return (
    <div className="mx-auto max-w-xl space-y-3">
      <PageTitle title="Contact us" />
      <div className="card space-y-2 text-sm">
        <p>For orders, tenders and delivery questions, contact the Sawich Farm office.</p>
        <p><span className="text-stone-500">Phone:</span> <a className="text-farm-700 underline" href="tel:+254700000000">+254 700 000 000</a></p>
        <p><span className="text-stone-500">Email:</span> <a className="text-farm-700 underline" href="mailto:info@sawichfarm.co.ke">info@sawichfarm.co.ke</a></p>
        <p className="text-xs text-stone-500">Replace these placeholder contact details with the farm's real ones before launch.</p>
      </div>
    </div>
  )
}

export function Login() {
  const { login } = useAuth()
  const nav = useNavigate()
  const loc = useLocation()
  const [form, setForm] = useState({ email: '', password: '' })
  const [forgot, setForgot] = useState(false)
  const m = useMutation({
    mutationFn: () => login(form.email, form.password),
    onSuccess: (u) => nav(u.role === 'CUSTOMER' ? loc.state?.from || '/' : homeFor(u.role), { replace: true }),
  })
  const f = useMutation({ mutationFn: () => api('/auth/password/forgot', { method: 'POST', body: { email: form.email }, auth: false }) })
  return (
    <div className="mx-auto max-w-sm">
      <PageTitle title={forgot ? 'Reset your password' : 'Log in'} />
      <form className="card space-y-3" onSubmit={(e) => { e.preventDefault(); forgot ? f.mutate() : m.mutate() }}>
        <Field label="Email"><input className="input" type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
        {!forgot && <Field label="Password"><input className="input" type="password" autoComplete="current-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>}
        <ErrorBox error={forgot ? f.error : m.error} />
        {f.isSuccess && forgot && <p className="rounded-lg bg-green-50 p-3 text-sm text-green-800">If an account exists for that email, a reset link has been sent.</p>}
        <button className="btn-primary w-full" disabled={m.isPending || f.isPending}>{forgot ? 'Send reset link' : m.isPending ? 'Logging in…' : 'Log in'}</button>
        <div className="flex justify-between text-sm">
          <button type="button" className="text-farm-700 underline" onClick={() => setForgot(!forgot)}>{forgot ? 'Back to log in' : 'Forgot password?'}</button>
          <Link to="/register" className="text-farm-700 underline">Create account</Link>
        </div>
      </form>
    </div>
  )
}

export function Register() {
  const { register } = useAuth()
  const nav = useNavigate()
  const [form, setForm] = useState({ full_name: '', email: '', phone: '', password: '', organization_name: '', consent: false })
  const m = useMutation({
    mutationFn: () => register({ ...form, organization_name: form.organization_name || null }),
    onSuccess: () => nav('/products'),
  })
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  return (
    <div className="mx-auto max-w-md">
      <PageTitle title="Create a customer account" />
      <form className="card space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        <Field label="Full name"><input className="input" required minLength={2} autoComplete="name" value={form.full_name} onChange={set('full_name')} /></Field>
        <Field label="Email"><input className="input" type="email" required autoComplete="email" value={form.email} onChange={set('email')} /></Field>
        <Field label="Phone" hint="For example +254712345678"><input className="input" type="tel" required autoComplete="tel" value={form.phone} onChange={set('phone')} /></Field>
        <Field label="Organisation (optional)"><input className="input" value={form.organization_name} onChange={set('organization_name')} /></Field>
        <Field label="Password" hint="At least 8 characters, with a letter and a number."><input className="input" type="password" required minLength={8} autoComplete="new-password" value={form.password} onChange={set('password')} /></Field>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1 h-5 w-5" checked={form.consent} onChange={set('consent')} required />
          <span>I agree that Sawich Farm collects my name, contact details and order history only to process my orders and tenders, as described under the Kenya Data Protection Act, 2019. I can ask to see or correct my data at any time.</span>
        </label>
        <ErrorBox error={m.error} />
        <button className="btn-primary w-full" disabled={m.isPending || !form.consent}>{m.isPending ? 'Creating…' : 'Register'}</button>
      </form>
    </div>
  )
}

export function ResetPassword() {
  const [sp] = useSearchParams()
  const nav = useNavigate()
  const toast = useToast()
  const [pw, setPw] = useState('')
  const m = useMutation({
    mutationFn: () => api('/auth/password/reset', { method: 'POST', body: { token: sp.get('token'), new_password: pw }, auth: false }),
    onSuccess: () => { toast('Password updated. Please log in.'); nav('/login') },
  })
  return (
    <div className="mx-auto max-w-sm">
      <PageTitle title="Choose a new password" />
      <form className="card space-y-3" onSubmit={(e) => { e.preventDefault(); m.mutate() }}>
        <Field label="New password"><input className="input" type="password" required minLength={8} autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        <ErrorBox error={m.error} />
        <button className="btn-primary w-full" disabled={m.isPending}>Update password</button>
      </form>
    </div>
  )
}
