import { useEffect, useRef, useState } from 'react'
import { ApiError, cancelOrder, streamOrderStatus } from '../api'
import type { OrderStatus } from '../types'
import { StatusTimeline } from './StatusTimeline'

const CANCELLABLE = new Set(['PLACED', 'ACCEPTED', 'PREPARING'])
const TERMINAL = new Set(['DELIVERED', 'CANCELLED'])
const RECONNECT_MS = 4000

function minutesRemaining(order: OrderStatus): number | null {
  if (TERMINAL.has(order.status) || order.eta_min == null) return null
  const elapsed = (Date.now() - new Date(order.placed_at).getTime()) / 60000
  return Math.max(0, Math.round(order.eta_min - elapsed))
}

/** Genuine server-push status (GET /api/orders/stream, a real SSE connection) --
 * not client-side polling. The stream closes itself once an order is terminal
 * or after ~10 minutes, so this reconnects a short beat later; that also means
 * a brand-new order placed through chat gets picked up automatically, since
 * the stream with no order_id always tracks whichever order is latest. */
export function OrderTracking({
  token,
  onStatusChange,
}: {
  token: string
  onStatusChange?: (order: OrderStatus) => void
}) {
  const [order, setOrder] = useState<OrderStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reconnectNonce, setReconnectNonce] = useState(0)
  const prevStatusRef = useRef<string | null>(null)
  const cancelledRef = useRef(false)

  useEffect(() => {
    cancelledRef.current = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function run() {
      try {
        for await (const ev of streamOrderStatus(token)) {
          if (cancelledRef.current) return
          if (ev.event === 'status') {
            const next = ev.data as unknown as OrderStatus
            setOrder(next)
            setError(null)
            if (prevStatusRef.current && prevStatusRef.current !== next.status) {
              onStatusChange?.(next)
            }
            prevStatusRef.current = next.status
          } else if (ev.event === 'error') {
            setOrder(null)
            // ORDER_NOT_FOUND is the shared, generic service-level code for both
            // "never placed an order" and a bad/foreign order id (services/orders.py
            // never distinguishes those, to avoid leaking cross-user existence) --
            // only the friendlier wording is a frontend concern, not the contract.
            setError(
              ev.data.code === 'ORDER_NOT_FOUND'
                ? "You haven't placed an order yet."
                : (ev.data.message as string) ?? 'No orders yet',
            )
            prevStatusRef.current = null
          }
        }
      } catch (err) {
        if (!cancelledRef.current) setError(err instanceof ApiError ? err.message : 'Connection lost')
      } finally {
        if (!cancelledRef.current) timer = setTimeout(() => setReconnectNonce((n) => n + 1), RECONNECT_MS)
      }
    }
    run()

    return () => {
      cancelledRef.current = true
      if (timer) clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, reconnectNonce])

  async function cancel() {
    if (!order) return
    setBusy(true)
    try {
      setOrder(await cancelOrder(token, order.order_id))
      setReconnectNonce((n) => n + 1)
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
            <span className="flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
              {order.status.replace(/_/g, ' ')}
            </span>
          )}
          <button
            onClick={() => setReconnectNonce((n) => n + 1)}
            disabled={busy}
            className="text-xs text-neutral-400 hover:text-neutral-600"
          >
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
