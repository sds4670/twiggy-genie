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

function DishCard({ dish, restaurantName }: { dish: SearchDish; restaurantName: string }) {
  return (
    <div className="flex min-w-[180px] flex-col gap-1.5 rounded-xl border border-neutral-200 bg-white p-3 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <span className="flex items-center gap-1.5 text-sm font-medium text-neutral-900">
          <span
            className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${VEG_DOT[dish.veg_type] ?? 'bg-neutral-400'}`}
            title={dish.veg_type}
          />
          {dish.name}
        </span>
      </div>
      <p className="truncate text-xs text-neutral-400">{restaurantName}</p>
      <div className="mt-auto flex items-center justify-between pt-1">
        <span className="text-sm font-semibold text-orange-600">&#8377;{dish.price}</span>
        <span className="flex items-center gap-2 text-xs text-neutral-400">
          <span>&#9733; {dish.rating}</span>
          <span>{dish.eta_min}m</span>
        </span>
      </div>
      {dish.jain_friendly && <span className="text-[10px] text-neutral-400">Jain-friendly</span>}
      {dish.allergens.length > 0 && (
        <span className="text-[10px] text-neutral-400">Contains: {dish.allergens.join(', ')}</span>
      )}
    </div>
  )
}

/** Renders the dishes from the most recent search_restaurants/get_menu tool
 * call in a turn as structured cards, using only real catalog fields (see
 * backend/app/services/search.py) -- no invented photos, ratings or prices. */
export function ResultCards({ calls }: { calls: ToolCall[] }) {
  const last = [...calls].reverse().find((c) => c.name === 'search_restaurants' || c.name === 'get_menu')
  if (!last?.result) return null

  if (last.name === 'search_restaurants') {
    const data = parseResult<SearchRestaurantsResult>(last.result)
    const dishes = (data?.restaurants ?? []).flatMap((r) => r.dishes.map((d) => ({ dish: d, restaurantName: r.name })))
    if (dishes.length === 0) return null
    return (
      <div className="mt-2 flex gap-2 overflow-x-auto pb-1">
        {dishes.map(({ dish, restaurantName }) => (
          <DishCard key={dish.dish_id} dish={dish} restaurantName={restaurantName} />
        ))}
      </div>
    )
  }

  const menu = parseResult<MenuResult>(last.result)
  const items = (menu?.items ?? []).filter((it) => it.eligible)
  if (items.length === 0) return null
  return (
    <div className="mt-2 flex gap-2 overflow-x-auto pb-1">
      {items.map((it) => (
        <DishCard key={it.dish_id} dish={it} restaurantName={menu!.name} />
      ))}
    </div>
  )
}
