import { useState } from 'react'
import { ApiError, cancelOrder, trackOrder } from '../api'
import type { OrderStatus } from '../types'

const CANCELLABLE = new Set(['PLACED', 'ACCEPTED', 'PREPARING'])

export function OrderTracking({ token }: { token: string }) {
  const [order, setOrder] = useState<OrderStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function refresh() {
    setBusy(true)
    setError(null)
    try {
      setOrder(await trackOrder(token))
    } catch (err) {
      setOrder(null)
      setError(err instanceof ApiError ? err.message : 'No orders yet')
    } finally {
      setBusy(false)
    }
  }

  async function cancel() {
    if (!order) return
    setBusy(true)
    try {
      setOrder(await cancelOrder(token, order.order_id))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not cancel')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="rounded-xl border border-neutral-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-neutral-900">Latest order</h2>
        <button onClick={refresh} disabled={busy} className="text-xs text-neutral-400 hover:text-neutral-600">
          refresh
        </button>
      </div>
      {error && <p className="text-sm text-neutral-400">{error}</p>}
      {order && (
        <div className="space-y-2 text-sm">
          <div className="flex justify-between">
            <span className="font-medium text-neutral-800">{order.status}</span>
            <span className="text-neutral-500">Rs {order.total}</span>
          </div>
          <ul className="space-y-0.5 text-xs text-neutral-400">
            {order.history.map((h, i) => (
              <li key={i}>
                {h.status} - {new Date(h.at).toLocaleTimeString()}
              </li>
            ))}
          </ul>
          {CANCELLABLE.has(order.status) && (
            <button onClick={cancel} disabled={busy} className="text-xs text-red-600 hover:underline">
              Cancel order
            </button>
          )}
        </div>
      )}
    </div>
  )
}
