import { useCallback, useEffect, useState } from 'react'
import {
  addGroupOrderItem,
  ApiError,
  cancelGroupOrder,
  finalizeGroupOrder,
  getGroupOrder,
  getRestaurantMenu,
  removeGroupOrderItem,
} from '../api'
import type { GroupOrder, MenuItem, User } from '../types'

const POLL_MS = 4000

/** The shared-link group-order page: anyone with the link, logged in as any
 * user (not just pre-named friends), can view/join/add. Only the host can
 * finalize or cancel. All the real safety logic (diet/allergen tighten-only,
 * open-restaurant check, etc) lives in services/group_orders.py -- this page
 * is a thin view + form over the REST endpoints, same as every other panel. */
export function GroupOrderPage({
  token,
  user,
  groupToken,
  onExit,
}: {
  token: string
  user: User
  groupToken: string
  onExit: () => void
}) {
  const [group, setGroup] = useState<GroupOrder | null>(null)
  const [menu, setMenu] = useState<MenuItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [selectedDish, setSelectedDish] = useState('')
  const [quantity, setQuantity] = useState(1)
  const [finalized, setFinalized] = useState(false)

  const refresh = useCallback(() => {
    getGroupOrder(token, groupToken)
      .then((g) => {
        setGroup(g)
        setError(null)
        return getRestaurantMenu(token, g.restaurant_id)
      })
      .then((m) => setMenu(m.items))
      .catch((err) => setError(err instanceof ApiError ? err.message : 'Could not load this group order'))
  }, [token, groupToken])

  useEffect(() => {
    refresh()
    const id = setInterval(refresh, POLL_MS)
    return () => clearInterval(id)
  }, [refresh])

  async function handleAdd() {
    if (!selectedDish) return
    setBusy(true)
    setError(null)
    try {
      setGroup(await addGroupOrderItem(token, groupToken, { dish_id: selectedDish, quantity }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not add that item')
    } finally {
      setBusy(false)
    }
  }

  async function handleRemove(itemId: string) {
    setBusy(true)
    setError(null)
    try {
      setGroup(await removeGroupOrderItem(token, groupToken, itemId))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not remove that item')
    } finally {
      setBusy(false)
    }
  }

  async function handleFinalize() {
    setBusy(true)
    setError(null)
    try {
      await finalizeGroupOrder(token, groupToken)
      setFinalized(true)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not finalize -- make sure your own cart is empty')
    } finally {
      setBusy(false)
    }
  }

  async function handleCancel() {
    setBusy(true)
    setError(null)
    try {
      await cancelGroupOrder(token, groupToken)
      refresh()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not cancel')
    } finally {
      setBusy(false)
    }
  }

  // Query param, not /group/:token: a cold-opened path needs a server-side SPA
  // rewrite Render's static hosting doesn't reliably apply, but `/` always
  // resolves, so App.tsx reads `?group=` client-side instead.
  const shareUrl = `${window.location.origin}/?group=${groupToken}`

  if (!group) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-cream-50 p-4 text-sm text-neutral-500">
        {error || 'Loading group order…'}
      </div>
    )
  }

  if (finalized) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-cream-50 p-4 text-center">
        <p className="font-display text-base font-semibold text-neutral-900">Added to your cart.</p>
        <p className="text-sm text-neutral-500">Open the app to preview and place the order.</p>
        <button onClick={onExit} className="rounded-full bg-orange-600 px-4 py-2 text-sm font-medium text-white">
          Go to Twiggy
        </button>
      </div>
    )
  }

  return (
    <div className="mx-auto min-h-screen max-w-lg bg-cream-50 p-4">
      <h1 className="font-display text-lg font-semibold text-neutral-900">Group order · {group.restaurant_name}</h1>
      <p className="mt-1 text-xs text-neutral-500">
        {group.status === 'open' ? 'Add your items below. ' : `This group order is ${group.status}. `}
        {group.is_host && group.status === 'open' && 'Share this link with friends:'}
      </p>
      {group.is_host && group.status === 'open' && (
        <div className="mt-1 flex items-center gap-2">
          <input readOnly value={shareUrl} className="flex-1 rounded-lg border border-neutral-200 bg-white px-2 py-1 text-xs text-neutral-600" />
          <button
            onClick={() => navigator.clipboard?.writeText(shareUrl)}
            className="rounded-full bg-neutral-900 px-3 py-1 text-xs font-medium text-white"
          >
            Copy
          </button>
        </div>
      )}

      {(group.required_diet || group.extra_allergens.length > 0) && (
        <p className="mt-2 text-[11px] text-neutral-400">
          Group restriction so far: {group.required_diet ?? 'nonveg'}
          {group.extra_allergens.length > 0 && ` · no ${group.extra_allergens.join(', ')}`} (tightens as people join)
        </p>
      )}

      <div className="mt-4 rounded-2xl border border-neutral-200/70 bg-white p-4 shadow-sm">
        <h2 className="mb-2 font-display text-sm font-semibold text-neutral-900">Items so far</h2>
        {group.items.length === 0 && <p className="text-xs text-neutral-400">No items yet.</p>}
        <ul className="space-y-2">
          {group.items.map((it) => (
            <li key={it.item_id} className="flex items-center justify-between text-sm">
              <div>
                <p className="text-neutral-800">
                  {it.quantity} × {it.name}
                </p>
                <p className="text-[11px] text-neutral-400">added by {it.added_by}</p>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-neutral-600">₹{it.subtotal}</span>
                {(it.user_id === user.id || group.is_host) && group.status === 'open' && (
                  <button onClick={() => handleRemove(it.item_id)} disabled={busy} className="text-[11px] text-neutral-400 hover:text-red-600">
                    remove
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {group.items.length > 0 && (
          <p className="mt-2 border-t border-neutral-100 pt-2 text-right text-sm font-semibold text-neutral-900">
            Total ₹{group.total}
          </p>
        )}
      </div>

      {group.status === 'open' && menu && (
        <div className="mt-4 rounded-2xl border border-neutral-200/70 bg-white p-4 shadow-sm">
          <h2 className="mb-2 font-display text-sm font-semibold text-neutral-900">Add your item</h2>
          <div className="flex gap-2">
            <select
              value={selectedDish}
              onChange={(e) => setSelectedDish(e.target.value)}
              className="flex-1 rounded-lg border border-neutral-200 px-2 py-1.5 text-sm"
            >
              <option value="">Choose a dish…</option>
              {menu.filter((m) => m.available).map((m) => (
                <option key={m.dish_id} value={m.dish_id} disabled={!m.eligible}>
                  {m.name} · ₹{m.price}
                  {!m.eligible ? ` (${m.blocked_reasons[0] ?? 'unavailable to you'})` : ''}
                </option>
              ))}
            </select>
            <input
              type="number"
              min={1}
              max={20}
              value={quantity}
              onChange={(e) => setQuantity(Number(e.target.value))}
              className="w-14 rounded-lg border border-neutral-200 px-2 py-1.5 text-sm"
            />
            <button
              onClick={handleAdd}
              disabled={busy || !selectedDish}
              className="rounded-full bg-orange-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              Add
            </button>
          </div>
        </div>
      )}

      {error && <p className="mt-3 text-xs text-red-600">{error}</p>}

      {group.is_host && group.status === 'open' && (
        <div className="mt-4 flex gap-2">
          <button
            onClick={handleFinalize}
            disabled={busy || group.items.length === 0}
            className="flex-1 rounded-full bg-orange-600 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            Finalize into my cart
          </button>
          <button onClick={handleCancel} disabled={busy} className="rounded-full border border-neutral-200 px-4 py-2 text-sm text-neutral-500">
            Cancel
          </button>
        </div>
      )}
    </div>
  )
}
