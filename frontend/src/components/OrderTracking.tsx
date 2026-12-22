import { useState } from 'react'
import { ApiError, cancelOrder, trackOrder } from '../api'
import type { OrderStatus } from '../types'
import { StatusTimeline } from './StatusTimeline'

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
        <h2 className="flex items-center gap-1.5 text-sm font-semibold text-neutral-900">
          <span className="text-orange-600">&#128230;</span> Latest order
        </h2>
        <div className="flex items-center gap-2">
          {order && (
            <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
              {order.status.replace(/_/g, ' ')}
            </span>
          )}
          <button onClick={refresh} disabled={busy} className="text-xs text-neutral-400 hover:text-neutral-600">
            refresh
          </button>
        </div>
      </div>
      {error && <p className="text-sm text-neutral-400">{error}</p>}
      {order && (
        <div className="space-y-3 text-sm">
          <span className="text-neutral-500">Rs {order.total}</span>
          <StatusTimeline status={order.status} />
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
