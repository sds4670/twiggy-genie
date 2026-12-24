import { useState } from 'react'
import type { ToolCall } from '../types'

// A short, human purpose for each of the 8 real MCP tools (CLAUDE.md #2) --
// never a made-up 9th tool, never the raw function name as the only label.
const TOOL_PURPOSE: Record<string, string> = {
  search_restaurants: 'Searching restaurants',
  get_menu: 'Checking the menu',
  add_to_cart: 'Updating your cart',
  view_cart: 'Checking your cart',
  preview_order: 'Previewing your order',
  place_order: 'Placing your order',
  track_order: 'Checking order status',
  cancel_order: 'Cancelling your order',
}

function parseToolResult(raw: string | undefined): { ok: boolean; data?: unknown; error?: { code?: string; message?: string } } | null {
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch {
    return null
  }
}

// A one-line, non-technical summary -- the full JSON stays available behind
// "Technical detail" below, never shown by default (section 3.5: a
// professional collapsed/expanded trace, not a raw debug dump).
function summarize(name: string, raw: string | undefined): string {
  const parsed = parseToolResult(raw)
  if (!parsed) return 'Working…'
  if (!parsed.ok) return `Couldn't do this: ${parsed.error?.message ?? 'unknown error'}`
  const data = parsed.data as Record<string, unknown> | undefined
  switch (name) {
    case 'search_restaurants': {
      const restaurants = (data?.restaurants as unknown[]) ?? []
      const dishes = restaurants.reduce((n: number, r) => n + (((r as { dishes?: unknown[] }).dishes ?? []).length), 0)
      return restaurants.length ? `Found ${dishes} dish(es) across ${restaurants.length} restaurant(s)` : 'No matches found'
    }
    case 'get_menu':
      return `${((data?.items as unknown[]) ?? []).length} item(s) on the menu`
    case 'add_to_cart':
    case 'view_cart':
      return `Cart total \u20b9${data?.total ?? 0}`
    case 'preview_order':
      return `Preview ready -- \u20b9${data?.total ?? 0}`
    case 'place_order':
      return `Order placed (${data?.order_id ?? 'confirmed'})`
    case 'track_order':
      return `Status: ${((data?.status as string) ?? 'unknown').toLowerCase()}`
    case 'cancel_order':
      return 'Order cancelled'
    default:
      return 'Done'
  }
}

export function ToolCallTrace({ calls }: { calls: ToolCall[] }) {
  const [open, setOpen] = useState(false)
  const [detailFor, setDetailFor] = useState<number | null>(null)
  if (calls.length === 0) return null
  const doneCount = calls.filter((c) => c.result !== undefined).length
  const allDone = doneCount === calls.length

  return (
    <div className="mt-1 text-xs">
      <button onClick={() => setOpen((v) => !v)} className="text-neutral-400 hover:text-orange-600">
        {open ? '\u25be' : '\u25b8'}{' '}
        {allDone
          ? `Checked ${calls.length} tool${calls.length > 1 ? 's' : ''}`
          : `Checking ${doneCount + 1} of ${calls.length}\u2026`}
      </button>
      {open && (
        <div className="mt-1 space-y-1.5 rounded-lg bg-neutral-50 p-2">
          {calls.map((c, i) => {
            const pending = c.result === undefined
            return (
              <div key={i}>
                <div className="flex items-center gap-1.5 text-neutral-700">
                  <span className={pending ? 'animate-pulse text-amber-500' : 'text-emerald-600'}>
                    {pending ? '\u23f3' : '\u2713'}
                  </span>
                  <span className="font-medium">{TOOL_PURPOSE[c.name] ?? c.name}</span>
                </div>
                <div className="pl-5 text-neutral-500">{pending ? 'Working\u2026' : summarize(c.name, c.result)}</div>
                {!pending && (
                  <button
                    onClick={() => setDetailFor(detailFor === i ? null : i)}
                    className="pl-5 text-[10px] text-neutral-400 underline-offset-2 hover:underline"
                  >
                    {detailFor === i ? 'Hide technical detail' : 'Technical detail'}
                  </button>
                )}
                {detailFor === i && (
                  <div className="ml-5 mt-1 space-y-1 rounded bg-white p-1.5 font-mono text-[10px] text-neutral-500">
                    <div>args: {JSON.stringify(c.args)}</div>
                    <div className="whitespace-pre-wrap break-all">result: {c.result}</div>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
