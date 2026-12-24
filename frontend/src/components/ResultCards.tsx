import { useState } from 'react'
import { addCartItem } from '../api'
import { DishPhoto } from '../lib/dishImages'
import type { Cart, MenuResult, SearchDish, SearchRestaurantsResult, ToolCall } from '../types'

function parseResult<T>(raw: string | undefined): T | null {
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as { ok?: boolean; data?: T }
    return parsed.ok && parsed.data ? parsed.data : null
  } catch {
    return null
  }
}

const VEG_DOT: Record<string, string> = {
  veg: 'bg-emerald-500',
  nonveg: 'bg-red-500',
  egg: 'bg-amber-500',
}

type AddState = 'idle' | 'pending' | 'added' | 'failed'

export function DishCard({
  dish,
  restaurantName,
  cuisine,
  token,
  onCartChange,
  busy,
}: {
  dish: SearchDish
  restaurantName: string
  cuisine?: string
  token: string
  onCartChange: (cart: Cart) => void
  busy: boolean
}) {
  const [state, setState] = useState<AddState>('idle')

  async function handleAdd() {
    if (state === 'pending') return // no duplicate adds while one is in flight
    setState('pending')
    try {
      // A direct, synchronous REST mutation (same services/cart.add_to_cart the
      // agent's MCP tool calls) -- so the button only ever shows "Added" once
      // the backend has actually confirmed it, never optimistically.
      const cart = await addCartItem(token, { dish_id: dish.dish_id, quantity: 1 })
      onCartChange(cart)
      setState('added')
    } catch {
      setState('failed')
    }
  }

  const label = state === 'pending' ? 'Adding\u2026' : state === 'added' ? 'Added' : state === 'failed' ? 'Try again' : 'Add to cart'
  return (
    <div className="overflow-hidden rounded-2xl border border-neutral-200/70 bg-white shadow-sm transition-shadow hover:shadow-md">
      <DishPhoto dish={{ name: dish.name, cuisine, veg_type: dish.veg_type }} className="aspect-video w-full" />
      <div className="p-3">
        <div className="flex items-start justify-between gap-2">
          <span className="flex min-w-0 items-center gap-1.5 text-sm font-medium text-neutral-900">
            <span
              className={`inline-block h-2 w-2 shrink-0 rounded-full ${VEG_DOT[dish.veg_type] ?? 'bg-neutral-400'}`}
              title={`Dietary category: ${dish.veg_type}`}
            />
            <span className="truncate">{dish.name}</span>
          </span>
          <span className="shrink-0 text-sm font-semibold text-orange-600">&#8377;{dish.price}</span>
        </div>
        <p className="truncate text-xs text-neutral-400">{restaurantName}</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px] text-neutral-400">
          <span>&#9733; {dish.rating}</span>
          <span aria-hidden="true">&middot;</span>
          <span>{dish.eta_min}m ETA</span>
          {dish.spice_level > 0 && (
            <>
              <span aria-hidden="true">&middot;</span>
              {/* The dataset's real spice scale is 0-5 (services/search.py); showing
                  every level distinctly rather than capping the icon count, which
                  made level 4 and 5 dishes look identical to level 3. */}
              <span title={`Spice level ${dish.spice_level}/5`}>{'\ud83c\udf36\ufe0f'.repeat(dish.spice_level)}</span>
            </>
          )}
        </div>
        {(dish.jain_friendly || dish.allergens.length > 0) && (
          <div className="mt-1.5 flex flex-wrap gap-1">
            {dish.jain_friendly && (
              <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">Jain</span>
            )}
            {dish.allergens.map((a) => (
              <span key={a} className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                Contains {a.replace('_', ' ')}
              </span>
            ))}
          </div>
        )}
        <button
          onClick={handleAdd}
          disabled={busy || state === 'pending' || state === 'added'}
          className="mt-2.5 w-full rounded-lg bg-orange-600 py-1.5 text-xs font-medium text-white transition-colors hover:bg-orange-700 disabled:opacity-50"
        >
          {label}
        </button>
      </div>
    </div>
  )
}

export interface AppliedConstraints {
  diet?: string
  allergens?: string[]
  max_total?: number | null
  max_eta_min?: number | null
}

/** What Genie is actually filtering by for this search, straight from the
 * real applied_constraints the service returned -- never a guess at what the
 * user "probably" meant. */
export function ConstraintChips({ constraints, city }: { constraints?: AppliedConstraints; city?: string }) {
  const chips: string[] = []
  if (constraints?.diet && constraints.diet !== 'nonveg') chips.push(constraints.diet)
  if (constraints?.max_total != null) chips.push(`Under \u20b9${constraints.max_total}`)
  if (constraints?.max_eta_min != null) chips.push(`Within ${constraints.max_eta_min}m`)
  for (const a of constraints?.allergens ?? []) chips.push(`No ${a.replace('_', ' ')}`)
  if (city) chips.push(city)
  if (chips.length === 0) return null
  return (
    <div className="mb-2 flex flex-wrap gap-1.5">
      {chips.map((c) => (
        <span key={c} className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium capitalize text-emerald-700">
          {c}
        </span>
      ))}
    </div>
  )
}

/** Renders the dishes from the most recent search_restaurants/get_menu tool
 * call in a turn as structured cards, using only real catalog fields (see
 * backend/app/services/search.py) -- never an invented dish, price or
 * rating. The photo is a representative, openly-licensed photo of that dish
 * or category (lib/dishImages.tsx, attribution in
 * public/images/dishes/ATTRIBUTION.md), never a claim it is this specific
 * restaurant's actual dish. "Add to cart" calls the
 * direct POST /api/cart/item REST endpoint (same services/cart.add_to_cart
 * the agent's MCP tool uses) instead of routing through the LLM agent --
 * the dish_id and quantity are already known, so no tool-calling turn is
 * needed, and the button can show a truthful pending/succeeded/failed state. */
// How many dishes to show before the user has to ask for more -- a dense,
// scannable first screen rather than every result (which can be up to 15 for
// a single search_restaurants call: 5 restaurants x 3 dishes each).
const INITIAL_DISH_COUNT = 6

export function ShowMoreButton({ hiddenCount, onClick }: { hiddenCount: number; onClick: () => void }) {
  if (hiddenCount <= 0) return null
  return (
    <button
      onClick={onClick}
      className="mt-3 w-full rounded-lg border border-neutral-200 py-2 text-xs font-medium text-neutral-600 transition-colors hover:border-orange-300 hover:text-orange-600"
    >
      Show {hiddenCount} more option{hiddenCount > 1 ? 's' : ''}
    </button>
  )
}

function PhotoCreditsLink() {
  return (
    <p className="mt-2 text-right text-[10px] text-neutral-300">
      <a href="/images/dishes/ATTRIBUTION.md" target="_blank" rel="noreferrer" className="hover:text-neutral-500 hover:underline">
        Photo credits &amp; licenses
      </a>
    </p>
  )
}

export function ResultCards({
  calls,
  city,
  busy,
  token,
  onCartChange,
}: {
  calls: ToolCall[]
  city?: string
  busy: boolean
  token: string
  onCartChange: (cart: Cart) => void
}) {
  const [showAll, setShowAll] = useState(false)
  const last = [...calls].reverse().find((c) => c.name === 'search_restaurants' || c.name === 'get_menu')
  if (!last?.result) return null

  if (last.name === 'search_restaurants') {
    const data = parseResult<SearchRestaurantsResult & { applied_constraints?: AppliedConstraints }>(last.result)
    const dishes = (data?.restaurants ?? []).flatMap((r) =>
      r.dishes.map((d) => ({ dish: d, restaurantName: r.name, cuisine: r.cuisine })),
    )
    if (dishes.length === 0) return null
    const shown = showAll ? dishes : dishes.slice(0, INITIAL_DISH_COUNT)
    return (
      <div className="mt-2">
        <ConstraintChips constraints={data?.applied_constraints} city={city} />
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {shown.map(({ dish, restaurantName, cuisine }) => (
            <DishCard
              key={dish.dish_id}
              dish={dish}
              restaurantName={restaurantName}
              cuisine={cuisine}
              token={token}
              onCartChange={onCartChange}
              busy={busy}
            />
          ))}
        </div>
        <ShowMoreButton hiddenCount={dishes.length - shown.length} onClick={() => setShowAll(true)} />
        <PhotoCreditsLink />
      </div>
    )
  }

  const menu = parseResult<MenuResult>(last.result)
  const items = (menu?.items ?? []).filter((it) => it.eligible)
  if (items.length === 0) return null
  const shownItems = showAll ? items : items.slice(0, INITIAL_DISH_COUNT)
  return (
    <div className="mt-2">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {shownItems.map((it) => (
          <DishCard
            key={it.dish_id}
            dish={it}
            restaurantName={menu!.name}
            cuisine={menu!.cuisine}
            token={token}
            onCartChange={onCartChange}
            busy={busy}
          />
        ))}
      </div>
      <ShowMoreButton hiddenCount={items.length - shownItems.length} onClick={() => setShowAll(true)} />
      <PhotoCreditsLink />
    </div>
  )
}
