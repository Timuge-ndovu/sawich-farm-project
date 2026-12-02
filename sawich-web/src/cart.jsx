import { createContext, useContext, useEffect, useState } from 'react'

const Ctx = createContext(null)
export const useCart = () => useContext(Ctx)
const KEY = 'sawich.cart'

export function CartProvider({ children }) {
  // cart contents are a per-device convenience; prices are re-read from the server when the order is placed
  const [lines, setLines] = useState(() => { try { return JSON.parse(localStorage.getItem(KEY) || '[]') } catch { return [] } })
  useEffect(() => localStorage.setItem(KEY, JSON.stringify(lines)), [lines])
  const value = {
    lines,
    count: lines.length,
    add(p, quantity = 1) {
      setLines((s) => {
        const i = s.findIndex((l) => l.product_id === p.id)
        if (i >= 0) return s.map((l, j) => (j === i ? { ...l, quantity: Number(l.quantity) + Number(quantity) } : l))
        return [...s, { product_id: p.id, name: p.name, unit: p.unit, unit_price: p.unit_price, quantity: Number(quantity) }]
      })
    },
    setQuantity: (id, quantity) => setLines((s) => s.map((l) => (l.product_id === id ? { ...l, quantity } : l))),
    remove: (id) => setLines((s) => s.filter((l) => l.product_id !== id)),
    clear: () => setLines([]),
  }
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}
