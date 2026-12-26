import { useState } from 'react'
import { addCartItem, ApiError, clearCart } from '../api'
import type { Cart, PreviewStatus } from '../types'

function previewIsFresh(preview: PreviewStatus): boolean {
  if (!preview.awaitingConfirmation) return false
  if (!preview.expiresAt) return true
  return new Date(preview.expiresAt).getTime() > Date.now()
}

export function CartPanel({
  token,
  cart,
  onConfirm,
  onCartChange,
  busy,
  preview,
  budget,
  address,
  loading,
  onStartGroupOrder,
}: {
  token: string
  cart: Cart | null
  onConfirm: () => void
  onCartChange: (cart: Cart) => void
  busy: boolean
  preview: PreviewStatus
  budget: number | null
  address?: string
  loading?: boolean
  /** Bonus: group orders via a shared link (REST-only, see
   * services/group_orders.py) -- starts one for the cart's own restaurant. */
  onStartGroupOrder?: (restaurantId: string) => void
}) {
  const [clearing, setClearing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [pendingDishId, setPendingDishId] = useState<string | null>(null)
  const items = cart?.items ?? []
  const total = cart?.total ?? 0
  const fresh = previewIsFresh(preview)
  // Driven by the backend's own preview_order result (surfaced through the "done"
  // SSE event), not a client-side >2000 guess -- the real >Rs 2000 threshold and
  // its enforcement live only in services/orders.py.
  const highValue = fresh && preview.highValueAckNeeded
  // The cart's own max_total (set by a request this round, e.g. "under 200") is a
  // tighten-only override of the profile default (CLAUDE.md #4) -- never the other
  // way round, so it always wins when present (section 2.6 of the Dec 2026 audit:
  // a 500-profile/200-request/150-spent cart must show 50 remaining, not 350).
  const activeBudget = cart?.max_total ?? budget
  const remaining = activeBudget != null ? activeBudget - total : null
  const requestNarrowedBudget = cart?.max_total != null && cart.max_total !== budget

  async function adjustQuantity(dishId: string, operation: 'add' | 'remove') {
    if (pendingDishId) return // one in-flight quantity change at a time avoids a lost update
    setPendingDishId(dishId)
    setError(null)
    try {
      // Direct REST mutation (section 4: a known dish_id/operation needs no LLM
      // turn), same services/cart.add_to_cart the chat path and MCP tool use.
      onCartChange(await addCartItem(token, { dish_id: dishId, quantity: 1, operation }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not update cart')
    } finally {
      setPendingDishId(null)
    }
  }

  async function handleClear() {
    setClearing(true)
    setError(null)
    try {
      onCartChange(await clearCart(token))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not clear cart')
    } finally {
      setClearing(false)
    }
  }

  return (
    <div className="rounded-2xl border border-neutral-200/70 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-display text-sm font-semibold text-neutral-900">Your cart</h2>
        {items.length > 0 && (
          <button
            onClick={handleClear}
            disabled={busy || clearing}
            className="text-[11px] font-medium text-neutral-400 hover:text-red-600 disabled:opacity-50"
          >
            {clearing ? 'Clearing…' : 'Clear cart'}
          </button>
        )}
      </div>
      {loading ? (
        <div className="space-y-2 animate-pulse" aria-label="Loading your cart">
          <div className="h-3.5 w-2/3 rounded bg-neutral-200" />
          <div className="h-3.5 w-1/2 rounded bg-neutral-200" />
        </div>
      ) : items.length === 0 ? (
        <p className="text-sm text-neutral-400">Empty. Ask Genie for something to eat.</p>
      ) : (
        <>
          {cart?.restaurant_name && (
            <div className="mb-2.5 flex items-center justify-between gap-1.5">
              <p className="flex items-center gap-1.5 text-xs font-medium text-neutral-500">
                <span className="text-orange-500">&#127860;</span> {cart.restaurant_name}
              </p>
              {onStartGroupOrder && cart.restaurant_id && (
                <button
                  onClick={() => onStartGroupOrder(cart.restaurant_id!)}
                  className="text-[11px] font-medium text-orange-600 hover:text-orange-700"
                >
                  Start group order
                </button>
              )}
            </div>
          )}
          <ul className="space-y-2.5">
            {items.map((it) => (
              <li key={it.dish_id} className="flex items-center justify-between text-sm">
                <span className="text-neutral-700">{it.name}</span>
                <div className="flex items-center gap-2">
                  <div className="flex items-center rounded-lg border border-neutral-200">
                    <button
                      onClick={() => adjustQuantity(it.dish_id, 'remove')}
                      disabled={busy || pendingDishId === it.dish_id}
                      className="px-2 py-0.5 text-neutral-500 hover:text-neutral-900 disabled:opacity-50"
                      aria-label={`Remove one ${it.name}`}
                    >
                      &minus;
                    </button>
                    <span className="w-5 text-center text-xs">{it.quantity}</span>
                    <button
                      onClick={() => adjustQuantity(it.dish_id, 'add')}
                      disabled={busy || pendingDishId === it.dish_id}
                      className="px-2 py-0.5 text-neutral-500 hover:text-neutral-900 disabled:opacity-50"
                      aria-label={`Add one more ${it.name}`}
                    >
                      +
                    </button>
                  </div>
                  <span className="w-14 text-right text-neutral-500">&#8377;{it.subtotal}</span>
                </div>
              </li>
            ))}
          </ul>

          <div className="mt-3 space-y-1 border-t border-neutral-100 pt-3 text-sm">
            <div className="flex justify-between text-neutral-500">
              <span>Subtotal</span>
              <span>&#8377;{total}</span>
            </div>
            <div className="flex justify-between font-semibold text-neutral-900">
              <span>Total</span>
              <span>&#8377;{total}</span>
            </div>
            {remaining != null && (
              <div className={'flex justify-between text-xs ' + (remaining < 0 ? 'text-red-600' : 'text-emerald-600')}>
                <span>
                  {remaining < 0 ? 'Over budget by' : 'Remaining budget'}
                  {requestNarrowedBudget && ` (this order: \u20b9${activeBudget})`}
                </span>
                <span>&#8377;{Math.abs(remaining)}</span>
              </div>
            )}
            {requestNarrowedBudget && budget != null && (
              <div className="flex justify-between text-[11px] text-neutral-400">
                <span>Profile budget</span>
                <span>&#8377;{budget}</span>
              </div>
            )}
          </div>

          <div className="mt-2 space-y-0.5 text-xs text-neutral-400">
            {cart?.eta_min != null && <p>Estimated delivery: ~{cart.eta_min} min</p>}
            {address && <p className="truncate">Delivering to: {address}</p>}
          </div>

          {highValue && (
            <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
              This order is over &#8377;2,000 -- Genie will ask you to confirm it a second time before
              placing it.
            </div>
          )}

          <button
            onClick={onConfirm}
            disabled={busy || !fresh}
            title={fresh ? undefined : 'Ask Genie to preview the order first'}
            className="mt-3 w-full rounded-xl bg-orange-600 py-2.5 text-sm font-medium text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            Confirm &amp; place order
          </button>
          {!fresh && (
            <p className="mt-1.5 text-center text-[11px] text-neutral-400">
              Ask Genie to preview your order before confirming -- any cart change invalidates an old preview.
            </p>
          )}
          {error && <p className="mt-1.5 text-center text-[11px] text-red-600">{error}</p>}
        </>
      )}
    </div>
  )
}
