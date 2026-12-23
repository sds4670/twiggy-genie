import { useEffect, useState } from 'react'
import { ApiError, listOrders, reorderOrder } from '../api'
import type { Cart, Order } from '../types'

/** Real past orders (GET /api/orders) with a "Reorder" action. Reorder only
 * repopulates the cart via the normal add_to_cart path (services/orders.py's
 * reorder()) -- every diet/allergen/budget/open/city check re-runs fresh, and
 * nothing is placed until the user previews and confirms again through chat,
 * same as any other cart. */
export function OrderHistory({
  token,
  onCartChange,
  onReordered,
}: {
  token: string
  onCartChange: (cart: Cart) => void
  onReordered: (skipped: { name: string; reason: string }[]) => void
}) {
  const [orders, setOrders] = useState<Order[]>([])
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    listOrders(token)
      .then((r) => setOrders(r.orders))
      .catch(() => setOrders([]))
  }, [token])

  async function reorder(orderId: string) {
    setBusyId(orderId)
    setError(null)
    try {
      const result = await reorderOrder(token, orderId)
      onCartChange(result.cart)
      onReordered(result.skipped)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not reorder')
    } finally {
      setBusyId(null)
    }
  }

  if (orders.length === 0) return null

  return (
    <div className="rounded-2xl border border-neutral-200/70 bg-white p-4 shadow-sm">
      <h2 className="font-display mb-3 text-sm font-semibold text-neutral-900">Order history</h2>
      <ul className="space-y-2.5">
        {orders.slice(0, 5).map((o) => (
          <li key={o.order_id} className="flex items-center justify-between gap-2 text-sm">
            <div className="min-w-0">
              <p className="truncate text-neutral-700">
                {o.items.map((it) => it.name).join(', ') || 'Order'}
              </p>
              <p className="text-[11px] text-neutral-400">
                &#8377;{o.total} &middot; {o.status.replace(/_/g, ' ').toLowerCase()}
              </p>
            </div>
            <button
              onClick={() => reorder(o.order_id)}
              disabled={busyId === o.order_id}
              className="shrink-0 rounded-full border border-neutral-200 px-2.5 py-1 text-[11px] font-medium text-neutral-600 hover:border-orange-300 hover:text-orange-600 disabled:opacity-50"
            >
              {busyId === o.order_id ? 'Adding…' : 'Reorder'}
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="mt-2 text-[11px] text-red-600">{error}</p>}
    </div>
  )
}
