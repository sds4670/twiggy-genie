import type { MenuResult, SearchDish, SearchRestaurantsResult, ToolCall } from '../types'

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

// No real dish photos exist in the dataset (CLAUDE.md: never invent a dish or
// its details). Picsum gives a free, keyless, stable placeholder photo seeded
// by the real dish_id -- clearly generic stock art, not a claim that this is
// an actual photo of the dish.
function placeholderImage(seed: string): string {
  return `https://picsum.photos/seed/${encodeURIComponent(seed)}/400/300`
}

function DishCard({ dish, restaurantName }: { dish: SearchDish; restaurantName: string }) {
  return (
    <div className="overflow-hidden rounded-xl border border-neutral-200 bg-white shadow-sm">
      <img
        src={placeholderImage(dish.dish_id)}
        alt=""
        loading="lazy"
        className="h-28 w-full object-cover sm:h-32"
      />
      <div className="p-2.5">
        <span className="flex items-center gap-1.5 text-sm font-medium text-neutral-900">
          <span
            className={`inline-block h-2 w-2 shrink-0 rounded-full ${VEG_DOT[dish.veg_type] ?? 'bg-neutral-400'}`}
            title={dish.veg_type}
          />
          <span className="truncate">{dish.name}</span>
        </span>
        <p className="truncate text-xs text-neutral-400">{restaurantName}</p>
        <div className="mt-1.5 flex items-center justify-between">
          <span className="text-sm font-semibold text-orange-600">&#8377;{dish.price}</span>
          <span className="flex items-center gap-1.5 text-[11px] text-neutral-400">
            <span>&#9733; {dish.rating}</span>
            <span>{dish.eta_min}m</span>
          </span>
        </div>
      </div>
    </div>
  )
}

function ConstraintChips({ maxTotal, city }: { maxTotal: number | null; city?: string }) {
  if (maxTotal == null && !city) return null
  return (
    <div className="mb-2 flex gap-1.5">
      {maxTotal != null && (
        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
          Under &#8377;{maxTotal}
        </span>
      )}
      {city && (
        <span className="rounded-full bg-neutral-100 px-2 py-0.5 text-[11px] font-medium text-neutral-600">
          {city}
        </span>
      )}
    </div>
  )
}

/** Renders the dishes from the most recent search_restaurants/get_menu tool
 * call in a turn as structured cards, using only real catalog fields (see
 * backend/app/services/search.py) -- never an invented dish, price or rating;
 * the photo is an explicitly generic placeholder (see placeholderImage). */
export function ResultCards({ calls, city }: { calls: ToolCall[]; city?: string }) {
  const last = [...calls].reverse().find((c) => c.name === 'search_restaurants' || c.name === 'get_menu')
  if (!last?.result) return null

  if (last.name === 'search_restaurants') {
    const data = parseResult<SearchRestaurantsResult & { applied_constraints?: { max_total: number | null } }>(
      last.result,
    )
    const dishes = (data?.restaurants ?? []).flatMap((r) => r.dishes.map((d) => ({ dish: d, restaurantName: r.name })))
    if (dishes.length === 0) return null
    return (
      <div className="mt-2">
        <ConstraintChips maxTotal={data?.applied_constraints?.max_total ?? null} city={city} />
        <div className="grid grid-cols-2 gap-2">
          {dishes.map(({ dish, restaurantName }) => (
            <DishCard key={dish.dish_id} dish={dish} restaurantName={restaurantName} />
          ))}
        </div>
      </div>
    )
  }

  const menu = parseResult<MenuResult>(last.result)
  const items = (menu?.items ?? []).filter((it) => it.eligible)
  if (items.length === 0) return null
  return (
    <div className="mt-2 grid grid-cols-2 gap-2">
      {items.map((it) => (
        <DishCard key={it.dish_id} dish={it} restaurantName={menu!.name} />
      ))}
    </div>
  )
}
