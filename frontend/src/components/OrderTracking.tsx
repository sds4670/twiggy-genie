import { useEffect, useRef, useState } from 'react'
import { ApiError, cancelOrder, trackOrder } from '../api'
import type { OrderStatus } from '../types'
import { StatusTimeline } from './StatusTimeline'

const CANCELLABLE = new Set(['PLACED', 'ACCEPTED', 'PREPARING'])
const TERMINAL = new Set(['DELIVERED', 'CANCELLED'])
// Short client-side poll, not a server push -- the backend's simulator (see
// backend/app/simulator/engine.py) remains the only authoritative source of
// truth for status; this just re-asks it often enough to feel live without a
// dedicated order-status SSE stream.
const POLL_MS = 6000

function minutesRemaining(order: OrderStatus): number | null {
  if (TERMINAL.has(order.status) || order.eta_min == null) return null
  const elapsed = (Date.now() - new Date(order.placed_at).getTime()) / 60000
  return Math.max(0, Math.round(order.eta_min - elapsed))
}

export function OrderTracking({ token }: { token: string }) {
  const [order, setOrder] = useState<OrderStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const statusRef = useRef<string | null>(null)

  async function refresh() {
    try {
      const next = await trackOrder(token)
      statusRef.current = next.status
      setOrder(next)
      setError(null)
    } catch (err) {
      statusRef.current = null
      setOrder(null)
      setError(err instanceof ApiError ? err.message : 'No orders yet')
    }
  }

  useEffect(() => {
    refresh()
    const id = setInterval(() => {
      if (statusRef.current && TERMINAL.has(statusRef.current)) return
      refresh()
    }, POLL_MS)
    return () => clearInterval(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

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

  const remaining = order ? minutesRemaining(order) : null

  return (
    <div className="rounded-2xl border border-neutral-200/70 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-display flex items-center gap-1.5 text-sm font-semibold text-neutral-900">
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
          <div className="flex items-center justify-between">
            <span className="text-neutral-500">&#8377;{order.total}</span>
            {remaining != null && (
              <span className="text-xs text-neutral-400">
                {remaining === 0 ? 'Arriving any moment' : `~${remaining} min left`}
              </span>
            )}
          </div>
          <StatusTimeline status={order.status} />
          {CANCELLABLE.has(order.status) && (
            <button onClick={cancel} disabled={busy} className="text-xs font-medium text-red-600 hover:underline">
              Cancel order
            </button>
          )}
        </div>
      )}
    </div>
  )
}
