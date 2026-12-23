import { useState } from 'react'
import { DishIllustration } from '../lib/dishImages'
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

function DishCard({
  dish,
  restaurantName,
  cuisine,
  onAdd,
  busy,
}: {
  dish: SearchDish
  restaurantName: string
  cuisine?: string
  onAdd: (dish: SearchDish, restaurantName: string) => void
  busy: boolean
}) {
  const [added, setAdded] = useState(false)
  return (
    <div className="overflow-hidden rounded-xl border border-neutral-200/70 bg-white shadow-sm transition-shadow hover:shadow-md">
      <DishIllustration dish={{ name: dish.name, cuisine }} className="h-24 w-full sm:h-28" />
      <div className="p-2.5">
        <span className="flex items-center gap-1.5 text-sm font-medium text-neutral-900">
          <span
            className={`inline-block h-2 w-2 shrink-0 rounded-full ${VEG_DOT[dish.veg_type] ?? 'bg-neutral-400'}`}
            title={dish.veg_type}
          />
          <span className="truncate">{dish.name}</span>
        </span>
        <p className="truncate text-xs text-neutral-400">{restaurantName}</p>
        <div className="mt-1 flex flex-wrap gap-1">
          {dish.jain_friendly && (
            <span className="rounded bg-emerald-50 px-1 py-0.5 text-[10px] text-emerald-700">Jain</span>
          )}
          {dish.allergens.map((a) => (
            <span key={a} className="rounded bg-amber-50 px-1 py-0.5 text-[10px] text-amber-700">
              {a}
            </span>
          ))}
        </div>
        <div className="mt-1.5 flex items-center justify-between">
          <span className="text-sm font-semibold text-orange-600">&#8377;{dish.price}</span>
          <span className="flex items-center gap-1.5 text-[11px] text-neutral-400">
            <span>&#9733; {dish.rating}</span>
            {dish.spice_level > 0 && <span title={`Spice level ${dish.spice_level}/5`}>{'\ud83c\udf36\ufe0f'.repeat(Math.min(dish.spice_level, 3))}</span>}
            <span>{dish.eta_min}m</span>
          </span>
        </div>
        <button
          onClick={() => {
            setAdded(true)
            onAdd(dish, restaurantName)
          }}
          disabled={busy}
          className="mt-2 w-full rounded-lg bg-orange-600 py-1 text-xs font-medium text-white disabled:opacity-50"
        >
          {added ? 'Added' : 'Add to cart'}
        </button>
      </div>
    </div>
  )
}

interface AppliedConstraints {
  diet?: string
  allergens?: string[]
  max_total?: number | null
  max_eta_min?: number | null
}

/** What Genie is actually filtering by for this search, straight from the
 * real applied_constraints the service returned -- never a guess at what the
 * user "probably" meant. */
function ConstraintChips({ constraints, city }: { constraints?: AppliedConstraints; city?: string }) {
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
 * rating. The "photo" is a category illustration (lib/dishImages.tsx), not a
 * claim that this is an actual photo of the dish. "Add to cart" sends a
 * normal chat message through the existing agent/guard path -- no new
 * backend mutation endpoint, so every safety check still applies. */
export function ResultCards({
  calls,
  city,
  busy,
  onAdd,
}: {
  calls: ToolCall[]
  city?: string
  busy: boolean
  onAdd: (text: string) => void
}) {
  const last = [...calls].reverse().find((c) => c.name === 'search_restaurants' || c.name === 'get_menu')
  if (!last?.result) return null

  function addDish(dish: SearchDish, restaurantName: string) {
    onAdd(`add 1 ${dish.name} from ${restaurantName} to my cart`)
  }

  if (last.name === 'search_restaurants') {
    const data = parseResult<SearchRestaurantsResult & { applied_constraints?: AppliedConstraints }>(last.result)
    const dishes = (data?.restaurants ?? []).flatMap((r) =>
      r.dishes.map((d) => ({ dish: d, restaurantName: r.name, cuisine: r.cuisine })),
    )
    if (dishes.length === 0) return null
    return (
      <div className="mt-2">
        <ConstraintChips constraints={data?.applied_constraints} city={city} />
        <div className="grid grid-cols-2 gap-2">
          {dishes.map(({ dish, restaurantName, cuisine }) => (
            <DishCard
              key={dish.dish_id}
              dish={dish}
              restaurantName={restaurantName}
              cuisine={cuisine}
              onAdd={addDish}
              busy={busy}
            />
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
        <DishCard
          key={it.dish_id}
          dish={it}
          restaurantName={menu!.name}
          cuisine={menu!.cuisine}
          onAdd={addDish}
          busy={busy}
        />
      ))}
    </div>
  )
}
