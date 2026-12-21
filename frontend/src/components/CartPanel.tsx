import type { Cart } from '../types'

export function CartPanel({ cart, onConfirm, busy }: { cart: Cart | null; onConfirm: () => void; busy: boolean }) {
  const items = cart?.items ?? []
  return (
    <div className="rounded-xl border border-neutral-200 bg-white p-4">
      <h2 className="mb-3 text-sm font-semibold text-neutral-900">Cart</h2>
      {items.length === 0 ? (
        <p className="text-sm text-neutral-400">Empty. Ask Genie for something to eat.</p>
      ) : (
        <>
          <ul className="space-y-2">
            {items.map((it) => (
              <li key={it.dish_id} className="flex justify-between text-sm">
                <span className="text-neutral-700">
                  {it.quantity} x {it.name}
                </span>
                <span className="text-neutral-500">Rs {it.subtotal}</span>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex justify-between border-t border-neutral-100 pt-3 text-sm font-medium">
            <span>Total</span>
            <span>Rs {cart?.total}</span>
          </div>
          {cart?.eta_min != null && <p className="mt-1 text-xs text-neutral-400">ETA ~{cart.eta_min} min</p>}
          <button
            onClick={onConfirm}
            disabled={busy}
            className="mt-3 w-full rounded-lg bg-emerald-600 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            Confirm &amp; place order
          </button>
        </>
      )}
    </div>
  )
}
