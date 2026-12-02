import { useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useAuth } from '../auth'
import { useCart } from '../cart'
import { api, queueLength } from '../lib/api'
import { dateTime } from '../lib/format'

const LINKS = {
  PUBLIC: [['/', 'Home'], ['/products', 'Products'], ['/tenders', 'Open tenders'], ['/contact', 'Contact']],
  CUSTOMER: [['/orders', 'My orders'], ['/my-tenders', 'My tenders']],
  WORKER: [['/worker', 'Intake'], ['/worker/orders', 'Deliveries']],
  ADMIN: [['/admin', 'Dashboard'], ['/admin/orders', 'Orders'], ['/admin/products', 'Products'], ['/admin/inventory', 'Stock'],
    ['/admin/tenders', 'Tenders'], ['/admin/users', 'Users'], ['/admin/reports', 'Reports']],
}

function NotificationBell() {
  const [open, setOpen] = useState(false)
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['notifications'], queryFn: () => api('/notifications', { params: { page_size: 15 } }), refetchInterval: 20000 })
  const readAll = async () => { await api('/notifications/read-all', { method: 'POST' }); qc.invalidateQueries({ queryKey: ['notifications'] }) }
  const markOne = async (n) => { if (!n.is_read) { await api(`/notifications/${n.id}/read`, { method: 'PATCH' }); qc.invalidateQueries({ queryKey: ['notifications'] }) } }
  const unread = data?.unread_count || 0
  return (
    <div className="relative">
      <button className="relative rounded-lg p-2 hover:bg-farm-700" onClick={() => setOpen(!open)} aria-label={`Notifications (${unread} unread)`}>
        <span aria-hidden>🔔</span>
        {unread > 0 && <span className="absolute -right-0.5 -top-0.5 min-w-[18px] rounded-full bg-red-600 px-1 text-center text-[11px] font-bold">{unread > 99 ? '99+' : unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-[90vw] max-w-sm rounded-xl border border-stone-200 bg-white p-2 text-stone-900 shadow-xl">
          <div className="flex items-center justify-between px-2 py-1">
            <span className="text-sm font-semibold">Notifications</span>
            {unread > 0 && <button className="text-xs text-farm-700 underline" onClick={readAll}>Mark all read</button>}
          </div>
          <ul className="max-h-96 divide-y divide-stone-100 overflow-y-auto">
            {(data?.items || []).map((n) => (
              <li key={n.id}>
                <button onClick={() => markOne(n)} className={`w-full rounded px-2 py-2 text-left text-sm hover:bg-stone-50 ${n.is_read ? 'text-stone-500' : 'font-medium'}`}>
                  {n.message}<span className="mt-0.5 block text-xs font-normal text-stone-400">{dateTime(n.created_at)}</span>
                </button>
              </li>
            ))}
            {!data?.items?.length && <li className="p-4 text-center text-sm text-stone-500">Nothing yet</li>}
          </ul>
        </div>
      )}
    </div>
  )
}

export default function Layout() {
  const { user, logout } = useAuth()
  const { count } = useCart()
  const nav = useNavigate()
  const [menu, setMenu] = useState(false)
  const links = [...(user ? [] : LINKS.PUBLIC), ...(user?.role === 'CUSTOMER' ? [...LINKS.PUBLIC, ...LINKS.CUSTOMER] : []),
    ...(user?.role === 'WORKER' ? LINKS.WORKER : []), ...(user?.role === 'ADMIN' ? LINKS.ADMIN : [])]
  const queued = queueLength()
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-30 bg-farm-600 text-white shadow">
        <div className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-2">
          <Link to="/" className="mr-2 text-lg font-bold tracking-tight">🌱 Sawich Farm</Link>
          <nav className="hidden flex-1 flex-wrap gap-1 lg:flex" aria-label="Main">
            {links.map(([to, text]) => (
              <NavLink key={to} to={to} end={to === '/' || to === '/admin' || to === '/worker'}
                className={({ isActive }) => `rounded-lg px-3 py-2 text-sm ${isActive ? 'bg-farm-900/40' : 'hover:bg-farm-700'}`}>{text}</NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-1">
            {user?.role === 'CUSTOMER' && <Link to="/cart" className="rounded-lg p-2 hover:bg-farm-700" aria-label={`Cart (${count})`}>🛒{count > 0 && <span className="ml-1 text-sm font-bold">{count}</span>}</Link>}
            {user && <NotificationBell />}
            {user ? (
              <button className="rounded-lg px-3 py-2 text-sm hover:bg-farm-700" onClick={async () => { await logout(); nav('/') }}>Log out</button>
            ) : (
              <><Link to="/login" className="rounded-lg px-3 py-2 text-sm hover:bg-farm-700">Log in</Link><Link to="/register" className="hidden rounded-lg bg-white px-3 py-2 text-sm font-medium text-farm-700 sm:block">Register</Link></>
            )}
            <button className="rounded-lg p-2 hover:bg-farm-700 lg:hidden" onClick={() => setMenu(!menu)} aria-label="Menu" aria-expanded={menu}>☰</button>
          </div>
        </div>
        {menu && (
          <nav className="grid gap-1 border-t border-farm-500 px-4 py-2 lg:hidden" aria-label="Mobile">
            {links.map(([to, text]) => <NavLink key={to} to={to} onClick={() => setMenu(false)} className="rounded-lg px-3 py-3 hover:bg-farm-700">{text}</NavLink>)}
          </nav>
        )}
        {queued > 0 && <div className="bg-amber-500 px-4 py-1 text-center text-sm text-white">{queued} action(s) saved offline. They will be sent when the connection returns.</div>}
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6"><Outlet /></main>
      <footer className="border-t border-stone-200 bg-white py-4 text-center text-xs text-stone-500">
        © {new Date().getFullYear()} Sawich Farm · System by Ndovu Systems Limited
      </footer>
    </div>
  )
}
