import { useEffect, useState } from 'react'
import { ApiError, searchRestaurants, type RestaurantSearchFilters } from '../api'
import { ConstraintChips, DishCard, ShowMoreButton } from './ResultCards'
import type { Cart, SearchDish } from '../types'

// The dataset's real cuisines (services/search.py's `cuisine` filter) -- never
// an invented category the catalog doesn't actually have.
const CUISINES = ['Biryani', 'Chinese', 'Desserts', 'Healthy', 'North Indian', 'Seafood', 'South Indian', 'Street Food']
const INITIAL_DISH_COUNT = 6

/** A structured, REST-backed browse surface (Phase 2: a known filter set
 * needs no LLM turn to interpret) -- same services/search.py the chat
 * agent's search_restaurants MCP tool calls, so every guardrail (diet,
 * allergen, budget, open-restaurant) still applies identically. */
export function DiscoverPanel({
  token,
  city,
  busy,
  onCartChange,
}: {
  token: string
  city?: string
  busy: boolean
  onCartChange: (cart: Cart) => void
}) {
  const [cuisine, setCuisine] = useState('')
  const [maxPrice, setMaxPrice] = useState('')
  const [minRating, setMinRating] = useState('')
  const [spice, setSpice] = useState('')
  const [maxEta, setMaxEta] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [dishes, setDishes] = useState<{ dish: SearchDish; restaurantName: string; cuisine: string }[]>([])
  const [constraints, setConstraints] = useState<Awaited<ReturnType<typeof searchRestaurants>>['applied_constraints']>()
  const [showAll, setShowAll] = useState(false)

  async function runSearch() {
    setLoading(true)
    setError(null)
    setShowAll(false)
    const filters: RestaurantSearchFilters = { limit: 10 }
    if (cuisine) filters.cuisine = cuisine
    if (maxPrice) filters.max_price = Number(maxPrice)
    if (minRating) filters.min_rating = Number(minRating)
    if (spice) filters.spice = Number(spice)
    if (maxEta) filters.max_eta_min = Number(maxEta)
    try {
      const data = await searchRestaurants(token, filters)
      setConstraints(data.applied_constraints)
      setDishes(data.restaurants.flatMap((r) => r.dishes.map((d) => ({ dish: d, restaurantName: r.name, cuisine: r.cuisine }))))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load restaurants')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    runSearch()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  const shown = showAll ? dishes : dishes.slice(0, INITIAL_DISH_COUNT)

  return (
    <div>
      <div className="flex flex-wrap gap-2">
        <select
          value={cuisine}
          onChange={(e) => setCuisine(e.target.value)}
          className="rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-700"
        >
          <option value="">Any cuisine</option>
          {CUISINES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <input
          type="number"
          min={1}
          placeholder="Max \u20b9"
          value={maxPrice}
          onChange={(e) => setMaxPrice(e.target.value)}
          className="w-20 rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-700"
        />
        <select
          value={minRating}
          onChange={(e) => setMinRating(e.target.value)}
          className="rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-700"
        >
          <option value="">Any rating</option>
          <option value="3.5">3.5+ &#9733;</option>
          <option value="4">4.0+ &#9733;</option>
          <option value="4.5">4.5+ &#9733;</option>
        </select>
        <select
          value={spice}
          onChange={(e) => setSpice(e.target.value)}
          className="rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-700"
        >
          <option value="">Any spice</option>
          <option value="1">Mild</option>
          <option value="3">Medium</option>
          <option value="5">Spicy</option>
        </select>
        <input
          type="number"
          min={5}
          placeholder="Max min"
          value={maxEta}
          onChange={(e) => setMaxEta(e.target.value)}
          className="w-20 rounded-lg border border-neutral-200 bg-white px-2 py-1.5 text-xs text-neutral-700"
        />
        <button
          onClick={runSearch}
          disabled={loading}
          className="rounded-lg bg-orange-600 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
        >
          {loading ? 'Searching\u2026' : 'Apply filters'}
        </button>
      </div>

      <ConstraintChips constraints={constraints} city={city} />

      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      {!loading && !error && dishes.length === 0 && (
        <p className="mt-3 text-sm text-neutral-400">
          No dishes match these filters right now -- try loosening the budget, rating or spice filter.
        </p>
      )}

      {dishes.length > 0 && (
        <>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {shown.map(({ dish, restaurantName, cuisine: c }) => (
              <DishCard
                key={dish.dish_id}
                dish={dish}
                restaurantName={restaurantName}
                cuisine={c}
                token={token}
                onCartChange={onCartChange}
                busy={busy}
              />
            ))}
          </div>
          <ShowMoreButton hiddenCount={dishes.length - shown.length} onClick={() => setShowAll(true)} />
        </>
      )}
    </div>
  )
}
