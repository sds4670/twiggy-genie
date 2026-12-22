import type { Cart, PreviewStatus } from '../types'

function previewIsFresh(preview: PreviewStatus): boolean {
  if (!preview.awaitingConfirmation) return false
  if (!preview.expiresAt) return true
  return new Date(preview.expiresAt).getTime() > Date.now()
}

export function CartPanel({
  cart,
  onConfirm,
  onAdjust,
  busy,
  preview,
}: {
  cart: Cart | null
  onConfirm: () => void
  onAdjust: (text: string) => void
  busy: boolean
  preview: PreviewStatus
}) {
  const items = cart?.items ?? []
  const fresh = previewIsFresh(preview)
  return (
    <div className="rounded-xl border border-neutral-200 bg-white p-4">
      <h2 className="mb-3 text-sm font-semibold text-neutral-900">Cart</h2>
      {items.length === 0 ? (
        <p className="text-sm text-neutral-400">Empty. Ask Genie for something to eat.</p>
      ) : (
        <>
          <ul className="space-y-2.5">
            {items.map((it) => (
              <li key={it.dish_id} className="flex items-center justify-between text-sm">
                <span className="text-neutral-700">{it.name}</span>
                <div className="flex items-center gap-2">
                  <div className="flex items-center rounded-lg border border-neutral-200">
                    <button
                      onClick={() => onAdjust(`remove one ${it.name} from my cart`)}
                      disabled={busy}
                      className="px-2 py-0.5 text-neutral-500 hover:text-neutral-900 disabled:opacity-50"
                      aria-label={`Remove one ${it.name}`}
                    >
                      &minus;
                    </button>
                    <span className="w-5 text-center text-xs">{it.quantity}</span>
                    <button
                      onClick={() => onAdjust(`add one more ${it.name} to my cart`)}
                      disabled={busy}
                      className="px-2 py-0.5 text-neutral-500 hover:text-neutral-900 disabled:opacity-50"
                      aria-label={`Add one more ${it.name}`}
                    >
                      +
                    </button>
                  </div>
                  <span className="w-14 text-right text-neutral-500">Rs {it.subtotal}</span>
                </div>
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
            disabled={busy || !fresh}
            title={fresh ? undefined : 'Ask Genie to preview the order first'}
            className="mt-3 w-full rounded-lg bg-orange-600 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            Confirm &amp; place order
          </button>
          {!fresh && (
            <p className="mt-1 text-center text-[11px] text-neutral-400">
              Ask Genie to preview your order before confirming.
            </p>
          )}
          {fresh && preview.highValueAckNeeded && (
            <p className="mt-1 text-center text-[11px] text-amber-600">This is a high-value order -- Genie will ask you to confirm again.</p>
          )}
        </>
      )}
    </div>
  )
}
