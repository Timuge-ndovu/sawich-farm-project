import { createContext, useContext, useEffect, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { api, clearSession, flushQueue, hasStoredSession, onSession, refreshTokens, setSession } from './lib/api'
import { Spinner } from './components/ui'

const Ctx = createContext(null)
export const useAuth = () => useContext(Ctx)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(hasStoredSession())

  useEffect(() => onSession(setUser), [])
  useEffect(() => {
    if (!hasStoredSession()) return
    refreshTokens().catch(() => {}).finally(() => setLoading(false))
  }, [])
  // replay any intake/delivery requests queued while offline
  useEffect(() => {
    const run = () => user && flushQueue()
    run()
    window.addEventListener('online', run)
    return () => window.removeEventListener('online', run)
  }, [user])

  const value = {
    user, loading,
    async login(email, password) {
      const t = await api('/auth/login', { method: 'POST', body: { email, password }, auth: false })
      setSession(t)
      return t.user
    },
    async register(form) {
      const t = await api('/auth/register', { method: 'POST', body: form, auth: false })
      setSession(t)
      return t.user
    },
    async logout() {
      const rt = localStorage.getItem('sawich.refresh')
      try { if (rt) await api('/auth/logout', { method: 'POST', body: { refresh_token: rt } }) } catch { /* ignore */ }
      clearSession()
    },
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const homeFor = (role) => ({ ADMIN: '/admin', WORKER: '/worker', CUSTOMER: '/' }[role] || '/')

/** UX guard only: the API enforces every permission on the server. */
export function RequireRole({ roles, children }) {
  const { user, loading } = useAuth()
  const loc = useLocation()
  if (loading) return <Spinner />
  if (!user) return <Navigate to="/login" state={{ from: loc.pathname }} replace />
  if (!roles.includes(user.role)) return <Navigate to={homeFor(user.role)} replace />
  return children
}
