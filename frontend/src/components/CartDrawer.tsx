import type { ReactNode } from 'react'

/** A bottom-sheet overlay for mobile (md:hidden) -- cart/orders stay reachable
 * from the chat screen without a full tab switch away from the conversation. */
export function CartDrawer({ open, onClose, children }: { open: boolean; onClose: () => void; children: ReactNode }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-20 md:hidden">
      <div className="absolute inset-0 bg-black/30" onClick={onClose} />
      <div className="absolute inset-x-0 bottom-0 max-h-[80vh] overflow-y-auto rounded-t-2xl bg-neutral-50 p-4 shadow-lg">
        <div className="mb-1 flex justify-center">
          <span className="h-1 w-10 rounded-full bg-neutral-300" />
        </div>
        <div className="mb-2 flex justify-end">
          <button onClick={onClose} className="text-sm text-neutral-400 hover:text-neutral-600">
            Close
          </button>
        </div>
        <div className="space-y-4">{children}</div>
      </div>
    </div>
  )
}
